#!/usr/bin/env python3
"""Build assets/demo.gif from the real demo run (samples/double-12x15.txt -> tests/runs/demo.md). Needs Pillow.

Frames: the room as typed, the floor plan the script drew, then the storage hacks, shopping list and
check-before-you-bring sections of the recorded reply.
Usage: python3 tools/make_demo_gif.py [--run tests/runs/demo.md] [--out assets/demo.gif]
"""
import argparse
import re
import sys
import tempfile
import textwrap
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import dorm  # noqa: E402

W, H, PAD = 900, 600, 26
BG, INK, HEAD, ACCENT, RED, MUTED = (250, 247, 240), (34, 32, 30), (52, 88, 140), (36, 110, 80), (176, 60, 48), (115, 112, 106)
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
f, fb, fh, fs, fm = (ImageFont.truetype(SANS, 17), ImageFont.truetype(BOLD, 17), ImageFont.truetype(BOLD, 24),
                     ImageFont.truetype(SANS, 14), ImageFont.truetype(MONO, 15))
PILL = "Dorm Room Designer  |  room size in, floor plan + shopping list out"
FOOT = "Made-up sample data. Real run of the skill."


def clean(s):
    s = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]", "", s)
    return s.replace("**", "").replace("*", "").replace("`", "").strip()


def base(title):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 46], fill=HEAD)
    d.text((PAD, 12), PILL, font=fb, fill=(255, 255, 255))
    if title:
        d.text((PAD, 60), title, font=fh, fill=HEAD)
    return im, d


def text_frame(title, lines, mono=False):
    im, d = base(title)
    y = 102
    for color, text in lines:
        for part in textwrap.wrap(clean(text), 88 if mono else 80) or [""]:
            if y > H - 52:
                break
            d.text((PAD, y), part, font=fm if mono else f, fill=color)
            y += 21 if mono else 23
        y += 3
    d.text((PAD, H - 28), FOOT, font=fs, fill=MUTED)
    return im


def section(run, emoji):
    m = re.search(rf"^#+\s*{re.escape(emoji)}[^\n]*\n(.*?)(?=^#+\s|\Z)", run, re.S | re.M)
    return m.group(1).strip() if m else ""


def bullets(block, n=6):
    out = []
    for l in block.splitlines():
        l = l.strip()
        if l.startswith(("-", "*")) or re.match(r"^\d+[.)]", l):
            out.append(re.sub(r"^(?:[-*]|\d+[.)])\s*", "", l))
        elif l.startswith("|") and not re.match(r"^\|\s*:?-", l) and not re.match(r"^\|\s*item\b", l, re.I):
            cells = [c.strip() for c in l.strip("|").split("|")]
            out.append("  ".join(cells[:2]))
        elif l and not l.startswith("|"):
            out.append(l)
    return out[:n]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default=str(ROOT / "tests" / "runs" / "demo.md"))
    ap.add_argument("--out", default=str(ROOT / "assets" / "demo.gif"))
    a = ap.parse_args(argv)
    run = Path(a.run).read_text(encoding="utf-8")
    room_txt = (ROOT / "samples" / "double-12x15.txt").read_text()
    frames, dur = [], []
    lines = [(INK, l) for l in room_txt.splitlines() if l.strip() and not l.startswith("#")]
    frames.append(text_frame("\"design our dorm room: $150 each, study + storage\"", lines, mono=True)); dur.append(4200)
    tmp = tempfile.mkdtemp()
    dorm.run(room_txt, tmp)
    im, d = base("The layout (drawn by the script)")
    plan = Image.open(Path(tmp) / "layout.png").convert("RGB")
    plan.thumbnail((W - 2 * PAD, H - 140))
    im.paste(plan, ((W - plan.width) // 2, 100))
    d.text((PAD, H - 28), FOOT, font=fs, fill=MUTED)
    frames.append(im); dur.append(6000)
    frames.append(text_frame("Storage hacks for this room", [(ACCENT if i == 0 else INK, b) for i, b in enumerate(bullets(section(run, "📦")))])); dur.append(6500)
    shop = bullets(section(run, "🛒"), 12)
    frames.append(text_frame("Shopping list that fits the budget", [(RED if re.search(r"total|budget", s, re.I) else INK, s) for s in shop])); dur.append(6500)
    chk = bullets(section(run, "🚫"), 7)
    frames.append(text_frame("Check before you bring", [(RED if "beanbag" in s.lower() else INK, s) for s in chk])); dur.append(6500)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=dur, loop=0, optimize=True)
    frames[1].save(out.parent / "demo-layout-frame.png")
    print(out, out.stat().st_size)


if __name__ == "__main__":
    main()
