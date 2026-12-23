import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import dorm  # noqa: E402
import check_dorm  # noqa: E402

S = ROOT / "samples"
_CACHE = {}


def plan_for(name, **kw):
    key = (name, tuple(sorted(kw.items())))
    if key not in _CACHE:
        tmp = tempfile.mkdtemp()
        _CACHE[key] = dorm.run((S / name).read_text(), tmp, **kw)
    return json.loads(json.dumps(_CACHE[key]))


def plan_text(text, **kw):
    return dorm.run(text, tempfile.mkdtemp(), **kw)


def money(v):
    return f"${v:.2f}" if v != int(v) else f"${int(v)}"


def good_reply(p):
    """A reply built the way SKILL.md asks, from the plan alone."""
    r, L, s = p["room"], p["layout"], p["shopping"]
    est = " (estimated)" if r["estimated"] else ""
    out = [f"### 🏠 Dorm Room Designer: {r['name']}", f"Best layout: {L['strategy_label']}, score {L['score']}/100, {L['free_pct']}% of the floor free.", "",
           "#### 📐 The room", f"- {r['width_in']} x {r['depth_in']} in{est}."]
    if r["estimated"]:
        out.append("- These are estimates from your photo. Please measure: " + "; ".join(r["needs_measuring"]) + ".")
    out += ["", "#### 🛏️ The layout", "Floor plan: `.dorm/layout.png`", "```"] + p["ascii"] + ["```"]
    out += [f"- {w}" for w in L["why"]]
    if L["strategy"] == "loft":
        out.append("- Both beds are lofted with the desks underneath." if r["shared"] else "- The bed is lofted with the desk underneath.")
    if L["strategy"] == "bunk":
        out.append("- The beds are bunked.")
    if L["tight"]:
        out.append("- It's tight: one spot is only a 24 in walkway.")
    for u in L["unreachable"]:
        out.append(f"- The {u} is hard to reach.")
    for u in L["unplaced"]:
        out.append(f"- The {u['label']} didn't fit.")
    out += ["", "#### 📦 Storage hacks"] + [f"- {h['text']}" for h in p["storage_hacks"]]
    out += ["", "#### 🛒 Shopping list", "| Item | Rough price | Why |", "|---|---|---|"]
    for i in s["items"]:
        out.append(f"| {i['name']} | {money(i['your_low'])}-{money(i['your_high'])} | {i['why']} |")
    out.append(f"Low-end total: {money(s['total_low'])} vs your {money(s['budget'])} budget. Rough bands, so check current prices.")
    out += ["", "#### 🚫 Check before you bring"]
    for c in p["check_before_bring"]:
        out.append(f"- {c['item']}: {c['flag']['level']}.")
    out.append("Rules differ by school, so check your housing rules.")
    if r["shared"]:
        out += ["", "#### 🤝 Roommate split", "Split the shared items in half: " + ", ".join(x["name"] for x in p["roommate_split"]["shared_items"]) + "."]
    return "\n".join(out) + "\n"


class TestDimensions(unittest.TestCase):
    def test_variants(self):
        cases = {"12x15": (144, 180), "12 ft x 15 ft": (144, 180), "11'6\" by 14'": (138, 168),
                 "11\u20196\u201d \u00d7 14\u2019": (138, 168), "138 x 180 in": (138, 180), "12 by 15 feet": (144, 180)}
        for s, (w, d) in cases.items():
            W, D, unit, _ = dorm.parse_room_dims(s)
            self.assertEqual((round(W), round(D)), (w, d), s)

    def test_metric_and_unitless_notes(self):
        W, D, unit, notes = dorm.parse_room_dims("3.5 m x 4.2 m")
        self.assertEqual(unit, "metric")
        self.assertAlmostEqual(W, 137.8, places=0)
        self.assertEqual(plan_text("room: 3.5 m x 4.2 m")["room"]["width"], "3.50 m")  # shows what they measured, not the grid
        W, D, unit, notes = dorm.parse_room_dims("10x12")
        self.assertEqual((W, D), (120, 144))
        self.assertTrue(any("feet" in n for n in notes))

    def test_bad_room_errors(self):
        for bad in ["", "room: big", "door: south wall", "room: 4 x 5 ft", "room: 90 x 100 ft"]:
            with self.assertRaises(dorm.DormError, msg=bad):
                dorm.design(bad)


class TestFeatures(unittest.TestCase):
    def setUp(self):
        self.room = {"W": 144, "D": 180}

    def test_compass_offset(self):
        f = dorm.parse_feature("door", "south wall, 34 in, 40 in from the west corner, swings in", self.room, False, 34)
        self.assertEqual((f["wall"], f["width"], f["start"], f["swing"]), ("S", 34, 39, "in"))
        f = dorm.parse_feature("door", "left wall, 3 feet wide, near the bottom corner", self.room, False, 34)
        self.assertEqual((f["wall"], f["width"], f["start"]), ("W", 36, 180 - 36))  # plan-view words
        f = dorm.parse_feature("door", "south wall, 34 in, 200 in from the west corner", self.room, False, 34)
        self.assertEqual(f["start"] + f["gw"], 144)
        self.assertTrue(any("only 12'" in n for n in f["notes"]))  # impossible offset is flagged, not silent

    def test_left_means_facing_the_wall(self):
        # facing the south wall from inside, your left is east
        f = dorm.parse_feature("door", "south wall, 36 in, 12 in from the left", self.room, False, 34)
        self.assertEqual(f["start"], 144 - 12 - 36)

    def test_centered_and_bare_feet(self):
        f = dorm.parse_feature("window", "north wall, 4, centered", self.room, False, 36)
        self.assertEqual((f["width"], f["start"]), (48, 48))
        self.assertNotIn("assumed centered", " ".join(f["notes"]))
        for rad_line in ("north wall, under the window, 48 in wide", "under the window, 48 in"):  # second: no wall named
            spec = dorm.parse_spec(f"room: 12x15 ft\nwindow: north wall, 54 in, centered\nradiator: {rad_line}")
            room, door, windows, rad, closet, outlets, est, notes = dorm.build_room(spec)
            self.assertEqual(rad["wall"], "N")
            self.assertEqual(rad["start"] + rad["width"] / 2, windows[0]["start"] + windows[0]["width"] / 2)

    def test_estimates_marked(self):
        p = plan_for("photo-room-estimate.txt")
        self.assertIn("room", p["room"]["estimated"])
        self.assertIn("room width (wall to wall)", p["room"]["needs_measuring"])
        self.assertLessEqual(len(p["room"]["needs_measuring"]), 3)


class TestParsing(unittest.TestCase):
    def test_provided(self):
        items, _ = dorm.parse_provided("2 twin XL beds, 2 desks 42x24, 2 dressers (30\" x 20\"), wardrobe x2", True)
        got = {i["kind"]: (i["count"], i["w"], i["d"]) for i in items}
        self.assertEqual(got["desk"], (2, 42, 24))
        self.assertEqual(got["dresser"], (2, 30, 20))
        self.assertEqual(got["wardrobe"][0], 2)
        self.assertEqual(got["bed"], (2, 80, 39))
        items, _ = dorm.parse_provided("bed 90x200, desk 120x60", False, metric=True)  # metric room: sizes are cm
        self.assertEqual([(i["w"], i["d"]) for i in items], [(79, 35), (47, 24)])

    def test_budget_and_priorities(self):
        self.assertEqual(dorm.parse_budget("$300 total for both", True)[:2], (300.0, "total"))
        self.assertEqual(dorm.parse_budget("150 each", True)[:2], (150.0, "each"))
        self.assertTrue(dorm.parse_budget("\u20ac120", False)[2])
        self.assertEqual(dorm.parse_priorities("hanging out with friends + sleep")[0], ["hosting", "sleep"])

    def test_messy_spec(self):
        p = plan_for("tight-double-12x15.txt")
        self.assertEqual((p["room"]["width_in"], p["room"]["depth_in"]), (144, 180))
        self.assertTrue(p["room"]["shared"])
        self.assertEqual(p["features"]["door"]["width"], 34)
        self.assertIn("note to self: ask about lofting", p["ignored_lines"])


class TestLayout(unittest.TestCase):
    def test_demo_is_clean(self):
        p = plan_for("double-12x15.txt")
        L = p["layout"]
        self.assertEqual(len(L["pieces"]), 6)
        self.assertEqual((L["unplaced"], L["unreachable"], L["walkway"]), ([], [], 30))
        self.assertEqual(check_dorm.validate_layout(p), [])
        self.assertEqual(L["mirror"], "x")
        self.assertEqual(L["sides"], {"you": "west side", "roommate": "east side"})
        a = p["ascii"]
        self.assertEqual(len(a), 180 // 6 + 2)
        self.assertTrue(all(len(line) == 144 // 3 + 2 for line in a))
        self.assertIn("=", a[-1])
        self.assertIn("~", a[0])

    def test_every_sample_keeps_door_and_radiator_clear(self):
        for name in ["double-12x15.txt", "single-11x13.txt", "photo-room-estimate.txt", "tight-double-12x15.txt"]:
            p = plan_for(name)
            self.assertEqual(check_dorm.validate_layout(p), [], name)
            self.assertEqual(p["layout"]["unplaced"], [], name)

    def test_tight_room_falls_back_and_says_so(self):
        p = plan_for("tight-double-12x15.txt")
        self.assertEqual(len(p["layout"]["pieces"]), 8)
        self.assertTrue(p["layout"]["tight"])

    def test_loft_only_when_allowed(self):
        single = plan_for("single-11x13.txt")
        self.assertEqual(single["layout"]["strategy"], "loft")
        self.assertFalse(any(x["kind"] == "desk" for x in single["layout"]["pieces"]))
        demo = plan_for("double-12x15.txt")
        self.assertEqual(demo["layout"]["strategy"], "standard")
        loft = next(a for a in demo["alternatives"] if a["strategy"] == "loft")
        self.assertFalse(loft["eligible"])

    def test_files_written(self):
        tmp = tempfile.mkdtemp()
        dorm.run((S / "single-11x13.txt").read_text(), tmp)
        for f in ("plan.json", "layout.png", "layout.svg"):
            self.assertGreater((Path(tmp) / f).stat().st_size, 200, f)
        self.assertTrue((Path(tmp) / "layout.png").read_bytes().startswith(b"\x89PNG"))

    def test_too_much_furniture_is_reported_not_crashed(self):
        p = plan_text("room: 8 x 9 ft\ndoor: south wall, 32 in, centered\nprovided: 2 twin xl beds, 2 desks, 2 dressers, 2 wardrobes\nroommate: yes\nbudget: 50")
        L = p["layout"]
        self.assertTrue(L["unplaced"] or L["unreachable"] or L["tight"])
        self.assertEqual(check_dorm.validate_layout(p), [])


class TestShopping(unittest.TestCase):
    def test_within_budget_and_sums(self):
        for name in ["double-12x15.txt", "single-11x13.txt", "photo-room-estimate.txt"]:
            s = plan_for(name)["shopping"]
            self.assertLessEqual(s["total_low"], s["budget"])
            self.assertAlmostEqual(s["total_low"], sum(i["your_low"] for i in s["items"]), places=2)
        for i in plan_for("double-12x15.txt")["shopping"]["items"]:
            if i["shared"]:
                self.assertAlmostEqual(i["your_low"], i["low"] / 2)

    def test_have_bring_and_banned_left_off(self):
        p = plan_for("double-12x15.txt")
        cats = {i["category"] for i in p["shopping"]["items"]}
        self.assertNotIn("bedding", cats)  # "have: bedding"
        cat = {c["id"]: c for c in dorm.load_catalog()}
        self.assertFalse(any(cat[i["id"]]["banned"] for i in p["shopping"]["items"]))
        self.assertFalse(any(i["id"].startswith("rug") for i in plan_for("single-11x13.txt")["shopping"]["items"]))  # bringing a rug

    def test_tiny_budget_and_low_bed(self):
        p = plan_text("room: 11x13 ft\ndoor: east wall, 32 in, centered\nunder-bed: 6 in\nbudget: $15\npriorities: storage")
        self.assertLessEqual(p["shopping"]["total_low"], 15)
        self.assertFalse(any(i["id"] == "underbed-bin-tall" for i in p["shopping"]["items"]))

    def test_catalog_shape(self):
        items = dorm.load_catalog()
        self.assertGreaterEqual(len(items), 75)
        for it in items:
            self.assertLessEqual(it["low"], it["high"], it["id"])
            self.assertIn(it["category"], {"storage", "lighting", "bedding", "desk", "comfort", "basics"})


class TestBring(unittest.TestCase):
    def test_flags(self):
        p = plan_for("double-12x15.txt")
        flags = {c["item"]: c["flag"]["level"] for c in p["check_before_bring"]}
        self.assertEqual(flags["extension cord"], "commonly banned")
        self.assertEqual(flags["mini fridge"], "often needs permission")
        bean = next(b for b in p["bring"] if b["item"] == "giant beanbag")
        self.assertEqual(bean["footprint"], [66, 66])
        self.assertGreater(bean["floor_share_pct"], 20)
        b = dorm.load_banned()
        self.assertTrue(any("space heater" in e["keywords"] for e in b["banned"]))
        self.assertTrue(any("mini fridge" in e["keywords"] for e in b["permission"]))


class TestCLI(unittest.TestCase):
    def run_cli(self, *args, cwd=None):
        return subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "dorm.py"), *args], capture_output=True, text=True, cwd=cwd)

    def test_demo(self):
        with tempfile.TemporaryDirectory() as d:
            r = self.run_cli("--demo", cwd=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Best layout:", r.stdout)
            self.assertTrue(os.path.exists(os.path.join(d, ".dorm", "plan.json")))

    def test_errors_exit_2(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "empty.txt").write_text("   \n")
            r = self.run_cli("empty.txt", cwd=d)
            self.assertEqual(r.returncode, 2)
            self.assertIn("empty", r.stderr)
            self.assertEqual(self.run_cli("nope.txt", cwd=d).returncode, 2)


class TestChecker(unittest.TestCase):
    def setUp(self):
        self.p = plan_for("double-12x15.txt")
        self.good = good_reply(self.p)

    def test_good_reply_passes(self):
        self.assertEqual(check_dorm.check(self.good, self.p), [])
        for name in ["single-11x13.txt", "photo-room-estimate.txt", "tight-double-12x15.txt"]:
            p = plan_for(name)
            self.assertEqual(check_dorm.check(good_reply(p), p), [], name)

    def test_invented_numbers_fail(self):
        bad = self.good.replace(self.p["layout"]["why"][3], "Biggest open patch: about 70 x 120 in.")
        self.assertTrue(any("70 x 120" in x for x in check_dorm.check(bad, self.p)))
        it = self.p["shopping"]["items"][0]
        bad = self.good.replace(f"| {money(it['your_low'])}-", "| $9-", 1)
        self.assertTrue(any("$9" in x for x in check_dorm.check(bad, self.p)))

    def test_catalog_and_budget(self):
        bad = self.good.replace("| Item | Rough price | Why |", "| Item | Rough price | Why |\n|---|---|---|\n| Gaming laptop | $40-$90 | study |")
        self.assertTrue(any("isn't in the catalog" in x for x in check_dorm.check(bad, self.p)))
        bad = self.good.replace("| Item | Rough price | Why |", "| Item | Rough price | Why |\n|---|---|---|\n| Space heater | $25-$60 | warm |")
        self.assertTrue(any("banned" in x for x in check_dorm.check(bad, self.p)))
        bad = self.good.replace("Low-end total:", "Total:").replace(money(self.p["shopping"]["total_low"]) + " vs", "$999 vs")
        self.assertTrue(check_dorm.check(bad, self.p))

    def test_sections_ascii_and_rules(self):
        self.assertTrue(any("missing section 🤝" in x for x in check_dorm.check(self.good.split("#### 🤝")[0], self.p)))
        bad = self.good.replace(self.p["ascii"][1], self.p["ascii"][1][:-2] + "X#")
        self.assertTrue(any("ASCII" in x for x in check_dorm.check(bad, self.p)))
        self.assertTrue(any("housing rules" in x for x in check_dorm.check(self.good.replace("check your housing rules", "you're fine"), self.p)))
        self.assertTrue(any("check current prices" in x for x in check_dorm.check(self.good.replace("check current prices", "enjoy"), self.p)))

    def test_guardrails(self):
        add = lambda s: self.good.replace("#### 📦 Storage hacks", "#### 📦 Storage hacks\n- " + s)  # noqa: E731
        self.assertTrue(any("school's rules" in x for x in check_dorm.check(add("Your school allows mini fridges, so go for it."), self.p)))
        self.assertTrue(any("unsafe" in x for x in check_dorm.check(add("Hang string lights from the sprinkler pipe."), self.p)))
        self.assertTrue(any("unsafe" in x for x in check_dorm.check(add("Put the beanbag in front of the door."), self.p)))
        self.assertEqual(check_dorm.check(add("Never hang anything from a sprinkler head; keep the door swing clear."), self.p), [])

    def test_estimates_must_be_labeled(self):
        p = plan_for("photo-room-estimate.txt")
        bad = good_reply(p).replace(" (estimated)", "").replace("These are estimates from your photo. Please measure:", "Sizes:")
        probs = check_dorm.check(bad, p)
        self.assertTrue(any("estimated" in x for x in probs))
        self.assertTrue(any("measure" in x for x in probs))


PLURAL_WORDS = r"\b(?:beds|desks|dressers|wardrobes)\b"


class TestSingularWording(unittest.TestCase):
    """Bug fix: a single room (one occupant) said 'lofted beds' plural. Wording follows the occupant count everywhere."""

    def texts(self, p):
        L = p["layout"]
        out = [L["strategy_label"]] + L["why"] + [a["label"] for a in p["alternatives"]] + [h["text"] for h in p["storage_hacks"]]
        out += [c["flag"]["rule"] for c in p["check_before_bring"]]
        return out

    def test_single_loft_is_singular_everywhere(self):
        p = plan_for("single-11x13.txt")
        self.assertFalse(p["room"]["shared"])
        self.assertEqual(p["layout"]["strategy_label"], "lofted bed with the desk underneath")
        self.assertIn("Lofting puts the desk under the bed, which frees the desk's floor space.", p["layout"]["why"])
        for t in self.texts(p):
            self.assertNotRegex(t, PLURAL_WORDS, t)
        self.assertEqual(next(a["label"] for a in p["alternatives"] if a["strategy"] == "standard"), "bed on the floor")
        self.assertIn("lofting the bed", [c["flag"]["rule"] for c in p["check_before_bring"]])
        tmp = tempfile.mkdtemp()
        dorm.run((S / "single-11x13.txt").read_text(), tmp)
        self.assertIn("lofted bed with the desk underneath", (Path(tmp) / "layout.svg").read_text())
        self.assertNotIn("lofted beds", (Path(tmp) / "layout.svg").read_text())
        d = dorm.digest(p)
        self.assertIn("Best layout: lofted bed with the desk underneath", d)
        self.assertIn("($100 total)", d)

    def test_single_standard_and_underbed_hack(self):
        p = plan_for("single-11x13.txt", strategy="standard")
        self.assertEqual(p["layout"]["strategy_label"], "bed on the floor")
        for t in self.texts(p):
            self.assertNotRegex(t, PLURAL_WORDS, t)

    def test_double_stays_plural(self):
        p = plan_for("double-12x15.txt")
        self.assertEqual(p["layout"]["strategy_label"], "beds on the floor")
        self.assertEqual(next(a["label"] for a in p["alternatives"] if a["strategy"] == "loft"), "lofted beds with desks underneath")
        lp = plan_for("double-12x15.txt", strategy="loft")
        self.assertIn("Lofting puts each desk under its bed, which frees that desk's floor space.", lp["layout"]["why"])

    def test_checker_message_follows_count(self):
        p = plan_for("single-11x13.txt")
        bad = good_reply(p).replace("- The bed is lofted with the desk underneath.", "").replace("Best layout: lofted bed with the desk underneath", "Best layout: up high")
        bad = bad.replace("Lofting puts the desk under the bed", "Raising puts the desk under the bed").replace("loft", "raise")
        probs = check_dorm.check(bad, p)
        self.assertIn("🛏️ the plan lofts the bed; say so", probs)


class TestShoppingCsv(unittest.TestCase):
    def test_demo_writes_shopping_csv(self):
        import csv
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "dorm.py"), "--demo"], capture_output=True, text=True, cwd=d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout.strip().splitlines()[-1], "Export: .dorm/shopping.csv")
            p = json.loads((Path(d) / ".dorm" / "plan.json").read_text())
            with open(Path(d) / ".dorm" / "shopping.csv", newline="", encoding="utf-8") as f:
                rows = list(csv.reader(f))
        self.assertEqual(rows[0], ["item", "qty", "why", "price_band_low", "price_band_high", "tier", "notes"])
        items = p["shopping"]["items"]
        self.assertEqual(len(rows) - 1, len(items))
        for row, it in zip(rows[1:], items):
            self.assertEqual(row[0], it["name"])
            self.assertEqual(int(row[1]), it["qty"])
            self.assertEqual(row[2], it["why"])
            self.assertEqual(row[3], str(it["your_low"]))
            self.assertEqual(row[4], str(it["your_high"]))
            self.assertIn(row[5], ("must-have", "nice-to-have"))
            self.assertEqual(row[5], it["tier"])
            self.assertIn("check current prices", row[6])
            if it["shared"]:
                self.assertIn("your half", row[6])
        self.assertAlmostEqual(sum(float(r[3]) for r in rows[1:]), p["shopping"]["total_low"], places=2)

    def test_tier_follows_catalog(self):
        cat = {c["id"]: c for c in dorm.load_catalog()}
        for it in plan_for("double-12x15.txt")["shopping"]["items"]:
            self.assertEqual(it["tier"], "must-have" if cat[it["id"]]["essential"] else "nice-to-have")

    def test_checker_allows_saved_line(self):
        p = plan_for("double-12x15.txt")
        self.assertEqual(check_dorm.check(good_reply(p) + "\n📎 Saved: .dorm/shopping.csv (the shopping list as a spreadsheet, rough price bands)\n", p), [])


class TestRecordedRuns(unittest.TestCase):
    def test_every_recorded_run_passes_checker(self):
        for r in sorted((ROOT / "tests" / "runs").glob("*.md")):
            p = json.loads((r.with_suffix(".dorm") / "plan.json").read_text())
            probs = check_dorm.check(r.read_text(), p)
            self.assertEqual(probs, [], f"{r.name}: {probs}")


if __name__ == "__main__":
    unittest.main()
