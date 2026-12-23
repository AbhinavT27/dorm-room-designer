#!/usr/bin/env python3
"""Lay out a dorm room: furniture on a 3-inch grid, clear walkways, storage hacks and a shopping list that fits the budget.

Usage:
  python3 scripts/dorm.py .dorm/room.txt [--budget 150] [--priorities study,storage] [--strategy standard|loft|bunk]
  python3 scripts/dorm.py --demo

The room file is plain "key: value" lines (see SKILL.md). Lengths can be 12x15, 12 ft x 15 ft, 11'6" by 14',
3.5 m x 4.2 m, 138 in. North is the top of the plan; "room: 12 x 15" means the north and south walls are 12 long.
Writes .dorm/plan.json, .dorm/layout.png (Pillow if present, else a plain PNG) and .dorm/layout.svg, and prints a digest.
Standard library only. Pillow is optional and only makes the PNG prettier.
"""
import argparse
import csv
import json
import math
import re
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT / "references" / "dorm-catalog.json"
BANNED_PATH = ROOT / "references" / "commonly-banned.md"
DEMO = ROOT / "samples" / "double-12x15.txt"
G = 3                 # grid, inches
WALK = 30             # walkway width, inches
MIN_WALK = 24         # fallback when 30 can't work
RAD_GAP = 12          # keep furniture this far in front of a radiator
WINDOW_BAND = 24      # tall furniture stays out of this band in front of a window
SPRINKLER_GAP = 18
BEAM = 40


class DormError(ValueError):
    pass


# ---------------------------------------------------------------- lengths
NUMW = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "a": 1, "an": 1, "single": 1, "double": 2, "pair": 2}
LEN_RX = re.compile(r"""
    (?P<ft>\d+(?:\.\d+)?)\s*(?:'|ft\b\.?|feet\b|foot\b)\s*(?:(?P<fin>\d+(?:\.\d+)?)\s*(?:"|in\b\.?|inch(?:es)?\b)?)?
  | (?P<m>\d+(?:\.\d+)?)\s*(?:m\b|meters?\b|metres?\b)
  | (?P<cm>\d+(?:\.\d+)?)\s*(?:cm\b|centimet(?:er|re)s?\b)
  | (?P<inch>\d+(?:\.\d+)?)\s*(?:"|in\b\.?|inch(?:es)?\b)
  | (?P<bare>\d+(?:\.\d+)?)
""", re.X | re.I)


def normq(s):
    return (s.replace("\u2019", "'").replace("\u2018", "'").replace("\u2032", "'").replace("`", "'")
            .replace("\u201d", '"').replace("\u201c", '"').replace("\u2033", '"').replace("''", '"')
            .replace("\u00d7", " x ").replace("\u2013", "-").replace("\u2014", "-"))


def lengths(s, bare_unit):
    """All length tokens in s as (inches, start, end, explicit_unit, unit_kind)."""
    out = []
    for m in LEN_RX.finditer(normq(s)):
        if m.group("ft"):
            out.append((float(m.group("ft")) * 12 + float(m.group("fin") or 0), m.start(), m.end(), True, "imperial"))
        elif m.group("m"):
            out.append((float(m.group("m")) * 39.3701, m.start(), m.end(), True, "metric"))
        elif m.group("cm"):
            out.append((float(m.group("cm")) * 0.393701, m.start(), m.end(), True, "metric"))
        elif m.group("inch"):
            out.append((float(m.group("inch")), m.start(), m.end(), True, "imperial"))
        else:
            v = float(m.group("bare"))
            out.append((bare_unit(v), m.start(), m.end(), False, None))
    return out


def feature_bare(metric):
    if metric:
        return lambda v: v * 39.3701 if v < 5 else v * 0.393701
    return lambda v: v * 12 if v < 10 else v


def parse_room_dims(s):
    s2 = normq(s).lower()
    s2 = re.sub(r"\b(?:about|approx\.?|approximately|around|roughly|~|ish)\b|~", " ", s2)
    parts = [p for p in re.split(r"\s*(?:\bx\b|\*|\bby\b|(?<=\d)x(?=\s*\d))\s*", s2) if p.strip()]
    toks = []
    for p in parts:
        found = lengths(p, lambda v: v)
        if found:
            toks.append(found[0])
    if len(toks) < 2:
        raise DormError(f"couldn't read two room dimensions from '{s.strip()}' (try 'room: 12 ft x 15 ft')")
    a, b = toks[0], toks[1]
    notes, unit = [], a[4] or b[4]
    vals = []
    for t, other in ((a, b), (b, a)):
        if t[3]:
            vals.append(t[0]); continue
        v = t[0]
        if other[3]:  # unit from the other number: "12x15 ft"
            u = other[4]
            raw = normq(other and parts[1 if t is a else 0])
            if re.search(r"'|ft|feet|foot", raw):
                vals.append(v * 12)
            elif re.search(r"\bcm\b", raw):
                vals.append(v * 0.393701)
            elif re.search(r"\bm\b|met", raw):
                vals.append(v * 39.3701)
            else:
                vals.append(v)
            unit = u
        else:
            if v < 7:
                vals.append(v * 39.3701); unit = "metric"; notes.append(f"read {v:g} as meters (no unit given)")
            elif v <= 30:
                vals.append(v * 12); unit = unit or "imperial"; notes.append(f"read {v:g} as feet (no unit given)")
            elif v < 300:
                vals.append(v); unit = unit or "imperial"; notes.append(f"read {v:g} as inches (no unit given)")
            else:
                vals.append(v * 0.393701); unit = "metric"; notes.append(f"read {v:g} as centimeters (no unit given)")
    return vals[0], vals[1], unit or "imperial", notes


def fmt_len(inches, unit="imperial"):
    if unit == "metric":
        return f"{inches * 0.0254:.2f} m"
    t = int(round(inches))
    ft, i = divmod(t, 12)
    if ft == 0:
        return f'{i}"'
    return f"{ft}'{i}\"" if i else f"{ft}'"


def snap(v):
    return int(round(v / G)) * G


def up3(v):
    return int(math.ceil(round(v, 3) / G)) * G


# ---------------------------------------------------------------- spec parsing
KEYS = {
    "room": ["room", "size", "dimensions", "dims", "room size", "room dimensions", "floor", "floor size"],
    "name": ["name", "room name", "title", "dorm", "building"],
    "ceiling": ["ceiling", "ceiling height", "height"],
    "door": ["door", "entry", "entrance", "room door", "front door", "main door"],
    "window": ["window", "windows"],
    "radiator": ["radiator", "heater", "baseboard", "baseboard heater", "heating", "ac unit", "ac", "air conditioner",
                 "pthac", "hvac", "heating unit", "vent", "rad"],
    "closet": ["closet", "built in closet", "closet door"],
    "outlet": ["outlet", "outlets", "power outlets", "plugs", "sockets"],
    "provided": ["provided", "furniture", "school provides", "furnished", "included", "provided furniture", "the school gives"],
    "roommate": ["roommate", "roommates", "shared", "double", "shared room"],
    "loft": ["loft", "lofting", "loftable", "lofted"],
    "bunk": ["bunk", "bunking", "bunks", "bunk beds"],
    "underbed": ["under bed", "underbed", "bed height", "under bed clearance", "bed clearance", "under the bed"],
    "budget": ["budget", "spend", "money"],
    "priorities": ["priorities", "priority", "goals", "focus", "care about"],
    "bring": ["bring", "bringing", "want to bring", "bring list", "stuff i want", "packing"],
    "have": ["have", "already have", "own", "got"],
    "estimated": ["estimated", "estimates", "estimate", "guessed"],
    "sprinkler": ["sprinkler", "sprinklers", "smoke detector", "smoke alarm", "detector"],
}
KEYMAP = {v: k for k, vs in KEYS.items() for v in vs}
PRIORITY_WORDS = {
    "study": ["study", "studying", "homework", "work", "focus", "desk", "school", "grades"],
    "sleep": ["sleep", "sleeping", "rest", "nap", "naps", "bed"],
    "hosting": ["hosting", "host", "friends", "hangout", "hang out", "hanging out", "social", "guests", "party", "parties", "movie"],
    "storage": ["storage", "store", "stuff", "clothes", "organization", "organized", "organizing", "space"],
}
WALLS = {"north": "N", "south": "S", "east": "E", "west": "W", "n": "N", "s": "S", "e": "E", "w": "W",
         "top": "N", "bottom": "S", "right": "E", "left": "W"}


def norm_key(k):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]+", " ", k.lower())).strip()


def find_wall(v):
    v = v.lower()
    m = re.search(r"\b(north|south|east|west)(?:ern)?\b(?=[^,;]*\bwall)", v) or re.search(r"\b([nsew])\s+wall\b", v)
    if m:
        return WALLS[m.group(1)]
    m = re.search(r"\b(top|bottom|left|right)\s+wall\b", v)
    if m:
        return WALLS[m.group(1)]
    m = re.match(r"\s*(north|south|east|west|[nsew])\b", v)
    if m:
        return WALLS[m.group(1)]
    m = re.search(r"\bon the (north|south|east|west)\b", v)
    if m:
        return WALLS[m.group(1)]
    return None


def yes_no(v):
    v = v.lower().strip()
    if re.match(r"^(y|yes|yeah|yep|true|allowed|ok|okay|sure|both agree|we agree|agreed|1|double|shared)\b", v):
        return "yes"
    if re.match(r"^(n|no|nope|false|not allowed|not|single|none|0|never|banned)\b", v):
        return "no"
    return "unknown"


def split_list(v):
    parts = re.split(r"\s*(?:,|;|\band\b|\+|/|\n)\s*", v)
    return [p.strip(" .-*") for p in parts if p.strip(" .-*")]


def parse_spec(text):
    if not text or not text.strip():
        raise DormError("the room file is empty")
    spec = {"windows": [], "outlets_raw": [], "ignored": [], "_raw": {}}
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        line = re.sub(r"^[-*\u2022>]+\s*", "", line).replace("**", "").replace("__", "")
        m = re.match(r"^([A-Za-z][A-Za-z /'\-()]{0,40}?)\s*[:=]\s*(.*)$", line)
        if not m:
            if "room" not in spec and re.search(r"\d\s*(?:'|ft|feet|m|in)?\s*(?:x|\u00d7|by)\s*\d", line, re.I):
                spec["room"] = line
            else:
                spec["ignored"].append(line)
            continue
        key = norm_key(re.sub(r"\(.*?\)", "", m.group(1)))
        val = m.group(2).strip()
        k = KEYMAP.get(key) or next((KEYMAP[x] for x in sorted(KEYMAP, key=len, reverse=True) if re.search(rf"\b{re.escape(x)}\b", key)), None)
        if not k:
            spec["ignored"].append(line)
            continue
        if k == "window":
            spec["windows"] += [w for w in re.split(r";", val) if w.strip()]
        elif k == "outlet":
            spec["outlets_raw"] += [w for w in re.split(r";", val) if w.strip()]
        else:
            spec[k] = val
        spec["_raw"][k] = val
    if "room" not in spec:
        raise DormError("no room size found: add a line like 'room: 12 ft x 15 ft'")
    return spec


def parse_feature(kind, val, room, metric, default_width):
    """Return a wall feature dict, or None. Positions are canonical: 'start' runs from the west end (N/S walls)
    or from the north end (E/W walls)."""
    v = normq(val)
    low = v.lower()
    if re.match(r"^\s*(none|no|n/a|na|-|nothing)\b", low):
        return None
    notes = []
    wall = find_wall(low)
    if not wall and kind == "radiator" and "window" in low and room.get("_windows"):
        wall = room["_windows"][0]["wall"]
    if not wall:
        if kind == "door":
            wall = "S"; notes.append("door wall not given: assumed the south wall")
        else:
            raise DormError(f"which wall is the {kind} on? ('{val.strip()}') say north, south, east or west wall")
    L = room["W"] if wall in "NS" else room["D"]
    toks = lengths(low, feature_bare(metric))
    width = offset = depth = sill = None
    offset_ref = None
    used = set()
    for t in toks:
        after = low[t[2]:t[2] + 30]
        before = low[max(0, t[1] - 14):t[1]]
        if re.match(r"\s*(?:from|off|in from|away from)\b", after):
            offset = t[0]; used.add(t)
            r = re.match(r"\s*(?:in\s+)?(?:from|off|away from)\s+(?:the\s+)?(left|right|north|south|east|west|[nsew])\b", after)
            offset_ref = r.group(1) if r else "left"
        elif re.match(r"\s*(?:deep|depth)\b", after) or re.search(r"depth\s*$|deep\s*$", before):
            depth = t[0]; used.add(t)
        elif re.search(r"sill\s*(?:at|height)?\s*$", before):
            sill = t[0]; used.add(t)
    for t in toks:
        if t in used:
            continue
        if width is None:
            width = t[0]
    if width is None:
        width = default_width
        notes.append(f"{kind} width not given: assumed {default_width} in")
    width = min(int(round(width)), L)
    if offset is not None:
        ref = WALLS.get(offset_ref, None) if offset_ref not in ("left", "right") else offset_ref
        o = snap(offset)
        if ref in ("left", "right"):  # left/right as you face that wall from inside the room
            left_is_low = wall in ("N", "E")
            from_low = (ref == "left") == left_is_low
        else:
            low_end = "W" if wall in "NS" else "N"
            from_low = ref == low_end
            if ref not in ("N", "S", "E", "W") or (wall in "NS" and ref in "NS") or (wall in "EW" and ref in "EW"):
                from_low = True
        start = o if from_low else L - o - width
        if o + width > L:
            notes.append(f"{kind} is {fmt_len(offset)} from the corner but the wall is only {fmt_len(L)}: put it at the far corner, please check")
    elif re.search(r"\bcent(?:er|re)(?:ed|d)?\b|\bmiddle\b", low):
        start = (L - width) / 2
    else:
        m = re.search(r"\b(?:near|in|at|by)\s+(?:the\s+)?(north|south|east|west)(?:ern)?\s*(?:-?\s*(?:corner|end|side))?", low) or \
            re.search(r"\b(north|south|east|west)\s+(?:corner|end)\b", low)
        if m:
            ref = WALLS[m.group(1)]
            low_end = "W" if wall in "NS" else "N"
            start = 0 if ref == low_end else L - width
        elif re.search(r"\b(top|bottom)\s+(?:corner|end)\b", low):
            ref = {"top": "N", "bottom": "S"}[re.search(r"\b(top|bottom)\s+(?:corner|end)\b", low).group(1)]
            start = 0 if ref == "N" else L - width
        elif re.search(r"\b(left|right)\s+(?:corner|end|side)\b", low):
            ref = re.search(r"\b(left|right)\s+(?:corner|end|side)\b", low).group(1)
            left_is_low = wall in ("N", "E")
            start = 0 if (ref == "left") == left_is_low else L - width
        elif kind == "radiator" and "under" in low and "window" in low:
            start = None  # resolved later against the window
        else:
            start = (L - width) / 2
            notes.append(f"{kind} position along the wall not given: assumed centered")
    f = {"kind": kind, "wall": wall, "width": width, "gw": min(up3(width), L),
         "start": None if start is None else max(0, min(snap(start), L - up3(width))),
         "notes": notes}
    if kind == "door" or kind == "closet":
        if re.search(r"\bslid", low):
            f["swing"] = "sliding"
        elif re.search(r"\bno door\b|\bopen\b|\bcurtain\b|\bdoorless\b", low):
            f["swing"] = "none"
        elif re.search(r"\bswings?\s+out|\boutward|\bopens?\s+out", low):
            f["swing"] = "out"
        else:
            f["swing"] = "in"
            if kind == "door" and not re.search(r"swing|open", low):
                notes.append("door swing not given: assumed it swings into the room")
        h = re.search(r"hinge[sd]?\s*(?:on\s+)?(?:the\s+)?(left|right|north|south|east|west)", low) or \
            re.search(r"(left|right)[- ]hinged", low)
        f["hinge"] = h.group(1) if h else "left"
    if kind == "radiator":
        f["depth"] = int(round(depth)) if depth else 9
        if not depth:
            notes.append("radiator depth not given: assumed 9 in")
    if kind == "window":
        f["sill"] = snap(sill) if sill else None
    if re.search(r"\b(?:about|approx|approximately|around|roughly|~|ish|guess)", low) or "~" in v:
        f["estimated"] = True
    return f


def parse_outlet(val, room, metric, door):
    low = normq(val).lower()
    wall = find_wall(low)
    if not wall:
        return None
    L = room["W"] if wall in "NS" else room["D"]
    if re.search(r"near (?:the )?door|by (?:the )?door", low) and door and door["wall"] == wall:
        return {"wall": wall, "pos": door["start"] + door["width"] + 6}
    toks = lengths(low, feature_bare(metric))
    if toks:
        t = toks[0]
        after = low[t[2]:t[2] + 30]
        r = re.match(r"\s*(?:in\s+)?(?:from|off)\s+(?:the\s+)?(left|right|north|south|east|west|[nsew])\b", after)
        o = t[0]
        if r and r.group(1) not in ("left", "right"):
            ref = WALLS[r.group(1)]
            from_low = ref == ("W" if wall in "NS" else "N")
        else:
            ref = r.group(1) if r else "left"
            from_low = (ref == "left") == (wall in ("N", "E"))
        pos = o if from_low else L - o
    elif re.search(r"cent(?:er|re)|middle", low):
        pos = L / 2
    else:
        pos = L / 2
    return {"wall": wall, "pos": max(0, min(L, snap(pos)))}


BED_SIZES = {"twin xl": (80, 39), "twin": (75, 38), "full xl": (80, 54), "full": (75, 54), "queen": (80, 60)}
FURN = {
    "bed": {"w": 80, "d": 39, "tall": False, "access": 24, "label": "Bed", "ch": "B"},
    "desk": {"w": 42, "d": 24, "tall": False, "access": 30, "label": "Desk", "ch": "D"},
    "dresser": {"w": 30, "d": 20, "tall": False, "access": 30, "label": "Dresser", "ch": "R"},
    "wardrobe": {"w": 36, "d": 24, "tall": True, "access": 30, "label": "Wardrobe", "ch": "W"},
    "bookshelf": {"w": 30, "d": 12, "tall": True, "access": 24, "label": "Bookshelf", "ch": "S"},
    "nightstand": {"w": 18, "d": 18, "tall": False, "access": 0, "label": "Nightstand", "ch": "N"},
}
FURN_RX = [("bed", r"\bbeds?\b|\bmattress"), ("desk", r"\bdesks?\b"), ("dresser", r"\bdressers?\b|\bchest of drawers\b|\bdrawers?\b"),
           ("wardrobe", r"\bwardrobes?\b|\barmoires?\b|\bclosets? units?\b"), ("bookshelf", r"\bbook\s?(?:shel(?:f|ves)|cases?)\b|\bshel(?:f|ves)\b"),
           ("nightstand", r"\bnight\s?stands?\b|\bbedside tables?\b")]


def parse_provided(val, shared, metric=False):
    items, notes = [], []
    if not val:
        notes.append("furniture not listed: assumed the usual set (twin XL bed, desk, dresser, wardrobe)" + (" for each of you" if shared else ""))
        for k in ("bed", "desk", "dresser", "wardrobe"):
            items.append({"kind": k, "count": 2 if shared else 1, "w": FURN[k]["w"], "d": FURN[k]["d"]})
        return items, notes
    for part in re.split(r"\s*(?:,|;|\band\b|\+)\s*(?![^()]*\))", normq(val)):
        p = part.strip().lower()
        if not p:
            continue
        kind = next((k for k, rx in FURN_RX if re.search(rx, p)), None)
        if not kind:
            if not re.search(r"chair|lamp|trash|mirror|blind", p):
                notes.append(f"didn't place '{part.strip()}' (not a piece of furniture I lay out)")
            continue
        cm = re.match(r"^\s*(\d+|one|two|three|four|a|an|pair of|single|double)\b", p) or re.search(r"\b[x\u00d7]\s*(\d)\b(?!\s*\d)", p)
        count = None
        if cm:
            c = cm.group(1).replace("pair of", "pair")
            count = int(c) if c.isdigit() else NUMW.get(c.split()[0], 1)
        if count is None:
            count = 2 if shared else 1
            if shared:
                notes.append(f"'{part.strip()}' had no count: assumed one each")
        w, d = FURN[kind]["w"], FURN[kind]["d"]
        sm = re.search(r"(\d+(?:\.\d+)?)\s*(?:\"|in|cm)?\s*[x\u00d7]\s*(\d+(?:\.\d+)?)\s*(cm|in|\"|m)?", p)
        if sm and not (count and re.match(rf"^\s*{sm.group(1)}\b", p)):
            a, b = float(sm.group(1)), float(sm.group(2))
            unit = sm.group(3) or ("cm" if re.search(r"\bcm\b", p) else "")
            if unit == "cm" or (metric and unit not in ('"', "in") and max(a, b) > 60):
                a, b = a * 0.393701, b * 0.393701
            elif unit == "m" or (metric and max(a, b) < 4):
                a, b = a * 39.3701, b * 39.3701
            w, d = int(round(max(a, b))), int(round(min(a, b)))
        elif kind == "bed":
            for nm, (bw, bd) in BED_SIZES.items():
                if nm in p:
                    w, d = bw, bd
                    break
        items.append({"kind": kind, "count": max(1, min(count, 4)), "w": w, "d": d})
    if not any(i["kind"] == "bed" for i in items):
        items.insert(0, {"kind": "bed", "count": 2 if shared else 1, "w": 80, "d": 39})
        notes.append("no bed listed: assumed twin XL")
    return items, notes


def parse_budget(val, shared):
    if not val:
        return 100.0, "each", ["no budget given: assumed $100"]
    notes = []
    if re.search(r"[\u20ac\u00a3]|\beur|\bgbp|\bpounds?\b|\beuros?\b", val, re.I):
        notes.append("catalog prices are rough US dollar bands; treat them as a guide in your currency")
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(k)?", val.replace("$", ""), re.I)
    if not m:
        raise DormError(f"couldn't read the budget '{val}' (try 'budget: $150')")
    b = float(m.group(1).replace(",", "")) * (1000 if m.group(2) else 1)
    scope = "total" if shared and re.search(r"\b(total|combined|together|both|for us|shared|split)\b", val, re.I) else "each"
    return b, scope, notes


def parse_priorities(val):
    if not val:
        return ["study", "sleep"], ["no priorities given: used study and sleep"]
    low = val.lower()
    out = []
    for p, words in PRIORITY_WORDS.items():
        hits = [low.find(w) for w in words if re.search(rf"\b{re.escape(w)}\b", low)]
        if hits:
            out.append((min(hits), p))
    out = [p for _, p in sorted(out)]
    return (out or ["study", "sleep"]), ([] if out else [f"couldn't read priorities '{val}': used study and sleep"])


def parse_underbed(val):
    if not val:
        return None
    toks = lengths(val, lambda v: v)
    return snap(toks[0][0]) if toks else None


def build_room(spec):
    W, D, unit, notes = parse_room_dims(spec["room"])
    if min(W, D) < 72:
        raise DormError(f"a {fmt_len(min(W, D))} wall is too small for a bedroom; check the room size")
    if max(W, D) > 480:
        raise DormError(f"a {fmt_len(max(W, D))} wall is bigger than any dorm room; check the units")
    if abs(W - snap(W)) > 0.01 or abs(D - snap(D)) > 0.01:
        notes.append("room size rounded to the 3-inch grid")
    room = {"W": int(W // G * G), "D": int(D // G * G), "unit": unit, "W_in": round(W, 1), "D_in": round(D, 1)}
    metric = unit == "metric"
    ceiling = None
    if spec.get("ceiling"):
        t = lengths(spec["ceiling"], feature_bare(metric))
        if t:
            ceiling = snap(t[0][0])
    room["ceiling"] = ceiling
    est = {e.strip().lower() for e in split_list(spec.get("estimated", ""))}
    if re.search(r"\b(?:about|approx|approximately|around|roughly|ish)\b|~", spec["room"], re.I):
        est.add("room")
    door = parse_feature("door", spec.get("door", "south wall"), room, metric, 34)
    if door is None:
        raise DormError("the room needs a door: add 'door: south wall, 34 in, ...'")
    if not spec.get("door"):
        door["notes"] = ["door not described: assumed south wall, centered, 34 in, swinging in"]
        est.add("door")
    windows = [w for w in (parse_feature("window", x, room, metric, 36) for x in spec["windows"]) if w]
    room["_windows"] = windows
    radiator = parse_feature("radiator", spec["radiator"], room, metric, 48) if spec.get("radiator") else None
    room.pop("_windows", None)
    if radiator and radiator["start"] is None:
        win = next((w for w in windows if w["wall"] == radiator["wall"]), None)
        L = room["W"] if radiator["wall"] in "NS" else room["D"]
        start = (win["start"] + win["width"] / 2 - radiator["width"] / 2) if win else (L - radiator["width"]) / 2
        radiator["start"] = max(0, min(snap(start), L - radiator["gw"]))
    closet = parse_feature("closet", spec["closet"], room, metric, 30) if spec.get("closet") else None
    outlets = [o for o in (parse_outlet(x, room, metric, door) for x in spec["outlets_raw"]) if o]
    for f in [door, radiator, closet] + windows:
        if f and f.get("estimated"):
            est.add(f["kind"])
    for f in [door, radiator, closet] + windows:
        if f:
            notes += f.pop("notes", [])
    return room, door, windows, radiator, closet, outlets, sorted(est), notes


# ---------------------------------------------------------------- geometry
def wall_rect(room, wall, start, along, into):
    W, D = room["W"], room["D"]
    if wall == "N":
        return (start, 0, along, into)
    if wall == "S":
        return (start, D - into, along, into)
    if wall == "W":
        return (0, start, into, along)
    return (W - into, start, into, along)


def clip(room, r):
    x0, y0 = max(0, r[0]), max(0, r[1])
    x1, y1 = min(room["W"], r[0] + r[2]), min(room["D"], r[1] + r[3])
    return (x0, y0, max(0, x1 - x0), max(0, y1 - y0))


def ov(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def inside(room, r):
    return r[0] >= 0 and r[1] >= 0 and r[0] + r[2] <= room["W"] and r[1] + r[3] <= room["D"] and r[2] > 0 and r[3] > 0


def center(r):
    return (r[0] + r[2] / 2, r[1] + r[3] / 2)


def feat_point(room, f):
    mid = f["start"] + f["width"] / 2
    return {"N": (mid, 0), "S": (mid, room["D"]), "W": (0, mid), "E": (room["W"], mid)}[f["wall"]]


def outlet_point(room, o):
    return {"N": (o["pos"], 0), "S": (o["pos"], room["D"]), "W": (0, o["pos"]), "E": (room["W"], o["pos"])}[o["wall"]]


def rect_dist(p, r):
    dx = max(r[0] - p[0], 0, p[0] - (r[0] + r[2]))
    dy = max(r[1] - p[1], 0, p[1] - (r[1] + r[3]))
    return math.hypot(dx, dy)


def zones(room, door, windows, radiator, closet):
    keep, tall_keep, solid = [], [], []
    named = []
    dw = door["gw"]
    if door["swing"] == "in":
        z = wall_rect(room, door["wall"], door["start"], dw, dw)
    elif door["swing"] == "out":
        z = wall_rect(room, door["wall"], door["start"], dw, 18)
    else:
        z = wall_rect(room, door["wall"], door["start"], dw, 24)
    keep.append(z); named.append({"what": "door swing" if door["swing"] == "in" else "door landing", "rect": list(z)})
    if closet:
        cw = closet["gw"]
        z = wall_rect(room, closet["wall"], closet["start"], cw, cw if closet["swing"] in ("in", "out") else 24)
        keep.append(z); named.append({"what": "closet door", "rect": list(z)})
    if radiator:
        body = wall_rect(room, radiator["wall"], radiator["start"], radiator["gw"], up3(radiator["depth"]))
        buf = clip(room, wall_rect(room, radiator["wall"], radiator["start"] - 6, radiator["gw"] + 12, up3(radiator["depth"]) + RAD_GAP))
        solid.append(body); keep.append(buf); named.append({"what": f"radiator + {RAD_GAP} in buffer", "rect": list(buf)})
    for w in windows:
        z = wall_rect(room, w["wall"], w["start"], w["gw"], WINDOW_BAND)
        tall_keep.append(z); named.append({"what": "window (nothing tall in front)", "rect": list(z)})
    return keep, tall_keep, solid, named


# ---------------------------------------------------------------- pieces and search
def make_pieces(provided, shared, strategy):
    """Expand provided furniture into pieces with owners. strategy: standard | loft | bunk."""
    pieces = []
    owners = ["A", "B"] if shared else ["A"]
    by_kind = {}
    for it in provided:
        for i in range(it["count"]):
            o = owners[i % len(owners)] if shared else "A"
            if not shared and i > 0:
                o = "A"
            by_kind.setdefault(it["kind"], []).append({"kind": it["kind"], "owner": o, "w": it["w"], "d": it["d"]})
    beds = by_kind.pop("bed", [])
    desks = by_kind.pop("desk", [])
    if strategy == "bunk":
        if len(beds) < 2:
            return None
        b = beds[0]
        pieces.append({"kind": "bunk", "owner": "both", "w": b["w"], "d": b["d"]})
        beds = beds[2:]
    if strategy == "loft":
        new_beds = []
        for b in beds:
            dk = next((d for d in desks if d["owner"] == b["owner"] and d["w"] <= b["w"] and d["d"] <= b["d"]), None)
            if dk is None:
                return None
            desks.remove(dk)
            pieces.append({"kind": "loft", "owner": b["owner"], "w": b["w"], "d": b["d"], "desk_w": dk["w"]})
        beds = new_beds
    pieces += beds + desks
    for k in ("wardrobe", "dresser", "bookshelf", "nightstand"):
        pieces += by_kind.get(k, [])
    out = []
    for i, p in enumerate(pieces):
        base = FURN.get(p["kind"], {"tall": True, "access": 30 if p["kind"] == "loft" else 24, "label": "", "ch": "?"})
        q = dict(p)
        q["id"] = i
        q["gw"], q["gd"] = up3(p["w"]), up3(p["d"])
        q["tall"] = True if p["kind"] in ("loft", "bunk") else base["tall"]
        q["access"] = 30 if p["kind"] == "loft" else (24 if p["kind"] == "bunk" else base["access"])
        q["label"] = {"loft": "Loft bed (desk under)", "bunk": "Bunk beds"}.get(p["kind"], base["label"])
        q["ch"] = {"loft": "L", "bunk": "K"}.get(p["kind"], base["ch"])
        out.append(q)
    order = {"bunk": 0, "loft": 0, "bed": 1, "desk": 2, "wardrobe": 3, "dresser": 4, "bookshelf": 5, "nightstand": 6}
    out.sort(key=lambda p: (order.get(p["kind"], 9), p["owner"] != "A", p["id"]))
    for i, p in enumerate(out):
        p["id"] = i
    return out


class Cand:
    __slots__ = ("pid", "rect", "wall", "mode", "access")

    def __init__(self, pid, rect, wall, mode, access):
        self.pid, self.rect, self.wall, self.mode, self.access = pid, rect, wall, mode, access


def front_rects(room, wall, rect, depth):
    x, y, w, h = rect
    if depth <= 0:
        return []
    if wall == "N":
        return [(x, y + h, w, depth)]
    if wall == "S":
        return [(x, y - depth, w, depth)]
    if wall == "W":
        return [(x + w, y, depth, h)]
    return [(x - depth, y, depth, h)]


def side_rects(room, wall, rect, depth):
    x, y, w, h = rect
    if wall in "NS":
        return [(x - depth, y, depth, h), (x + w, y, depth, h)]
    return [(x, y - depth, w, depth), (x, y + h, w, depth)]


def candidates_for(room, p, keep, tall_keep, solid, windows, extra_offsets):
    out = []
    orients = [(p["gw"], p["gd"], "side")]
    if p["kind"] in ("bed",):
        orients.append((p["gd"], p["gw"], "head"))
    for wall in "NSWE":
        L = room["W"] if wall in "NS" else room["D"]
        Ld = room["D"] if wall in "NS" else room["W"]
        for along, into, mode in orients:
            if along > L or into > Ld:
                continue
            offs = set(range(0, L - along + 1, 12)) | {0, L - along}
            for w in windows:
                if w["wall"] == wall:
                    offs.add(snap(w["start"] + w["gw"] / 2 - along / 2))
            for e in extra_offsets.get(wall, ()):
                offs.add(e); offs.add(e - along)
            for o in sorted(offs):
                if o < 0 or o > L - along:
                    continue
                r = wall_rect(room, wall, o, along, into)
                if any(ov(r, z) for z in keep) or (p["tall"] and any(ov(r, z) for z in tall_keep)) or any(ov(r, s) for s in solid):
                    continue
                if mode == "side":
                    acc = front_rects(room, wall, r, p["access"])
                else:
                    acc = side_rects(room, wall, r, p["access"])
                acc = [a for a in acc if inside(room, a) and not any(ov(a, s) for s in solid)]
                if p["access"] and not acc:
                    continue
                out.append(Cand(p["id"], r, wall, mode, tuple(acc)))
    return out


def mirror_cand(room, c, axis):
    x, y, w, h = c.rect
    if axis == "x":
        r = (room["W"] - x - w, y, w, h)
        wall = {"E": "W", "W": "E"}.get(c.wall, c.wall)
        acc = tuple((room["W"] - a[0] - a[2], a[1], a[2], a[3]) for a in c.access)
    else:
        r = (x, room["D"] - y - h, w, h)
        wall = {"N": "S", "S": "N"}.get(c.wall, c.wall)
        acc = tuple((a[0], room["D"] - a[1] - a[3], a[2], a[3]) for a in c.access)
    return Cand(None, r, wall, c.mode, acc)


def try_add(state, c, need_access, keep, tall_keep, solid, tall):
    """state: tuple of (Cand, live_access_tuple). Returns new state or None."""
    r = c.rect
    for z in keep:
        if ov(r, z):
            return None
    if tall:
        for z in tall_keep:
            if ov(r, z):
                return None
    for s in solid:
        if ov(r, s):
            return None
    new = []
    for q, acc in state:
        if ov(r, q.rect):
            return None
        if acc:
            acc2 = tuple(a for a in acc if not ov(a, r))
            if not acc2:
                return None
            new.append((q, acc2))
        else:
            new.append((q, acc))
    mine = tuple(a for a in c.access if not any(ov(a, q.rect) for q, _ in state))
    if need_access and not mine:
        return None
    new.append((c, mine))
    return tuple(new)


def heuristic(room, state, pieces, door_zone, windows, door_pt, priorities):
    h = 0.0
    beds = [c for c, _ in state if c.pid is not None and pieces[c.pid]["kind"] in ("bed", "loft")]
    if len(beds) == 2:  # roommates: beds apart, so each person gets a side
        h += 4.0 * math.dist(center(beds[0].rect), center(beds[1].rect)) / math.hypot(room["W"], room["D"])
    for c, acc in state:
        x, y, w, hh = c.rect
        walls = (x == 0) + (y == 0) + (x + w == room["W"]) + (y + hh == room["D"])
        h += 1.5 * (walls - 1)
        for q, _ in state:
            if q is c:
                continue
            qx, qy, qw, qh = q.rect
            if q in beds and c in beds:
                continue
            if (qx == x + w or x == qx + qw) and qy < y + hh and y < qy + qh:
                h += 0.5
            if (qy == y + hh or y == qy + qh) and qx < x + w and x < qx + qw:
                h += 0.5
        if acc and all(ov(a, door_zone) for a in acc):
            h -= 0.5
        p = pieces[c.pid] if c.pid is not None else None
        if p and windows and p["kind"] in ("desk", "loft") and "study" in priorities:
            d = min(rect_dist(feat_point(room, wd), c.rect) for wd in windows)
            h += 2.0 * (1 - min(1, d / max(room["W"], room["D"])))
        if p and p["kind"] in ("bed", "loft", "bunk") and "sleep" in priorities:
            h += 2.0 * min(1, rect_dist(door_pt, c.rect) / max(room["W"], room["D"]))
    return h


def fits_somewhere(room, state, p, twin, base, keep, tall_keep, solid, mirror):
    for c in base[p["id"]]:
        s2 = try_add(state, c, bool(p["access"]), keep, tall_keep, solid, p["tall"])
        if s2 is None:
            continue
        if twin is not None:
            m = mirror_cand(room, c, mirror)
            m.pid = twin["id"]
            if try_add(s2, m, bool(twin["access"]), keep, tall_keep, solid, twin["tall"]) is None:
                continue
        return True
    return False


def state_key(state):
    return tuple(sorted((c.pid if c.pid is not None else -1, c.rect[0] // 12, c.rect[1] // 12, c.rect[2], c.wall) for c, _ in state))


def search(room, pieces, keep, tall_keep, solid, windows, door, door_zone, priorities, mirror=None):
    """Beam search. mirror: None, 'x' or 'y' (place owner A's piece and its mirror for B together)."""
    door_pt = feat_point(room, door)
    by_id = {p["id"]: p for p in pieces}
    if mirror:
        a_pieces = [p for p in pieces if p["owner"] == "A"]
        b_by_kind = {}
        for p in pieces:
            if p["owner"] == "B":
                b_by_kind.setdefault((p["kind"], p["w"], p["d"]), []).append(p)
        pairs = []
        for p in a_pieces:
            lst = b_by_kind.get((p["kind"], p["w"], p["d"]))
            if not lst:
                return []
            pairs.append((p, lst.pop(0)))
        if any(v for v in b_by_kind.values()) or any(p["owner"] == "both" for p in pieces):
            return []
        steps = pairs
    else:
        steps = [(p, None) for p in pieces]
    beam = [tuple()]
    skipped = []
    static = {}
    base = {p["id"]: candidates_for(room, p, keep, tall_keep, solid, windows, {}) for p in pieces}
    for p, twin in steps:
        nxt = []
        seen = set()
        for st in beam:
            extra = {}
            for c, _ in st:
                x, y, w, h = c.rect
                extra.setdefault(c.wall, set()).update(
                    {x, x + w} if c.wall in "NS" else {y, y + h})
                for wall in "NSWE":
                    if wall in "NS":
                        extra.setdefault(wall, set()).update({x, x + w})
                    else:
                        extra.setdefault(wall, set()).update({y, y + h})
            key_e = tuple(sorted((k, tuple(sorted(v))) for k, v in extra.items()))
            ck = (p["id"], key_e)
            if ck not in static:
                static[ck] = candidates_for(room, p, keep, tall_keep, solid, windows, extra)
            for c in static[ck]:
                s2 = try_add(st, c, bool(p["access"]), keep, tall_keep, solid, p["tall"])
                if s2 is None:
                    continue
                if twin is not None:
                    m = mirror_cand(room, c, mirror)
                    m.pid = twin["id"]
                    s2 = try_add(s2, m, bool(twin["access"]), keep, tall_keep, solid, twin["tall"])
                    if s2 is None:
                        continue
                k = state_key(s2)
                if k in seen:
                    continue
                seen.add(k)
                nxt.append(s2)
        if not nxt:
            skipped.append(p["id"])
            if twin is not None:
                skipped.append(twin["id"])
            continue
        nxt.sort(key=lambda s: -heuristic(room, s, by_id, door_zone, windows, door_pt, priorities))
        rest = steps[steps.index((p, twin)) + 1:]
        groups = {}
        for s2 in nxt:  # keep different bed arrangements alive, not 40 copies of one
            sig = tuple(sorted((by_id[c.pid]["kind"], c.wall, c.mode) for c, _ in s2 if by_id[c.pid]["kind"] in ("bed", "loft", "bunk")))
            groups.setdefault(sig, []).append(s2)
        order = sorted(groups.values(), key=lambda g: -heuristic(room, g[0], by_id, door_zone, windows, door_pt, priorities))
        good, tried, i = [], 0, 0
        while len(good) < BEAM and tried < BEAM * 6 and any(i < len(g) for g in order):
            for g in order:
                if i < len(g):
                    tried += 1
                    s2 = g[i]
                    if all(fits_somewhere(room, s2, q, qt, base, keep, tall_keep, solid, mirror) for q, qt in rest):
                        good.append(s2)
                        if len(good) >= BEAM:
                            break
            i += 1
        beam = good or nxt[:BEAM]
    return [(st, skipped) for st in beam]


# ---------------------------------------------------------------- evaluation
def assign_owners(state, pieces):
    """Give each roommate the pieces nearest their own bed, so each person gets one coherent side."""
    owners = {c.pid: pieces[c.pid]["owner"] for c, _ in state}
    beds = {owners[c.pid]: center(c.rect) for c, _ in state if pieces[c.pid]["kind"] in ("bed", "loft") and owners[c.pid] in ("A", "B")}
    if set(beds) != {"A", "B"}:
        return owners
    groups = {}
    for c, _ in state:
        p = pieces[c.pid]
        if p["kind"] not in ("bed", "loft") and owners[c.pid] in ("A", "B"):
            groups.setdefault((p["kind"], p["w"], p["d"]), []).append(c)
    for grp in groups.values():
        if len(grp) != 2:
            continue
        c1, c2 = grp

        def dd(c, o):
            return math.dist(center(c.rect), beds[o])
        o1, o2 = owners[c1.pid], owners[c2.pid]
        if o1 == o2:
            continue
        if dd(c1, o2) + dd(c2, o1) < dd(c1, o1) + dd(c2, o2) - 1:
            owners[c1.pid], owners[c2.pid] = o2, o1
    return owners


def cells(r):
    return (int(r[0] // G), int(r[1] // G), int(math.ceil((r[0] + r[2]) / G)), int(math.ceil((r[1] + r[3]) / G)))


def evaluate(room, state, pieces, door, windows, outlets, closet, keep_named, solid, priorities, shared, walk=WALK):
    owners = assign_owners(state, pieces)
    gw, gh = room["W"] // G, room["D"] // G
    blocked = [[0] * gw for _ in range(gh)]
    owner_cells = []
    for c, _ in state:
        x0, y0, x1, y1 = cells(c.rect)
        for yy in range(y0, y1):
            row = blocked[yy]
            for xx in range(x0, x1):
                row[xx] = 1
    for s in solid:
        x0, y0, x1, y1 = cells(s)
        for yy in range(y0, min(y1, gh)):
            for xx in range(x0, min(x1, gw)):
                blocked[yy][xx] = 1
    total = gw * gh
    free = total - sum(map(sum, blocked))
    # prefix sums for k x k body
    k = walk // G
    P = [[0] * (gw + 1) for _ in range(gh + 1)]
    for yy in range(gh):
        acc = 0
        row, prow, nrow = blocked[yy], P[yy], P[yy + 1]
        for xx in range(gw):
            acc += row[xx]
            nrow[xx + 1] = prow[xx + 1] + acc

    def bsum(x, y):
        return P[y + k][x + k] - P[y][x + k] - P[y + k][x] + P[y][x]
    ok = [[(x + k <= gw and y + k <= gh and bsum(x, y) == 0) for x in range(gw)] for y in range(gh)]
    # door entry anchors
    dx0, dy0, dx1, dy1 = cells(wall_rect(room, door["wall"], door["start"], door["gw"], G))
    need = min(k, dx1 - dx0 if door["wall"] in "NS" else dy1 - dy0) - 1
    starts = []
    for y in range(gh):
        for x in range(gw):
            if not ok[y][x]:
                continue
            if door["wall"] in "NS":
                touches = (y == 0) if door["wall"] == "N" else (y + k == gh)
                o = min(x + k, dx1) - max(x, dx0)
            else:
                touches = (x == 0) if door["wall"] == "W" else (x + k == gw)
                o = min(y + k, dy1) - max(y, dy0)
            if touches and o >= need:
                starts.append((x, y))
    seen = [[False] * gw for _ in range(gh)]
    stack = list(starts)
    for x, y in starts:
        seen[y][x] = True
    while stack:
        x, y = stack.pop()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < gw and 0 <= ny < gh and ok[ny][nx] and not seen[ny][nx]:
                seen[ny][nx] = True
                stack.append((nx, ny))
    diff = [[0] * (gw + 1) for _ in range(gh + 1)]
    for y in range(gh):
        for x in range(gw):
            if seen[y][x]:
                diff[y][x] += 1; diff[y][x + k] -= 1; diff[y + k][x] -= 1; diff[y + k][x + k] += 1
    reach = [[False] * gw for _ in range(gh)]
    for y in range(gh):
        run = 0
        for x in range(gw):
            run += diff[y][x]
            diff[y][x] = run + (diff[y - 1][x] if y else 0)
            reach[y][x] = diff[y][x] > 0
    reached_free = sum(1 for y in range(gh) for x in range(gw) if reach[y][x] and not blocked[y][x])

    def front_line_hits(c, a):
        x0, y0, x1, y1 = cells(a)
        r = c.rect
        if a[1] == r[1] + r[3]:
            line = [(x, y0) for x in range(x0, x1)]
        elif a[1] + a[3] == r[1]:
            line = [(x, y1 - 1) for x in range(x0, x1)]
        elif a[0] == r[0] + r[2]:
            line = [(x0, y) for y in range(y0, y1)]
        else:
            line = [(x1 - 1, y) for y in range(y0, y1)]
        line = [(x, y) for x, y in line if 0 <= x < gw and 0 <= y < gh]
        hits = sum(1 for x, y in line if reach[y][x])
        return hits >= min(k, len(line))
    unreachable = []
    for c, acc in state:
        p = pieces[c.pid]
        if not c.access:
            continue
        if not any(front_line_hits(c, a) for a in (acc or c.access)):
            unreachable.append(p["id"])
    closet_ok = True
    if closet:
        cz = wall_rect(room, closet["wall"], closet["start"], closet["gw"], G)
        x0, y0, x1, y1 = cells(cz)
        closet_ok = any(reach[y][x] for y in range(y0, min(y1, gh)) for x in range(x0, min(x1, gw)))
    # open patch: largest free rectangle outside door/closet/radiator zones
    no_go = [[blocked[y][x] for x in range(gw)] for y in range(gh)]
    for z in keep_named:
        if z["what"].startswith("window"):
            continue
        x0, y0, x1, y1 = cells(z["rect"])
        for yy in range(y0, min(y1, gh)):
            for xx in range(x0, min(x1, gw)):
                no_go[yy][xx] = 1
    best_area, best_dim = 0, (0, 0)
    heights = [0] * gw
    for y in range(gh):
        for x in range(gw):
            heights[x] = 0 if no_go[y][x] else heights[x] + 1
        st = []
        for x in range(gw + 1):
            hgt = heights[x] if x < gw else 0
            start = x
            while st and st[-1][1] >= hgt:
                sx, sh = st.pop()
                area = sh * (x - sx)
                if area > best_area:
                    best_area, best_dim = area, (x - sx, sh)
                start = sx
            st.append((start, hgt))
    open_w, open_d = best_dim[0] * G, best_dim[1] * G
    # priorities
    diag = math.hypot(room["W"], room["D"])
    door_pt = feat_point(room, door)
    pr = {}
    desks = [(c, pieces[c.pid]) for c, _ in state if pieces[c.pid]["kind"] in ("desk", "loft")]
    beds = [(c, pieces[c.pid]) for c, _ in state if pieces[c.pid]["kind"] in ("bed", "loft", "bunk")]
    door_zone = keep_named[0]["rect"]
    desk_win = {}
    if desks:
        vals = []
        for c, p in desks:
            v = []
            if windows:
                d = min(rect_dist(feat_point(room, w), c.rect) for w in windows)
                desk_win[p["id"]] = round(d)
                v.append(1 - min(1, d / (diag * 0.6)))
            if outlets:
                d = min(rect_dist(outlet_point(room, o), c.rect) for o in outlets)
                v.append(1 - min(1, d / (diag * 0.4)))
            if c.access and any(ov(a, door_zone) for a in c.access):
                v.append(0.3)
            vals.append(sum(v) / len(v) if v else 0.6)
        pr["study"] = sum(vals) / len(vals)
    bed_door = {}
    if beds:
        vals = []
        for c, p in beds:
            d = rect_dist(door_pt, c.rect)
            bed_door[p["id"]] = round(d)
            v = min(1, d / (diag * 0.5))
            if rect_dist(center(door_zone), c.rect) < door["width"] / 2 + 12:
                v *= 0.6
            vals.append(v)
        pr["sleep"] = sum(vals) / len(vals)
    room_area = room["W"] * room["D"]
    pr["hosting"] = min(1, best_area * G * G / (0.22 * room_area))
    # free wall for shelves/hooks: not door, window, closet, radiator, or behind tall pieces
    taken = {w: [] for w in "NSWE"}
    for f in [door, closet] + list(windows):
        if f:
            taken[f["wall"]].append((f["start"], f["start"] + f["width"]))
    for s in solid:
        for wall in "NSWE":
            if (wall == "N" and s[1] == 0) or (wall == "S" and s[1] + s[3] == room["D"]):
                taken[wall].append((s[0], s[0] + s[2]))
            if (wall == "W" and s[0] == 0) or (wall == "E" and s[0] + s[2] == room["W"]):
                taken[wall].append((s[1], s[1] + s[3]))
    under = {w: [] for w in "NSWE"}
    for c, _ in state:
        p = pieces[c.pid]
        x, y, w, h = c.rect
        segs = []
        if y == 0:
            segs.append(("N", x, x + w))
        if y + h == room["D"]:
            segs.append(("S", x, x + w))
        if x == 0:
            segs.append(("W", y, y + h))
        if x + w == room["W"]:
            segs.append(("E", y, y + h))
        for wall, a, b in segs:
            if p["tall"]:
                taken[wall].append((a, b))
            else:
                under[wall].append((a, b, p))
    stretches = []
    for wall in "NSWE":
        L = room["W"] if wall in "NS" else room["D"]
        occ = sorted(taken[wall])
        pos = 0
        for a, b in occ + [(L, L)]:
            if a - pos >= 24:
                below = [pp for (ua, ub, pp) in under[wall] if ua < a and ub > pos]
                names = []
                for pp in below:
                    nm = ("your roommate's " if owners[pp["id"]] == "B" else "your ") + pp["label"].split(" (")[0].lower()
                    if nm not in names:
                        names.append(nm)
                stretches.append({"wall": wall, "from": pos, "to": a, "length": a - pos, "above": names})
            pos = max(pos, b)
    free_wall = sum(s["length"] for s in stretches)
    perim = 2 * (room["W"] + room["D"])
    pr["storage"] = 0.6 * min(1, free_wall / (perim * 0.45)) + 0.4 * (free / total)
    prio = sum(pr.get(p, 0.5) for p in priorities) / len(priorities)
    # fairness
    fair, zone_ft = None, None
    if shared:
        own = [(c.rect, owners[c.pid]) for c, _ in state if owners[c.pid] in ("A", "B")]
        ca = cb = 0
        if own:
            for y in range(0, gh, 2):
                for x in range(0, gw, 2):
                    if blocked[y][x]:
                        continue
                    pt = (x * G + G / 2, y * G + G / 2)
                    da = min((rect_dist(pt, r) for r, o in own if o == "A"), default=1e9)
                    db = min((rect_dist(pt, r) for r, o in own if o == "B"), default=1e9)
                    if abs(da - db) < 3:
                        continue
                    if da < db:
                        ca += 1
                    else:
                        cb += 1
        parts = [1 - abs(ca - cb) / max(1, ca + cb)]
        dwin = [desk_win[p["id"]] for c, p in desks if owners[p["id"]] in ("A", "B") and p["id"] in desk_win]
        if len(dwin) == 2:
            parts.append(1 - min(1, abs(dwin[0] - dwin[1]) / (diag * 0.5)))
        bd = [bed_door[p["id"]] for c, p in beds if owners[p["id"]] in ("A", "B")]
        if len(bd) == 2:
            parts.append(1 - min(1, abs(bd[0] - bd[1]) / (diag * 0.5)))
        fair = sum(parts) / len(parts)
        cell_ft = (2 * G) ** 2 / 144
        zone_ft = {"you": round(ca * cell_ft), "roommate": round(cb * cell_ft)}
    free_frac = free / total
    if shared:
        score = 100 * (0.30 * free_frac + 0.15 * (reached_free / max(1, free)) + 0.30 * prio + 0.25 * fair)
    else:
        score = 100 * (0.35 * free_frac + 0.20 * (reached_free / max(1, free)) + 0.45 * prio)
    if unreachable or not closet_ok:
        score -= 25
    return {"score": round(score), "free_pct": round(100 * free_frac), "free_sqft": round(free * G * G / 144),
            "room_sqft": round(room_area / 144), "reach_pct": round(100 * reached_free / max(1, free)),
            "open_patch": [open_w, open_d], "unreachable": unreachable, "closet_reachable": closet_ok,
            "priority_fit": {k: round(100 * v) for k, v in pr.items() if k in priorities},
            "fairness": None if fair is None else round(100 * fair), "zones_sqft": zone_ft,
            "free_wall": stretches, "free_wall_total": free_wall, "desk_to_window": desk_win, "bed_to_door": bed_door,
            "walkway": walk, "reach_grid": reach, "owners": owners}


# ---------------------------------------------------------------- shopping list
def load_catalog():
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))["items"]


def load_banned():
    sec, out = None, {"banned": [], "permission": []}
    for line in BANNED_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            sec = "banned" if "banned" in line.lower() else ("permission" if "permission" in line.lower() else None)
            continue
        if sec and line.startswith("- ") and "|" in line:
            name, kws, why = [x.strip() for x in line[2:].split("|", 2)]
            out[sec].append({"name": name, "keywords": [k.strip().lower() for k in kws.split(",") if k.strip()], "why": why})
    return out


def kw_hit(text, kws):
    t = text.lower()
    return any(re.search(rf"\b{re.escape(k)}s?\b", t) for k in kws)


def match_catalog(text, catalog):
    t = text.lower().strip()
    best, bl = None, 0
    for it in catalog:
        for k in it["keywords"] + [it["name"].lower()]:
            if re.search(rf"\b{re.escape(k)}s?\b", t) and len(k) > bl:
                best, bl = it, len(k)
    return best


def shopping(catalog, ctx):
    """Pick items that fit the room and the budget, by value per low-end dollar."""
    pr = ctx["priorities"]
    have = [h.lower() for h in ctx["have"]]
    shared, scope = ctx["shared"], ctx["scope"]
    budget = ctx["budget"]
    floor_left = ctx["free_sqin"] * 0.12
    wall_left = ctx["free_wall"]
    doors_left = ctx["doors"]
    open_dims = sorted(ctx["open_patch"])
    under_h = ctx["underbed"]
    picked, total_lo, total_hi, groups, cats = [], 0.0, 0.0, set(), {}
    under_left = ctx.get("bed_area", 80 * 39) * 0.75
    pool = []
    for it in catalog:
        if it["banned"] or not it["auto"]:
            continue
        if any(h == it["category"] or h in it["name"].lower() or any(h in k or k in h for k in it["keywords"]) for h in have):
            continue
        place = it["place"]
        if place == "under-bed":
            if ctx["loft_you"]:
                continue
            limit = under_h if under_h is not None else 6
            if (it["height"] or 0) > max(0, limit - 1) and it["height"]:
                continue
            if it["id"] == "long-bed-skirt" and ctx["loft_you"]:
                continue
        if place == "desk" and not ctx["has_desk"]:
            continue
        if place == "wardrobe" and not ctx["has_wardrobe"]:
            continue
        if place == "dresser" and not ctx["has_dresser"]:
            continue
        if place == "window" and not ctx["has_window"]:
            continue
        if it["id"] == "bed-risers" and (under_h is None or under_h >= 10 or ctx["loft_you"] or ctx["bunk"]):
            continue
        if it["id"] == "clip-lamp" and not (ctx["loft_you"] or ctx["bunk"]):
            continue
        v = 0.0
        if it["essential"]:
            v += 3
        v += 2 * len(set(it["tags"]) & set(pr))
        if it["id"] == "sleep-kit" and shared:
            v += 1
        if it["id"] == "clip-lamp":
            v += 2
        if it["place"] == "under-bed" and it["id"] != "long-bed-skirt" and (under_h or 0) >= 7 and "storage" in pr:
            v += 2 + (it["height"] or 0) / 20
        if it["id"] in ("tower-fan",) and not ctx.get("has_radiator", True):
            v += 0
        if v <= 0:
            continue
        pool.append((it, v))
    while pool and len(picked) < 14:
        def dyn(e):
            it, v = e
            return v - 0.8 * cats.get(it["category"], 0)
        pool.sort(key=lambda e: (-dyn(e), e[0]["low"], e[0]["id"]))
        it, v = pool.pop(0)
        if it["group"] in groups:
            continue
        qty = 1
        if it["place"] == "under-bed" and it["footprint"]:
            qty = min(it["max_qty"], max(1, 80 // it["footprint"][0]))
        share = 0.5 if (shared and it["shared"] and scope == "each") else 1.0
        mult = 2 if (shared and not it["shared"] and scope == "total") else 1
        lo = it["low"] * qty * share * mult
        hi = it["high"] * qty * share * mult
        if total_lo + lo > budget + 1e-9:
            continue
        fp = it["footprint"]
        if it["place"] == "under-bed" and fp:
            area = fp[0] * fp[1] * qty
            if area > under_left:
                continue
            under_left -= area
        if it["place"] == "floor" and fp:
            area = fp[0] * fp[1] * mult
            if area > floor_left:
                continue
            if it["group"] == "rug" and not (sorted(fp)[0] <= open_dims[0] and sorted(fp)[1] <= open_dims[1]):
                continue
            floor_left -= area
        if it["place"] == "wall" and fp:
            if fp[0] > wall_left:
                continue
            wall_left -= fp[0]
        if it["place"] == "door":
            if doors_left <= 0:
                continue
            doors_left -= 1
        groups.add(it["group"])
        cats[it["category"]] = cats.get(it["category"], 0) + 1
        total_lo += lo
        total_hi += hi
        picked.append({"id": it["id"], "name": it["name"], "category": it["category"], "qty": qty * mult,
                       "low": it["low"], "high": it["high"], "your_low": round(lo, 2), "your_high": round(hi, 2),
                       "shared": bool(shared and it["shared"]), "permission": it["permission"],
                       "tier": "must-have" if it["essential"] else "nice-to-have",
                       "why": ", ".join(sorted(set(it["tags"]) & set(pr))) or ("basic" if it["essential"] else "fits the room")})
    order = {"bedding": 0, "storage": 1, "desk": 2, "lighting": 3, "comfort": 4, "basics": 5}
    picked.sort(key=lambda x: (order.get(x["category"], 9), -x["your_low"]))
    return picked, round(total_lo, 2), round(total_hi, 2)


# ---------------------------------------------------------------- output pieces
def piece_json(room, c, p, owner=None):
    x, y, w, h = c.rect
    owner = owner or p["owner"]
    return {"id": p["id"], "kind": p["kind"], "owner": {"A": "you", "B": "roommate", "both": "both"}[owner],
            "label": p["label"], "ch": p["ch"] if owner != "B" else p["ch"].lower(), "x": x, "y": y, "w": w, "h": h,
            "wall": c.wall, "mode": c.mode, "tall": p["tall"], "size": [p["w"], p["d"]],
            "access": [list(a) for a in c.access]}


def ascii_plan(room, placed, door, windows, radiator, closet, keep_named):
    W, D = room["W"], room["D"]
    cols, rows = int(math.ceil(W / 3)), int(math.ceil(D / 6))
    grid = [["." for _ in range(cols)] for _ in range(rows)]
    door_zone = keep_named[0]["rect"]
    for r in range(rows):
        for c in range(cols):
            px, py = c * 3 + 1.5, r * 6 + 3

            def hit(rect):
                return rect[0] <= px < rect[0] + rect[2] and rect[1] <= py < rect[1] + rect[3]
            ch = None
            for p in placed:
                if hit((p["x"], p["y"], p["w"], p["h"])):
                    ch = p["ch"]
                    break
            if ch is None and radiator and hit(wall_rect(room, radiator["wall"], radiator["start"], radiator["gw"], up3(radiator["depth"]))):
                ch = "%"
            if ch is None and hit(door_zone):
                ch = ":"
            if ch is not None:
                grid[r][c] = ch
    top = ["#"] * (cols + 2)
    bot = ["#"] * (cols + 2)
    left = ["#"] * rows
    right = ["#"] * rows

    def mark(f, sym):
        a, b = f["start"], f["start"] + f["width"]
        if f["wall"] in "NS":
            line = top if f["wall"] == "N" else bot
            for c in range(cols):
                if a <= c * 3 + 1.5 < b:
                    line[c + 1] = sym
        else:
            line = left if f["wall"] == "W" else right
            for r in range(rows):
                if a <= r * 6 + 3 < b:
                    line[r] = sym
    for w in windows:
        mark(w, "~")
    if closet:
        mark(closet, "[")
    mark(door, "=")
    out = ["".join(top)]
    for r in range(rows):
        out.append(left[r] + "".join(grid[r]) + right[r])
    out.append("".join(bot))
    return out


LEGEND = ["# wall", "= door", ": door swing (kept clear)", "~ window", "% radiator", "[ closet door", ". open floor",
          "B bed", "D desk", "R dresser", "W wardrobe", "L loft bed with desk under", "K bunk beds", "S bookshelf", "N nightstand",
          "UPPERCASE = you, lowercase = roommate", "north is up; 1 character = 3 in across, 6 in down"]
COLORS = {"bed": (120, 160, 220), "loft": (150, 120, 210), "bunk": (150, 120, 210), "desk": (230, 170, 90), "dresser": (200, 140, 110),
          "wardrobe": (140, 120, 100), "bookshelf": (170, 150, 120), "nightstand": (190, 170, 140)}


def render_svg(room, plan, path):
    s = min(4.0, 640 / max(room["W"], room["D"]))
    m = 50
    W, D = room["W"] * s, room["D"] * s
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W + 2 * m:.0f}" height="{D + 2 * m + 40:.0f}" font-family="sans-serif">',
           f'<rect width="100%" height="100%" fill="white"/>',
           f'<text x="{m}" y="24" font-size="16" font-weight="bold">{esc(plan["room"]["name"])}: {esc(plan["layout"]["strategy_label"])}</text>',
           f'<rect x="{m}" y="{m}" width="{W}" height="{D}" fill="#f7f3ea" stroke="#333" stroke-width="5"/>']
    for z in plan["keep_clear"]:
        x, y, w, h = z["rect"]
        out.append(f'<rect x="{m + x * s}" y="{m + y * s}" width="{w * s}" height="{h * s}" fill="#f4c9c4" fill-opacity="0.35" stroke="#d77" stroke-dasharray="4 3"/>')
    for p in plan["layout"]["pieces"]:
        col = COLORS.get(p["kind"], (180, 180, 180))
        if p["owner"] == "roommate":
            col = tuple(min(255, c + 35) for c in col)
        out.append(f'<rect x="{m + p["x"] * s}" y="{m + p["y"] * s}" width="{p["w"] * s}" height="{p["h"] * s}" fill="rgb{col}" stroke="#222"/>')
        out.append(f'<text x="{m + (p["x"] + p["w"] / 2) * s}" y="{m + (p["y"] + p["h"] / 2) * s}" font-size="11" text-anchor="middle">{esc(p["label"].split(" (")[0])}{"" if p["owner"] == "both" else " (" + p["owner"] + ")"}</text>')
    out.append(f'<text x="{m + W / 2}" y="{m - 10}" font-size="12" text-anchor="middle">north {esc(fmt_len(room["W"], room["unit"]))}</text>')
    out.append(f'<text x="{m - 10}" y="{m + D / 2}" font-size="12" text-anchor="middle" transform="rotate(-90 {m - 10} {m + D / 2})">{esc(fmt_len(room["D"], room["unit"]))}</text>')
    out.append(f'<text x="{m}" y="{D + 2 * m + 20}" font-size="12">Score {plan["layout"]["score"]}/100, free floor {plan["layout"]["free_pct"]}%. Red dashed = keep clear.</text>')
    out.append("</svg>")
    Path(path).write_text("\n".join(out), encoding="utf-8")


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_png(room, plan, path, door, windows, radiator, closet, reach):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return render_png_plain(room, plan, path)
    s = min(4.0, 600 / max(room["W"], room["D"]))
    m, top = 70, 60
    W, D = int(room["W"] * s), int(room["D"] * s)
    im = Image.new("RGB", (W + 2 * m + 230, D + top + m + 30), "white")
    d = ImageDraw.Draw(im)
    try:
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 12)
        fb = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 15)
    except OSError:
        f = fb = ImageFont.load_default()
    ox, oy = m, top

    def R(r):
        return [ox + r[0] * s, oy + r[1] * s, ox + (r[0] + r[2]) * s, oy + (r[1] + r[3]) * s]
    d.text((m, 14), f"{plan['room']['name']}: {plan['layout']['strategy_label']}", font=fb, fill=(30, 30, 30))
    d.rectangle([ox, oy, ox + W, oy + D], fill=(247, 243, 234))
    if reach:
        for y, row in enumerate(reach):
            for x, v in enumerate(row):
                if v:
                    d.rectangle([ox + x * G * s, oy + y * G * s, ox + (x + 1) * G * s - 1, oy + (y + 1) * G * s - 1], fill=(226, 240, 222))
    for z in plan["keep_clear"]:
        r = R(z["rect"])
        d.rectangle(r, outline=(210, 110, 110))
        for t in range(int(r[0]) - int(r[3] - r[1]), int(r[2]), 10):
            x0, y0, x1, y1 = t, r[3], t + (r[3] - r[1]), r[1]
            if x0 < r[0]:
                y0 -= r[0] - x0; x0 = r[0]
            if x1 > r[2]:
                y1 += x1 - r[2]; x1 = r[2]
            if x1 > x0:
                d.line([x0, y0, x1, y1], fill=(235, 170, 165))
    if radiator:
        d.rectangle(R(wall_rect(room, radiator["wall"], radiator["start"], radiator["gw"], up3(radiator["depth"]))), fill=(150, 150, 150), outline=(80, 80, 80))
    for p in plan["layout"]["pieces"]:
        col = COLORS.get(p["kind"], (180, 180, 180))
        if p["owner"] == "roommate":
            col = tuple(min(255, c + 40) for c in col)
        r = R((p["x"], p["y"], p["w"], p["h"]))
        d.rectangle(r, fill=col, outline=(30, 30, 30), width=2)
        lab = p["label"].split(" (")[0]
        sub = "" if p["owner"] == "both" else p["owner"]
        cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        for i, t in enumerate([lab, sub] if sub else [lab]):
            tw = d.textlength(t, font=f)
            d.text((cx - tw / 2, cy - 14 + i * 14), t, font=f, fill=(20, 20, 20))
    d.rectangle([ox, oy, ox + W, oy + D], outline=(40, 40, 40), width=6)

    def wall_seg(feat, color, width=6):
        a, b = feat["start"] * s, (feat["start"] + feat["width"]) * s
        wl = feat["wall"]
        if wl == "N":
            return [ox + a, oy, ox + b, oy]
        if wl == "S":
            return [ox + a, oy + D, ox + b, oy + D]
        if wl == "W":
            return [ox, oy + a, ox, oy + b]
        return [ox + W, oy + a, ox + W, oy + b]
    for w in windows:
        d.line(wall_seg(w, None), fill=(90, 160, 230), width=8)
    if closet:
        d.line(wall_seg(closet, None), fill=(247, 243, 234), width=8)
        seg = wall_seg(closet, None)
        d.text((seg[0] + 4, seg[1] + 4), "closet", font=f, fill=(120, 60, 60))
    seg = wall_seg(door, None)
    d.line(seg, fill=(247, 243, 234), width=8)
    dw = door["gw"] * s
    hx, hy = seg[0], seg[1]
    if door["swing"] == "in":
        z = R(plan["keep_clear"][0]["rect"])
        h = door.get("hinge", "left")
        wl = door["wall"]
        if h in ("left", "right"):  # as you face that wall from inside the room
            low = (h == "left") == (wl in ("N", "E"))
        else:
            low = WALLS.get(h, "W") in ("W", "N")
        cx, cy, a0 = {("S", True): (z[0], z[3], 270), ("S", False): (z[2], z[3], 180),
                      ("N", True): (z[0], z[1], 0), ("N", False): (z[2], z[1], 90),
                      ("W", True): (z[0], z[1], 0), ("W", False): (z[0], z[3], 270),
                      ("E", True): (z[2], z[1], 90), ("E", False): (z[2], z[3], 180)}[(wl, low)]
        d.arc([cx - dw, cy - dw, cx + dw, cy + dw], a0, a0 + 90, fill=(180, 60, 60), width=2)
    d.text((hx + 2, hy + (-16 if door["wall"] == "S" else 4)), "door", font=f, fill=(180, 60, 60))
    d.text((ox + W / 2 - 40, oy - 22), f"N  {fmt_len(room['W'], room['unit'])}", font=f, fill=(40, 40, 40))
    d.text((ox - 60, oy + D / 2), fmt_len(room["D"], room["unit"]), font=f, fill=(40, 40, 40))
    lx = ox + W + 30
    lines = [f"Score {plan['layout']['score']}/100", f"Free floor {plan['layout']['free_pct']}%",
             f"Walkway {plan['layout']['walkway']} in", ""]
    if plan["layout"].get("fairness") is not None:
        lines.insert(3, f"Fairness {plan['layout']['fairness']}%")
    lines += ["green = walkable", "red hatch = keep clear", "blue = window", "gray = radiator"]
    for i, t in enumerate(lines):
        d.text((lx, oy + i * 18), t, font=f, fill=(40, 40, 40))
    d.text((m, D + top + m - 10), "Planning sketch, not to exact scale of real furniture. Measure before you buy.", font=f, fill=(120, 120, 120))
    im.save(path)
    return "pillow"


def render_png_plain(room, plan, path):
    s = 3
    W, D = room["W"] // G * s, room["D"] // G * s
    pix = [[(247, 243, 234)] * W for _ in range(D)]
    for p in plan["layout"]["pieces"]:
        col = COLORS.get(p["kind"], (180, 180, 180))
        for y in range(p["y"] // G * s, (p["y"] + p["h"]) // G * s):
            for x in range(p["x"] // G * s, (p["x"] + p["w"]) // G * s):
                if 0 <= y < D and 0 <= x < W:
                    pix[y][x] = col
    raw = b"".join(b"\x00" + bytes(v for px in row for v in px) for row in pix)

    def chunk(t, data):
        c = struct.pack(">I", len(data)) + t + data
        return c + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, D, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    Path(path).write_bytes(png)
    return "plain"


# ---------------------------------------------------------------- storage hacks and why
def storage_hacks(room, ctx, ev, pieces_out, door, closet):
    hacks = []
    ub = ctx["underbed"]
    you_bed = next((p for p in pieces_out if p["kind"] in ("bed", "loft", "bunk") and p["owner"] in ("you", "both")), None)
    if ctx["loft_you"]:
        hacks.append({"kind": "under-bed", "text": "Your desk lives under the loft, so under-bed bins are out. Use the wall beside the desk for hooks and a hanging organizer.", "numbers": []})
    elif ub is not None:
        bed_sqft = round(80 * 39 / 144) if not you_bed else round(you_bed["size"][0] * you_bed["size"][1] / 144)
        if ub >= 7:
            hacks.append({"kind": "under-bed", "text": f"Under the bed: {ub} in of clearance, so bins up to {ub - 1} in tall fit. That's about {bed_sqft} sq ft of hidden storage {'per bed' if ctx['shared'] else 'under it'}.", "numbers": [ub, ub - 1, bed_sqft]})
        else:
            hacks.append({"kind": "under-bed", "text": f"Under the bed: only {ub} in of clearance, so flat bins (under {ub} in) or nothing. Bed risers would add height only if your housing rules allow them.", "numbers": [ub]})
    else:
        hacks.append({"kind": "under-bed", "text": "Under the bed: measure floor to bed frame first. Many dorm beds adjust; bins need about 1 in to spare.", "numbers": []})
    if door["swing"] == "in":
        hacks.append({"kind": "door", "text": f"Back of the room door ({door['width']} in wide): an over-the-door organizer or hook rack, no nails needed.", "numbers": [door["width"]]})
    if closet and closet["swing"] in ("in", "out"):
        hacks.append({"kind": "door", "text": f"Back of the closet door ({closet['width']} in): shoes or a second over-door rack.", "numbers": [closet["width"]]})
    top = sorted(ev["free_wall"], key=lambda s: -s["length"])[:3]
    for st in top:
        ab = st["above"]
        what = (" above " + (ab[0] if len(ab) == 1 else ", ".join(ab[:-1]) + " and " + ab[-1])) if ab else ""
        hacks.append({"kind": "vertical", "text": f"{st['length']} in of open {WALLNAME[st['wall']]} wall{what}: removable adhesive hooks or shelves (no nails).", "numbers": [st["length"]]})
    if any(p["kind"] == "wardrobe" for p in pieces_out):
        txt = "Top of the wardrobe: lidded bins for off-season stuff."
        if room.get("ceiling"):
            txt += f" Keep {SPRINKLER_GAP} in clear below any sprinkler head."
        hacks.append({"kind": "vertical", "text": txt, "numbers": [SPRINKLER_GAP] if room.get("ceiling") else []})
    desk = next((p for p in pieces_out if p["kind"] == "desk" and p["owner"] == "you"), None)
    if desk:
        hacks.append({"kind": "desk", "text": f"Desk ({desk['size'][0]} x {desk['size'][1]} in): a hutch or riser doubles the surface without using floor.", "numbers": desk["size"]})
    hacks.append({"kind": "bed", "text": "Bedside caddy on the mattress instead of a nightstand: saves about 18 x 18 in of floor.", "numbers": [18]})
    return hacks


WALLNAME = {"N": "north", "S": "south", "E": "east", "W": "west"}
STRAT_LABEL = {"standard": "beds on the floor", "loft": "lofted beds with desks underneath", "bunk": "bunked beds"}
STRAT_LABEL_ONE = {"standard": "bed on the floor", "loft": "lofted bed with the desk underneath", "bunk": "bunked beds"}


def strat_label(strategy, shared):
    """Plural for two occupants, singular for one ('lofted bed', not 'lofted beds', in a single)."""
    return (STRAT_LABEL if shared else STRAT_LABEL_ONE)[strategy]


def side_of(room, pieces_out, owner):
    ps = [p for p in pieces_out if p["owner"] == owner]
    if not ps:
        return None
    cx = sum(p["x"] + p["w"] / 2 for p in ps) / len(ps)
    cy = sum(p["y"] + p["h"] / 2 for p in ps) / len(ps)
    dx, dy = cx - room["W"] / 2, cy - room["D"] / 2
    if abs(dx) >= abs(dy):
        return "west side" if dx < 0 else "east side"
    return "north side" if dy < 0 else "south side"


# ---------------------------------------------------------------- main pipeline
def design(text, budget=None, priorities=None, strategy=None):
    spec = parse_spec(text)
    notes = []
    rm = spec.get("roommate")
    shared = yes_no(rm) == "yes" if rm else None
    provided_raw = spec.get("provided", "")
    if shared is None:
        shared = bool(re.search(r"\b(2|two)\s+(?:twin\s+xl\s+|twin\s+)?beds?\b|\bbunk", provided_raw.lower()))
        notes.append("roommate not said: " + ("2 beds listed, so treated as a double" if shared else "treated as a single"))
    room, door, windows, radiator, closet, outlets, est, rnotes = build_room(spec)
    notes += rnotes
    provided, pnotes = parse_provided(provided_raw, shared, room["unit"] == "metric")
    notes += pnotes
    b, scope, bnotes = parse_budget(spec.get("budget"), shared)
    if budget is not None:
        b, bnotes = float(budget), []
    notes += bnotes
    pri, prnotes = parse_priorities(spec.get("priorities"))
    if priorities:
        pri, prnotes = parse_priorities(priorities)
    notes += prnotes
    loft = yes_no(spec["loft"]) if spec.get("loft") else "unknown"
    bunk = yes_no(spec["bunk"]) if spec.get("bunk") else "unknown"
    ub = parse_underbed(spec.get("underbed"))
    room["name"] = spec.get("name") or "Your room"
    keep, tall_keep, solid, named = zones(room, door, windows, radiator, closet)
    door_zone = named[0]["rect"]
    strategies = ["standard"]
    if loft != "no" and (not room["ceiling"] or room["ceiling"] >= 90):
        strategies.append("loft")
    if shared and bunk != "no":
        strategies.append("bunk")
    if strategy:
        if strategy not in ("standard", "loft", "bunk"):
            raise DormError("strategy must be standard, loft or bunk")
        strategies = [strategy]
    cands = []
    for strat in strategies:
        pieces = make_pieces(provided, shared, strat)
        if not pieces:
            continue
        runs = [None] + (["x", "y"] if shared else [])
        found = []
        for mir in runs:
            for st, skipped in search(room, pieces, keep, tall_keep, solid, windows, door, door_zone, pri, mir):
                found.append((st, skipped, mir))
        best = None
        for st, skipped, mir in found:
            ev = evaluate(room, st, pieces, door, windows, outlets, closet, named, solid, pri, shared, WALK)
            tier = 0
            if ev["unreachable"] or not ev["closet_reachable"]:
                ev2 = evaluate(room, st, pieces, door, windows, outlets, closet, named, solid, pri, shared, MIN_WALK)
                tier = 1 if not (ev2["unreachable"] or not ev2["closet_reachable"]) else 2
                ev = ev2
                ev["score"] -= 8
            ev["score"] -= 15 * len(skipped)
            rank = (len(skipped), tier, -ev["score"])
            if best is None or rank < best[0]:
                best = (rank, ev, st, skipped, mir)
        if best:
            eligible = strat == "standard" or (strat == "loft" and loft == "yes") or (strat == "bunk" and bunk == "yes") or strategy == strat
            cands.append({"strategy": strat, "eval": best[1], "state": best[2], "skipped": best[3], "mirror": best[4],
                          "pieces": pieces, "eligible": eligible})
    if not cands:
        raise DormError("couldn't fit the furniture in this room at all; check the room size and furniture sizes")
    elig = [c for c in cands if c["eligible"]] or cands
    elig.sort(key=lambda c: (len(c["skipped"]), bool(c["eval"]["unreachable"]), c["eval"]["walkway"] < WALK, -c["eval"]["score"]))
    ch = elig[0]
    ev, pieces = ch["eval"], ch["pieces"]
    own = ev["owners"]
    pieces_out = [piece_json(room, c, pieces[c.pid], own.get(c.pid)) for c, _ in ch["state"]]
    pieces_out.sort(key=lambda p: p["id"])
    unplaced = [{"label": pieces[i]["label"], "owner": {"A": "you", "B": "roommate", "both": "both"}[pieces[i]["owner"]]} for i in ch["skipped"]]
    unreach = [pieces[i]["label"] + (" (roommate)" if own.get(i) == "B" else "") for i in ev["unreachable"]]
    loft_you = ch["strategy"] == "loft"
    catalog = load_catalog()
    banned = load_banned()
    ctx = {"priorities": pri, "have": split_list(spec.get("have", "")) + [x for x in split_list(spec.get("bring", "")) if len(x) > 2], "shared": shared, "scope": scope, "budget": b,
           "free_sqin": ev["free_sqft"] * 144, "free_wall": ev["free_wall_total"], "open_patch": ev["open_patch"],
           "doors": (1 if door["swing"] == "in" else 0) + (1 if closet and closet["swing"] in ("in", "out") else 0),
           "underbed": ub, "loft_you": loft_you, "bunk": ch["strategy"] == "bunk",
           "has_desk": any(p["kind"] in ("desk", "loft") for p in pieces_out), "has_wardrobe": any(p["kind"] == "wardrobe" for p in pieces_out) or bool(closet) or bool(re.search(r"closet|built|nook|wardrobe", spec.get("closet", ""), re.I)),
           "has_dresser": any(p["kind"] == "dresser" for p in pieces_out), "has_window": bool(windows), "has_radiator": bool(radiator)}
    yb = next((p for p in pieces_out if p["kind"] == "bed" and p["owner"] == "you"), None)
    ctx["bed_area"] = yb["size"][0] * yb["size"][1] if yb else 80 * 39
    items, lo, hi = shopping(catalog, ctx)
    # bring list
    bring_out = []
    free_sqin = ev["free_sqft"] * 144
    for raw in split_list(spec.get("bring", "")):
        it = match_catalog(raw, catalog)
        flag = None
        for sec in ("banned", "permission"):
            for e in banned[sec]:
                if kw_hit(raw, e["keywords"]):
                    flag = {"level": "commonly banned" if sec == "banned" else "often needs permission", "rule": e["name"], "why": e["why"]}
                    break
            if flag:
                break
        if not flag and it and (it["banned"] or it["permission"]):
            flag = {"level": "commonly banned" if it["banned"] else "often needs permission", "rule": it["name"], "why": ""}
        entry = {"item": raw, "catalog": it["id"] if it else None, "flag": flag}
        if it and it["footprint"] and it["place"] == "floor" and not (flag and flag["level"] == "commonly banned"):
            a = it["footprint"][0] * it["footprint"][1]
            entry["footprint"] = it["footprint"]
            entry["floor_share_pct"] = round(100 * a / max(1, free_sqin))
            entry["fits_open_patch"] = sorted(it["footprint"])[0] <= sorted(ev["open_patch"])[0] and sorted(it["footprint"])[1] <= sorted(ev["open_patch"])[1]
        bring_out.append(entry)
    check_items = [b_ for b_ in bring_out if b_["flag"]]
    for it in items:
        if it["permission"]:
            check_items.append({"item": it["name"], "catalog": it["id"], "flag": {"level": "often needs permission", "rule": it["name"], "why": "on your shopping list"}})
    if ch["strategy"] in ("loft", "bunk"):
        check_items.append({"item": "lofting" if loft_you else "bunking", "catalog": None, "flag": {"level": "often needs permission", "rule": "lofting or bunking beds" if shared else "lofting the bed", "why": "usually needs the hall's kit or staff"}})
    needs = []
    if "room" in est:
        needs += ["room width (wall to wall)", "room depth"]
    if "door" in est:
        needs.append("door width and where it sits on the wall")
    if "window" in est and len(needs) < 3:
        needs.append("window width and where it sits on the wall")
    if "radiator" in est and len(needs) < 3:
        needs.append("radiator width")
    needs = needs[:3]
    reasons = []
    zone_bits = ["the door swing" if door["swing"] == "in" else "the doorway"]
    if radiator:
        zone_bits.append(f"a {RAD_GAP} in buffer in front of the radiator")
    if closet:
        zone_bits.append("the closet door")
    reasons.append("Kept clear: " + ", ".join(zone_bits) + ".")
    if not ev["unreachable"]:
        reasons.append(f"Every piece is reachable on a {ev['walkway']} in walkway from the door.")
    reasons.append(f"Free floor: {ev['free_sqft']} sq ft of {ev['room_sqft']} sq ft ({ev['free_pct']}%).")
    reasons.append(f"Biggest open patch: about {ev['open_patch'][0]} x {ev['open_patch'][1]} in.")
    if ev["desk_to_window"] and "study" in pri:
        dmin = min(ev["desk_to_window"].values())
        dmax = max(ev["desk_to_window"].values())
        if len(ev["desk_to_window"]) == 1:
            reasons.append(f"Desk is {dmin} in from the window.")
        elif dmin == dmax:
            reasons.append(f"Both desks are {dmin} in from the window.")
        else:
            reasons.append(f"Desks are {dmin} in and {dmax} in from the window.")
    if ev["bed_to_door"] and "sleep" in pri:
        reasons.append(f"Bed{'s are' if len(ev['bed_to_door']) > 1 else ' is'} at least {min(ev['bed_to_door'].values())} in from the door.")
    if ch["mirror"]:
        reasons.append(f"Mirror layout: each side has the same furniture in the same spots; overall evenness {ev['fairness']}%"
                       + (" (the door sits nearer one side)." if ev["fairness"] < 90 else "."))
    elif shared and ev["fairness"] is not None:
        reasons.append(f"Fairness: {ev['fairness']}% even between the two sides.")
    if loft_you:
        reasons.append("Lofting puts each desk under its bed, which frees that desk's floor space." if shared
                       else "Lofting puts the desk under the bed, which frees the desk's floor space.")
    if ch["strategy"] == "bunk":
        reasons.append("Bunking stacks both beds in one footprint, which frees a whole bed's worth of floor.")
    alternatives = []
    for c in cands:
        if c is ch:
            continue
        alternatives.append({"strategy": c["strategy"], "label": strat_label(c["strategy"], shared), "score": c["eval"]["score"],
                             "free_pct": c["eval"]["free_pct"], "eligible": c["eligible"],
                             "unplaced": len(c["skipped"]),
                             "note": ("doesn't fit everything" if c["skipped"] else "") + ("" if c["eligible"] else ("; " if c["skipped"] else "") + ("only if your housing rules allow lofting" if c["strategy"] == "loft" else "only if both of you want bunks and your housing rules allow it"))})
    plan_ascii = ascii_plan(room, pieces_out, door, windows, radiator, closet, named)
    features = {"door": door, "windows": windows, "radiator": radiator, "closet": closet, "outlets": outlets}
    for f in [door, radiator, closet] + windows:
        if f:
            f.pop("notes", None)
    you_low = lo
    plan = {
        "room": {"name": room["name"], "width_in": round(room["W_in"]), "depth_in": round(room["D_in"]),
                 "width": fmt_len(room["W_in"], room["unit"]), "depth": fmt_len(room["D_in"], room["unit"]),
                 "grid_in": [room["W"], room["D"]], "unit": room["unit"], "ceiling_in": room["ceiling"],
                 "area_sqft": ev["room_sqft"], "shared": shared, "estimated": est, "needs_measuring": needs,
                 "underbed_in": ub, "loft": loft, "bunk": bunk},
        "features": features,
        "keep_clear": named,
        "layout": {"strategy": ch["strategy"], "strategy_label": strat_label(ch["strategy"], shared), "mirror": ch["mirror"],
                   "score": ev["score"], "free_pct": ev["free_pct"], "free_sqft": ev["free_sqft"], "walkway": ev["walkway"],
                   "tight": ev["walkway"] < WALK, "reach_pct": ev["reach_pct"], "open_patch": ev["open_patch"],
                   "priority_fit": ev["priority_fit"], "fairness": ev["fairness"], "zones_sqft": ev["zones_sqft"],
                   "sides": {"you": side_of(room, pieces_out, "you"), "roommate": side_of(room, pieces_out, "roommate")} if shared else None,
                   "pieces": pieces_out, "unplaced": unplaced, "unreachable": unreach, "closet_reachable": ev["closet_reachable"],
                   "free_wall": ev["free_wall"], "why": reasons},
        "alternatives": alternatives,
        "ascii": plan_ascii,
        "legend": LEGEND,
        "storage_hacks": storage_hacks(room, ctx, ev, pieces_out, door, closet),
        "shopping": {"budget": b, "scope": scope, "items": items, "total_low": you_low, "total_high": hi,
                     "left_low": round(b - you_low, 2), "within_budget_low": you_low <= b + 1e-9,
                     "over_at_high": hi > b, "priorities": pri},
        "bring": bring_out,
        "check_before_bring": check_items,
        "roommate_split": None,
        "safety": ["Nothing in the door swing or the path to the door.",
                   "Never hang anything from sprinkler heads; never cover a smoke detector.",
                   f"Keep about {SPRINKLER_GAP} in clear below sprinkler heads (loft and wardrobe tops too).",
                   "Rules differ by school: check your housing rules."],
        "assumptions": notes,
        "input": {k: v for k, v in spec["_raw"].items()},
        "ignored_lines": spec["ignored"],
        "files": {},
    }
    if shared:
        sh = [i for i in items if i["shared"]]
        you, them, ty, tt = [], [], 0.0, 0.0
        for i in sorted(sh, key=lambda i: -i["low"]):
            if ty <= tt:
                you.append(i["name"]); ty += i["low"]
            else:
                them.append(i["name"]); tt += i["low"]
        plan["roommate_split"] = {"shared_items": [{"name": i["name"], "low": i["low"], "high": i["high"], "half_low": round(i["low"] / 2, 2), "half_high": round(i["high"] / 2, 2)} for i in sh],
                                  "you_buy": you, "roommate_buys": them, "you_buy_low": round(ty, 2), "roommate_buys_low": round(tt, 2),
                                  "sides": plan["layout"]["sides"], "zones_sqft": ev["zones_sqft"], "fairness": ev["fairness"],
                                  "budget_scope": scope}
    plan["_reach"] = ev["reach_grid"]
    plan["_feat"] = (door, windows, radiator, closet)
    return plan, room


def digest(plan):
    r, L, s = plan["room"], plan["layout"], plan["shopping"]
    est = f" Estimated: {', '.join(r['estimated'])}." if r["estimated"] else ""
    out = [f"Room: {r['width']} x {r['depth']} ({r['width_in']} x {r['depth_in']} in), {'shared double' if r['shared'] else 'single'}.{est}"]
    if r["needs_measuring"]:
        out.append("Ask them to measure: " + "; ".join(r["needs_measuring"]))
    fair = f" | fairness {L['fairness']}%" if L["fairness"] is not None else ""
    out.append(f"Best layout: {L['strategy_label']}{' (mirror ' + L['mirror'] + ')' if L['mirror'] else ''}, score {L['score']}/100 | "
               f"free floor {L['free_pct']}% ({L['free_sqft']} of {r['area_sqft']} sq ft) | walkway {L['walkway']} in{' (TIGHT)' if L['tight'] else ''}{fair}")
    for a in plan["alternatives"]:
        out.append(f"  alt: {a['label']} score {a['score']}, free {a['free_pct']}%" + (f" ({a['note']})" if a["note"] else ""))
    if L["unplaced"]:
        out.append("Couldn't place: " + ", ".join(f"{u['label']} ({u['owner']})" for u in L["unplaced"]))
    if L["unreachable"]:
        out.append("Hard to reach: " + ", ".join(L["unreachable"]))
    out += plan["ascii"]
    out.append("Why: " + " ".join(L["why"]))
    out.append("Storage hacks: " + " | ".join(h["text"] for h in plan["storage_hacks"][:4]))
    out.append(f"Shopping (${s['budget']:g} {s['scope'] if r['shared'] else 'total'}): {len(s['items'])} items, low-end ${s['total_low']:g}, high-end ${s['total_high']:g}, "
               + ("within budget at the low end" if s["within_budget_low"] else "OVER budget")
               + (", could run over at the high end" if s["over_at_high"] else ""))
    for i in s["items"]:
        out.append(f"  - {i['name']} x{i['qty']}: ${i['your_low']:g}-${i['your_high']:g}" + (" (your half)" if i["shared"] and s["scope"] == "each" else "") + f" [{i['why']}]")
    if plan["check_before_bring"]:
        out.append("Check before you bring: " + "; ".join(f"{c['item']} ({c['flag']['level']})" for c in plan["check_before_bring"]))
    for b_ in plan["bring"]:
        if b_.get("floor_share_pct") is not None:
            out.append(f"  {b_['item']}: {b_['footprint'][0]} x {b_['footprint'][1]} in = {b_['floor_share_pct']}% of the free floor" + ("" if b_["fits_open_patch"] else ", bigger than the open patch"))
    if plan["assumptions"]:
        out.append("Assumed: " + "; ".join(plan["assumptions"]))
    return "\n".join(out)


SHOPPING_CSV_HEADER = ["item", "qty", "why", "price_band_low", "price_band_high", "tier", "notes"]


def write_shopping_csv(plan, path):
    """The shopping list as a spreadsheet: one row per item, the catalog's rough price bands (what you pay: qty and your
    share already applied, the same numbers as plan.json's your_low / your_high)."""
    s = plan["shopping"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(SHOPPING_CSV_HEADER)
        for i in s["items"]:
            notes = ["rough price band, not a live price: check current prices"]
            if i["shared"] and s["scope"] == "each":
                notes.append(f"shared item: this is your half (full band ${i['low'] * i['qty']:g}-${i['high'] * i['qty']:g})")
            if i["permission"]:
                notes.append("often needs permission: check your housing rules")
            w.writerow([i["name"], i["qty"], i["why"], i["your_low"], i["your_high"], i.get("tier", ""), "; ".join(notes)])


def run(text, out_dir=".dorm", **kw):
    plan, room = design(text, **kw)
    od = Path(out_dir)
    od.mkdir(parents=True, exist_ok=True)
    reach = plan.pop("_reach")
    door, windows, radiator, closet = plan.pop("_feat")
    plan["files"] = {"plan": str(od / "plan.json"), "png": str(od / "layout.png"), "svg": str(od / "layout.svg"),
                     "shopping_csv": str(od / "shopping.csv")}
    plan["files"]["png_renderer"] = render_png(room, plan, od / "layout.png", door, windows, radiator, closet, reach)
    render_svg(room, plan, od / "layout.svg")
    (od / "plan.json").write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    write_shopping_csv(plan, od / "shopping.csv")
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("room", nargs="?")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--budget", type=float)
    ap.add_argument("--priorities")
    ap.add_argument("--strategy", choices=["standard", "loft", "bunk"])
    ap.add_argument("--out-dir", default=".dorm")
    a = ap.parse_args(argv)
    path = DEMO if (a.demo or not a.room) else Path(a.room)
    try:
        text = path.read_text(encoding="utf-8")
        plan = run(text, a.out_dir, budget=a.budget, priorities=a.priorities, strategy=a.strategy)
    except FileNotFoundError as e:
        print(f"error: no file at {e.filename}", file=sys.stderr)
        return 2
    except DormError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(digest(plan))
    print(f"Saved {plan['files']['plan']}, {plan['files']['png']}, {plan['files']['svg']}")
    print(f"Export: {plan['files']['shopping_csv']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
