#!/usr/bin/env python3
"""Draw samples/room-photo.png: a made-up, photo-like view of an empty dorm double (door, window, radiator labeled).
Needs Pillow. The matching transcription Claude would make is samples/photo-room-estimate.txt."""
import random
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1000, 720
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def main():
    random.seed(7)
    im = Image.new("RGB", (W, H), (236, 232, 222))
    d = ImageDraw.Draw(im)
    f, fb = ImageFont.truetype(SANS, 20), ImageFont.truetype(BOLD, 22)
    # back wall (north), side walls, floor, ceiling in one-point perspective
    bx0, by0, bx1, by1 = 300, 150, 700, 470
    d.polygon([(0, 0), (W, 0), (bx1, by0), (bx0, by0)], fill=(246, 244, 238))           # ceiling
    d.polygon([(0, 0), (bx0, by0), (bx0, by1), (0, H)], fill=(222, 216, 203))            # west wall
    d.polygon([(W, 0), (bx1, by0), (bx1, by1), (W, H)], fill=(214, 208, 195))            # east wall
    d.rectangle([bx0, by0, bx1, by1], fill=(232, 227, 216))                              # north wall
    d.polygon([(bx0, by1), (bx1, by1), (W, H), (0, H)], fill=(176, 150, 118))            # floor
    for i in range(1, 14):  # floor planks toward the vanishing point
        x = i * W / 14
        d.line([(x, H), (bx0 + (bx1 - bx0) * i / 14, by1)], fill=(160, 134, 104), width=2)
    # window on the north wall, radiator under it
    d.rectangle([420, 200, 580, 330], fill=(178, 210, 236), outline=(250, 250, 250), width=8)
    d.line([(500, 200), (500, 330)], fill=(250, 250, 250), width=5)
    d.rectangle([425, 380, 575, 440], fill=(200, 200, 198), outline=(140, 140, 140), width=2)
    for x in range(433, 575, 12):
        d.line([(x, 384), (x, 436)], fill=(150, 150, 150), width=3)
    # door on the south side: we see it on the near-right, swung open into the room
    d.polygon([(850, 250), (960, 210), (960, 700), (850, 640)], fill=(150, 112, 78), outline=(90, 66, 44))
    d.ellipse([862, 440, 876, 454], fill=(210, 190, 120))
    # two bare twin XL bed frames along the side walls
    d.polygon([(40, 560), (250, 470), (330, 500), (150, 620)], fill=(120, 130, 150))
    d.polygon([(40, 560), (150, 620), (150, 660), (40, 600)], fill=(90, 98, 115))
    d.polygon([(740, 500), (820, 470), (960, 560), (860, 620)], fill=(120, 130, 150))
    # labels like someone annotated the photo
    for (x, y, text) in [(445, 160, "window"), (430, 452, "radiator"), (780, 180, "door (opens in)"), (60, 650, "bed frame")]:
        tw = d.textlength(text, font=fb)
        d.rounded_rectangle([x - 8, y - 4, x + tw + 8, y + 28], radius=8, fill=(255, 236, 120), outline=(90, 80, 20))
        d.text((x, y), text, font=fb, fill=(40, 34, 10))
    d.text((20, 18), "made-up sample photo, not a real room", font=f, fill=(120, 110, 100))
    im = im.filter(ImageFilter.GaussianBlur(0.6))
    px = im.load()
    for _ in range(9000):  # a little sensor noise so it reads like a photo
        x, y = random.randrange(W), random.randrange(H)
        r, g, b = px[x, y]
        n = random.randint(-10, 10)
        px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))
    out = ROOT / "samples" / "room-photo.png"
    im.save(out)
    print(out)


if __name__ == "__main__":
    main()
