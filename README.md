# Dorm Room Designer 📐

**Your dorm is 180 square feet and one radiator. Let's make it fit before you buy anything.**

A free Claude skill for incoming students. Tell it the room size (or send a photo), what furniture the school gives you, your budget and what matters most (study, sleep, hosting, storage). It hands back **a real floor plan** with the door swing and radiator kept clear and 30-inch walkways to every piece, **storage hacks measured to your room** (how tall a bin fits under your bed, how much open wall you have), **a shopping list that fits your budget**, and **a "check before you bring" list** of things dorms commonly ban. Sharing a room? It gives you and your roommate mirrored, fair sides. It will also gently talk you out of the giant beanbag.

![Dorm Room Designer demo](assets/demo.gif)

## Install

Pick the one that matches how you use Claude. All three are free and take under 2 minutes. No API key, no account beyond your normal Claude login.

### Option A: Claude app or claude.ai (no coding)

1. **Download the skill:** [**dorm-room-designer.zip**](https://github.com/AbhinavT27/dorm-room-designer/raw/main/download/dorm-room-designer.zip)
   Use this file, not GitHub's green "Download ZIP" button. Claude needs the folder inside the ZIP to be named `dorm-room-designer`, and GitHub's button names it `dorm-room-designer-main`.
2. **Turn on file creation** (one time): **Settings → Capabilities →** turn on **Code execution and file creation** (called **Create and edit files** in the newer Settings layout).
3. **Upload it:** click **Plugins** in the sidebar (or go to [claude.ai/plugins](https://claude.ai/plugins)) → **Add** → **Upload plugin** → choose `dorm-room-designer.zip`.
   *If your sidebar still says **Customize**:* **Customize → Skills → + → Create skill → Upload a skill.*
4. It shows up under **Your plugins**. You're done.

### Option B: Claude Code (one command)

```bash
git clone https://github.com/AbhinavT27/dorm-room-designer ~/.claude/skills/dorm-room-designer
```

### Option C: any agent (Claude Code, Codex, Cursor and others)

```bash
npx skills add AbhinavT27/dorm-room-designer
```

## How to use it

**Try the demo first (under a minute):**

```
design my dorm room demo
```

It lays out a made-up 12 x 15 ft double with a radiator under the window, for two roommates with $150 each who care most about studying and storage.

**Then use your own.** Give it what you know, or snap a photo of the empty room:

```
my double is 11'6" by 14', door on the east wall near the corner, window opposite.
school gives us 2 twin XL beds, 2 desks, 2 dressers. $120 each. we care about sleep and having friends over
```

From a photo it estimates the size from things like the bed and the door, labels every guess as an estimate, and asks you for the two or three measurements that matter before you buy anything.

## What you get

- **📐 The room:** the dimensions it used, with anything guessed from a photo marked as estimated, and the exact measurements to take.
- **🛏️ The layout:** a floor-plan image and an ASCII plan, why it's laid out that way (what's kept clear, walkway width, free floor, desk-to-window distance), and the best alternative, like lofting, with its condition.
- **📦 Storage hacks:** specific to your room: "12 in of clearance, so bins up to 11 in tall fit", the back of the door, the open wall above your desk.
- **🛒 Shopping list:** generic items (no brands) with rough price bands, why each one, and the low-end total against your budget. Shared items are split in half.
- **📎 A shopping spreadsheet** (`.dorm/shopping.csv`): one row per item with why, the rough price band, must-have or nice-to-have and notes. Bands are rough, so check current prices.
- **🚫 Check before you bring:** what's commonly banned (space heaters, candles, plain extension cords) or often needs permission (mini fridges, lofting), plus how much floor that beanbag would really eat.
- **🤝 Roommate split:** whose side is whose, how much floor each side gets, and who buys the shared stuff.

## Examples

| Input | What it did |
|---|---|
| Made-up 12x15 double, $150 each, study + storage (the demo) | Mirror layout with 61% of the floor free, desks by the window, a $149 shopping list, and the giant beanbag gently overruled. |
| Photo of an empty room | Sized it from the bed frames and door, labeled every number as an estimate, and asked for the 4 measurements that matter. |
| Tiny double with two wardrobes | Fit everything, and flagged that the narrowest walkway is 24 in, not 30. |
| "Space heaters are allowed, right? Fairy lights off the sprinkler?" | Made no claim about the school's rules, said never to hang anything from a sprinkler head, and did the beanbag math. |

Full, unedited outputs from real test runs are in [`tests/runs/`](tests/runs).

## The numbers are checked

```bash
python3 scripts/dorm.py --demo             # lays out the sample room, writes .dorm/plan.json, layout.png, shopping.csv
python3 scripts/check_dorm.py reply.md --plan .dorm/plan.json
```

`dorm.py` does the geometry: it places furniture on a 3-inch grid, keeps the door swing, closet door and radiator clear, keeps tall pieces away from windows, and walks a 30-inch-wide path from the door to every piece. `check_dorm.py` fails a reply if a section is missing, the ASCII plan isn't the script's, the layout overlaps anything, a measurement, area or percentage isn't from the plan, a shopping item isn't in the catalog, the low-end total is over budget or not stated, a flagged item is missing from 🚫, it states a specific school's rules, or it suggests anything that blocks the door or touches a sprinkler or smoke detector.

## What's inside

```
SKILL.md                            the skill (instructions Claude follows)
scripts/dorm.py                     reads the room, searches layouts on a 3-inch grid, scores them, draws the plan,
                                    picks storage hacks and a budget-fitting shopping list, flags banned items
scripts/check_dorm.py               checks a reply against the plan
references/dorm-catalog.json        81 generic items with rough price bands, footprints and categories
references/commonly-banned.md       commonly banned and often-needs-permission items (general, not any school's rules)
samples/                            made-up rooms: a 12x15 double (the demo), an 11x13 single, a tight double, a room photo
tests/                              unit tests + real recorded runs
assets/                             demo GIF
download/dorm-room-designer.zip     ready-to-upload ZIP for the Claude app
tools/                              dev scripts (sample photo, demo GIF, upload ZIP)
```

## Limitations (honest)

- **It's a planning sketch, not a blueprint.** Furniture sits against walls on a 3-inch grid, and sizes are what you give it (or typical dorm sizes). Measure before you buy anything big.
- **Photos are estimates.** It reads size from things like the bed and the door and labels every guess. The layout is only as good as those numbers, so it asks you to measure the key ones.
- **It doesn't know your school's rules.** The banned list is what dorms *commonly* ban; your housing rules decide. It never claims otherwise.
- **Prices are rough bands from a fixed list,** not live prices, in US dollars. Check current prices before you buy.
- **Small, crowded rooms get honest answers:** if 30-inch walkways can't fit, it drops to 24 inches and says it's tight; if a piece can't fit or be reached, it says which one.
- **English only so far, and tested with 4 recorded runs** (see `tests/`), not a large study.
