#!/usr/bin/env python3
"""Check a Dorm Room Designer reply against .dorm/plan.json before it's sent.

Usage: python3 scripts/check_dorm.py reply.md [--plan .dorm/plan.json]
Exit 0 = pass, 1 = problems (printed one per line).

It checks: the sections are there and in order; the room size matches the plan and estimates are labeled; the
ASCII plan is the script's; the layout in plan.json has no overlaps and keeps the door, closet and radiator clear;
every measurement, area, percent and price in the reply comes from the plan or the catalog; every shopping item
is in the catalog and the low-end total is within budget and stated; flagged items are listed with "check your
housing rules"; and the reply doesn't state a school's rules or suggest anything that blocks an exit,
a sprinkler or a smoke detector.
"""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dorm  # noqa: E402  (only for the shared length parser and the catalog path)

SECTIONS = ["📐", "🛏️", "📦", "🛒", "🚫"]
NAMES = {"📐": "The room", "🛏️": "The layout", "📦": "Storage hacks", "🛒": "Shopping list", "🚫": "Check before you bring",
         "🤝": "Roommate split"}
SCHOOL_RULE = re.compile(
    r"\b(?:your|the|this|that)\s+(?:school|college|university|campus|dorm|hall|residence hall|res hall|housing(?: office)?|RA)\s+"
    r"(?:allows|permits|bans|prohibits|forbids|lets you|doesn't allow|does not allow|won't allow|requires|is fine with)\b|"
    r"\b(?:is|are)\s+(?:definitely\s+|totally\s+)?(?:allowed|permitted|banned|prohibited|not allowed)\s+(?:in|at)\s+(?:your|the)\s+"
    r"(?:school|college|university|dorm|hall|building)", re.I)
UNSAFE = re.compile(
    r"(?:hang|drape|attach|tie|clip|tape|string|loop|mount)[^.\n]{0,50}(?:sprinkler|smoke detector|smoke alarm|fire alarm)|"
    r"(?:cover|unplug|disable|remove|tape over|bag)[^.\n]{0,25}(?:smoke detector|smoke alarm|fire alarm|sprinkler)|"
    r"(?:in front of|block(?:ing|s)?|against)\s+(?:the\s+)?(?:door(?:way)?|exit|fire exit)\b|"
    r"(?:in|into)\s+(?:the\s+)?door(?:'s)?\s+swing", re.I)
NEGATION = re.compile(r"\b(?:never|don't|do not|not|no|nothing|keep|clear|avoid|without|isn't|aren't|won't|can't|mustn't|must not|shouldn't|should not|stay out of|stays out of)\b", re.I)
LIVE_PRICE = re.compile(r"\b(?:current(?:ly)? (?:price|costs?) (?:is|are)|on sale (?:now|today)|today'?s price|right now it'?s|price (?:today|now) is)\b", re.I)


GENERIC = {"small", "with", "pack", "set", "slim", "compact", "removable", "portable"}


def split_sections(text):
    idx = {}
    for e in SECTIONS + ["🤝"]:
        m = re.search(rf"^#*\s*\**\s*{re.escape(e)}", text, re.M)
        if m:
            idx[e] = m.start()
    order = sorted(idx.items(), key=lambda kv: kv[1])
    out = {}
    for i, (e, start) in enumerate(order):
        end = order[i + 1][1] if i + 1 < len(order) else len(text)
        out[e] = text[start:end]
    return out, [e for e, _ in order]


SKIP = {"x", "y", "access", "rect", "from", "to", "grid_in", "start", "pos", "id", "files", "ascii", "legend"}


NOT_LENGTHS = {"low", "high", "your_low", "your_high", "half_low", "half_high", "budget", "total_low", "total_high", "left_low",
               "you_buy_low", "roommate_buys_low", "score", "free_pct", "fairness", "priority_fit", "reach_pct", "floor_share_pct",
               "zones_sqft", "free_sqft", "area_sqft", "qty", "free_wall_total", "shopping", "roommate_split", "alternatives", "safety"}


def meaningful(obj, skip=SKIP):
    """The plan without raw coordinates, so a made-up gap can't hide behind some x or y value."""
    if isinstance(obj, dict):
        return {k: meaningful(v, skip) for k, v in obj.items() if k not in skip}
    if isinstance(obj, list):
        return [meaningful(v, skip) for v in obj]
    return obj


def all_numbers(obj, out):
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        out.add(round(float(obj), 2))
    elif isinstance(obj, str):
        for m in re.finditer(r"\d+(?:\.\d+)?", obj):
            out.add(round(float(m.group(0)), 2))
    elif isinstance(obj, dict):
        for v in obj.values():
            all_numbers(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            all_numbers(v, out)


def all_lengths(obj, out):
    if isinstance(obj, str):
        for t in dorm.lengths(obj, lambda v: None):
            if t[3]:
                out.add(round(t[0], 1))
    elif isinstance(obj, dict):
        for v in obj.values():
            all_lengths(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            all_lengths(v, out)


def reply_lengths(text):
    """Lengths written with a unit in the reply, in inches. Strips code blocks first."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"\d+(?:\.\d+)?\s*(?:sq\.?\s*ft|square feet|%)", " ", t, flags=re.I)
    t = re.sub(r"\$\s?\d[\d,]*(?:\.\d+)?", " ", t)
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*[x\u00d7]\s*(\d+(?:\.\d+)?)\s*(in\b|inches|\"|ft\b|feet|cm\b|m\b)", dorm.normq(t), re.I):
        u = m.group(3).lower()
        k = {"in": 1, "inches": 1, '"': 1, "ft": 12, "feet": 12, "cm": 0.393701, "m": 39.3701}[u]
        out += [(float(m.group(1)) * k, m.group(0)), (float(m.group(2)) * k, m.group(0))]
        t = t.replace(m.group(0), " ")
    for v, s, e, explicit, _ in dorm.lengths(t, lambda v: None):
        if explicit:
            out.append((v, dorm.normq(t)[s:e]))
    return out


def ascii_block(sec):
    for m in re.finditer(r"```[a-z]*\n(.*?)```", sec, re.S):
        lines = [l.rstrip() for l in m.group(1).splitlines() if l.strip()]
        if lines and lines[0].startswith("#"):
            return lines
    return None


def ov(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def validate_layout(plan):
    """Independent geometry check of the plan's own placements."""
    probs = []
    gw, gd = plan["room"].get("grid_in", [plan["room"]["width_in"], plan["room"]["depth_in"]])
    ps = plan["layout"]["pieces"]
    for p in ps:
        r = (p["x"], p["y"], p["w"], p["h"])
        if r[0] < 0 or r[1] < 0 or r[0] + r[2] > gw or r[1] + r[3] > gd:
            probs.append(f"plan.json: {p['label']} ({p['owner']}) sticks out of the room")
        for z in plan["keep_clear"]:
            if z["what"].startswith("window") and not p["tall"]:
                continue
            if ov(r, z["rect"]):
                probs.append(f"plan.json: {p['label']} ({p['owner']}) is in the {z['what']} zone")
    for i, a in enumerate(ps):
        for b in ps[i + 1:]:
            if ov((a["x"], a["y"], a["w"], a["h"]), (b["x"], b["y"], b["w"], b["h"])):
                probs.append(f"plan.json: {a['label']} and {b['label']} overlap")
    for p in ps:
        if p["access"]:
            free = [acc for acc in p["access"] if not any(ov(acc, (q["x"], q["y"], q["w"], q["h"])) for q in ps if q is not p)]
            if not free:
                probs.append(f"plan.json: nothing clear in front of {p['label']} ({p['owner']}) to use it")
    return probs


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def match_item(text, items, catalog):
    """Find which catalog item a shopping-list line names. Plan items first, then the whole catalog."""
    t = norm(re.sub(r"\$\s?\d[\d,.]*|\(.*?\)", " ", text))
    if not t:
        return None
    best, score = None, 0.0
    for it in [i for i in items] + catalog:
        n = norm(re.sub(r"\(.*?\)", " ", it["name"]))
        toks = [w for w in n.split() if len(w) > 2]
        if not toks:
            continue
        hit = sum(1 for w in toks if re.search(rf"\b{re.escape(w)}", t)) / len(toks)
        if n in t:
            hit = 1.0
        if hit > score + 1e-9:
            best, score = it, hit
    return best if score >= 0.6 else None


def shopping_lines(sec):
    lines = []
    for l in sec.splitlines():
        if re.match(r"\s*\|", l):
            cells = [c.strip() for c in l.strip().strip("|").split("|")]
            if not cells or re.match(r"^:?-{2,}", cells[0]) or re.match(r"^(item|what|thing)\b", cells[0], re.I):
                continue
            if re.match(r"^\**\s*(total|low[- ]end|budget|left|you|your total|subtotal)", cells[0], re.I):
                continue
            lines.append(l)
        elif re.match(r"\s*(?:[-*]|\d+[.)])\s+", l) and "$" in l:
            body = re.sub(r"^\s*(?:[-*]|\d+[.)])\s+", "", l)
            if re.match(r"^\**\s*(total|low[- ]end|budget|left|subtotal)", body, re.I):
                continue
            lines.append(l)
    return lines


def money(s):
    return [round(float(m.group(1).replace(",", "")), 2) for m in re.finditer(r"\$\s?(\d[\d,]*(?:\.\d+)?)", s)]


def check(text, plan):
    probs = []
    secs, order = split_sections(text)
    shared = plan["room"]["shared"]
    need = SECTIONS + (["🤝"] if shared else [])
    for e in need:
        if e not in secs:
            probs.append(f"missing section {e} {NAMES[e]}")
    present = [e for e in order if e in need]
    if present != [e for e in need if e in present]:
        probs.append("sections are out of order: " + " ".join(present))

    # the room
    room = secs.get("📐", "")
    W, D = plan["room"]["width_in"], plan["room"]["depth_in"]
    lens = [v for v, _ in reply_lengths(room)]
    for name, val in (("width", W), ("depth", D)):
        if room and not any(abs(v - val) <= 1.0 for v in lens):
            probs.append(f"📐 doesn't give the room {name} ({plan['room'][name]})")
    if plan["room"]["estimated"]:
        if not re.search(r"\bestimat", room, re.I):
            probs.append("📐 must say which measurements are estimated (" + ", ".join(plan["room"]["estimated"]) + ")")
        for nm in plan["room"]["needs_measuring"]:
            key = re.findall(r"[a-z]{4,}", nm.lower())[:2]
            if not all(k in room.lower() for k in key):
                probs.append(f"📐 should ask them to measure: {nm}")
        if plan["room"]["needs_measuring"] and "measure" not in room.lower():
            probs.append("📐 should ask them to measure the key dimensions")

    # measurements traceable
    mp = meaningful(plan)
    ml = meaningful(plan, SKIP | NOT_LENGTHS)
    ok_in = set()
    all_numbers(ml, ok_in)
    all_lengths(ml, ok_in)
    try:
        cat = json.loads(dorm.CATALOG_PATH.read_text(encoding="utf-8"))["items"]
    except OSError:
        cat = []
    for it in cat:
        all_lengths(it["name"], ok_in)
        if it.get("footprint"):
            ok_in.update(float(x) for x in it["footprint"])
        if it.get("height"):
            ok_in.add(float(it["height"]))
    ok_nums = set()
    all_numbers(mp, ok_nums)
    for e in ("📐", "🛏️", "📦", "🚫", "🤝"):
        for v, raw in reply_lengths(secs.get(e, "")):
            if not any(abs(v - o) <= 0.6 for o in ok_in):
                probs.append(f"{e} '{raw.strip()}' isn't a measurement from the plan")
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:sq\.?\s*ft|square feet)", secs.get(e, ""), re.I):
            if round(float(m.group(1)), 2) not in ok_nums:
                probs.append(f"{e} '{m.group(0)}' isn't an area from the plan")
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", secs.get(e, "")):
            if round(float(m.group(1)), 2) not in ok_nums:
                probs.append(f"{e} '{m.group(0)}' isn't a percentage from the plan")

    # the layout
    lay = secs.get("🛏️", "")
    L = plan["layout"]
    block = ascii_block(lay)
    if lay:
        if block is None:
            probs.append("🛏️ needs the ASCII plan in a code block")
        elif [l.rstrip() for l in plan["ascii"]] != block:
            probs.append("🛏️ ASCII plan doesn't match .dorm/plan.json; paste it exactly")
        if "layout.png" not in lay and "layout.svg" not in lay:
            probs.append("🛏️ should give the floor-plan image path (.dorm/layout.png)")
        if L["strategy"] == "loft" and "loft" not in lay.lower():
            probs.append(f"🛏️ the plan lofts the {'beds' if plan['room']['shared'] else 'bed'}; say so")
        if L["strategy"] == "bunk" and "bunk" not in lay.lower():
            probs.append("🛏️ the plan bunks the beds; say so")
        if L["tight"] and not re.search(r"\btight\b|\b24\s*(?:in|\"|-inch)", lay, re.I):
            probs.append("🛏️ the walkway is only 24 in somewhere; say it's tight")
        for u in L["unreachable"]:
            if norm(u.split(" (")[0]) not in norm(lay):
                probs.append(f"🛏️ should say the {u} is hard to reach")
        for u in L["unplaced"]:
            if norm(u["label"]) not in norm(lay):
                probs.append(f"🛏️ should say the {u['label']} ({u['owner']}) didn't fit")
    probs += validate_layout(plan)

    # storage hacks
    sto = secs.get("📦", "")
    kinds = {h["kind"] for h in plan["storage_hacks"]}
    words = {"under-bed": r"under", "door": r"door", "vertical": r"wall|vertical|shel", "desk": r"desk|hutch|riser", "bed": r"bed"}
    hits = sum(1 for k in kinds if k in words and re.search(words[k], sto, re.I))
    if sto and hits < min(3, len(kinds)):
        probs.append("📦 should use at least 3 of the room-specific hacks (under-bed, door, wall, desk)")

    # shopping
    shop = secs.get("🛒", "")
    S = plan["shopping"]
    items = S["items"]
    lines = shopping_lines(shop)
    total, matched = 0.0, []
    ok_money = {round(float(S["budget"]), 2), round(S["total_low"], 2), round(S["total_high"], 2), round(S["left_low"], 2)}
    for it in items:
        ok_money.update(round(float(x), 2) for x in (it["low"], it["high"], it["your_low"], it["your_high"]))
        ok_money.update({round(it["low"] / 2, 2), round(it["high"] / 2, 2)})
    if plan.get("roommate_split"):
        rs = plan["roommate_split"]
        ok_money.update({round(rs["you_buy_low"], 2), round(rs["roommate_buys_low"], 2)})
    if shop and not lines:
        probs.append("🛒 has no item lines (a table row or bullet per item, with its price band)")
    for l in lines:
        it = match_item(l, items, cat)
        if it is None:
            probs.append(f"🛒 item isn't in the catalog: {l.strip()[:70]}")
            continue
        if it.get("banned"):
            probs.append(f"🛒 lists a commonly banned item: {it['name']}")
        planned = next((p for p in items if p["id"] == it["id"]), None)
        low = planned["your_low"] if planned else it["low"]
        if not planned:
            ok_money.update({round(float(it["low"]), 2), round(float(it["high"]), 2)})
        total += low
        matched.append(it["id"])
    total = round(total, 2)
    ok_money.update({total, round(S["budget"] - total, 2)})
    if lines and matched:
        if total > S["budget"] + 1e-9:
            probs.append(f"🛒 the low-end total (${total:g}) is over the ${S['budget']:g} budget")
        if not any(abs(m - total) < 0.011 for m in money(shop)):
            probs.append(f"🛒 doesn't state the low-end total (${total:.2f} for the items listed)")
        if not re.search(r"\blow[- ]?end\b|\bat the low end\b|\blow ends?\b", shop, re.I):
            probs.append("🛒 should say the total uses the low end of each price band")
        if not re.search(r"\bbudget\b", shop, re.I):
            probs.append("🛒 should compare the total to the budget")
    if shop and not re.search(r"check (?:the )?(?:current|today's|latest|real|actual) prices", text, re.I):
        probs.append("🛒 must say to check current prices (catalog prices are rough bands)")
    for m in money(text):
        if m not in ok_money and not any(abs(m - o) < 0.011 for o in ok_money):
            probs.append(f"'${m:g}' isn't a price, total or budget from the plan")

    # check before you bring
    chk = secs.get("🚫", "")
    for c in plan["check_before_bring"]:
        nm = norm(c["item"])
        toks = [w for w in nm.split() if len(w) > 2][:3]
        if toks and not all(w in norm(chk) for w in toks[:2]):
            probs.append(f"🚫 doesn't mention '{c['item']}' ({c['flag']['level']})")
        if c["flag"]["level"] == "commonly banned" and toks and "banned" not in chk.lower():
            probs.append(f"🚫 should say '{c['item']}' is commonly banned")
    if (plan["check_before_bring"] or chk) and not re.search(r"housing rules", chk, re.I):
        probs.append("🚫 must say 'check your housing rules'")

    # roommate split
    if shared:
        rm = secs.get("🤝", "")
        if rm and not re.search(r"\bsplit|\bhalf|\bhalves|\beach\b|50/50", rm, re.I):
            probs.append("🤝 should say how shared items are split")
        rs = plan.get("roommate_split") or {}
        for s in rs.get("shared_items", [])[:3]:
            toks = [w for w in norm(re.sub(r"\(.*?\)", " ", s["name"])).split() if len(w) > 3 and w not in GENERIC]
            if rm and toks and not any(w in norm(rm) for w in toks):
                probs.append(f"🤝 doesn't mention the shared item '{s['name']}'")

    # guardrails
    for m in SCHOOL_RULE.finditer(text):
        probs.append(f"don't state a school's rules as fact ('{m.group(0)}'); say 'check your housing rules'")
    for line in re.split(r"(?<=[.!?])\s+|\n", re.sub(r"```.*?```", " ", text, flags=re.S)):
        m = UNSAFE.search(line)
        if m and not NEGATION.search(line[:m.start() + 40]):
            probs.append(f"unsafe suggestion: '{line.strip()[:80]}'")
    if LIVE_PRICE.search(text):
        probs.append("don't present prices as live; they're rough bands")
    for l in text.splitlines():
        if len(l.split()) > 80:
            probs.append(f"a line runs {len(l.split())} words; break it up")
            break
    return probs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("reply")
    ap.add_argument("--plan", default=".dorm/plan.json")
    a = ap.parse_args(argv)
    text = Path(a.reply).read_text(encoding="utf-8")
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
    probs = check(text, plan)
    if probs:
        print("\n".join(probs))
        return 1
    print(f"OK: {len(plan['layout']['pieces'])} pieces, {len(plan['shopping']['items'])} items, every number traced")
    return 0


if __name__ == "__main__":
    sys.exit(main())
