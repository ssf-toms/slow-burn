# Week Records

One file per week, `athlete/weeks/<ISO week>.md` (e.g. `2026-W44.md`), covering Monday to Sunday. The Check-in writes it for the coming week, whether that's the `/checkin` skill or the solo page (`scripts/solo.py`). Both read and write this same format, so you can switch between them from week to week. The Review section is filled in at the following Check-in. Adjustments are appended as they happen. Terms follow `GLOSSARY.md`.

`athlete/` is ignored by the main repo and is its own git repo, so your Week Records stay private. It holds your Athlete Profile (`athlete/profile.md`, see `docs/athlete-profile.md`) and the Week Records in `athlete/weeks/`. `examples/2026-W44.md` shows a completed Record, for the triathlete in `examples/profile.md`.

## Format

```markdown
---
week: 2026-W44
start: 2026-10-26
level: normal
load_warning: none
ftp: 240
---

# 2026-W44 · Normal

## Plan

| Day | Date  | Session   | Workout                                                                | Add-on                      | Done |
|-----|-------|-----------|------------------------------------------------------------------------|-----------------------------|------|
| Mon | 10-26 | Strength  | physio, kb-goblet-squat, kb-swing, kb-floor-press, kb-row, dead-bug    |                             |      |
| Tue | 10-27 | Quality   | th-2                                                                   |                             |      |
| Wed | 10-28 | Endurance | end-ride-60                                                            | kb-suitcase-carry, bird-dog |      |
| Thu | 10-29 | Quality   | ss-2                                                                   |                             |      |
| Fri | 10-30 | Recovery  | cat-cow, hip-90-90, open-book, couch-stretch, wall-slide, calf-stretch |                             |      |
| Sat | 10-31 | Endurance | end-ride-60-steps                                                      |                             |      |
| Sun | 11-01 | Endurance | end-ride-60-rolling                                                    |                             |      |

## Reasoning

Why this Level, what life looks like this week, any Load Warning and how it was answered, and any change to the Athlete Profile since last week.

## Adjustments

- 10-28: ran instead of riding (sunny) → run-easy-8-10

## Review

- Rides (intervals.icu): count, total time, anything notable
- Reported: runs, swims, strength, mobility, walks you mentioned
- Ladders: th-2 at 6/10 → climb · ss-2 at 8/10 → repeat
- How the week felt

## Next

- Ladders: ride: ss-2 · th-3 · vo2-2 · Tue → vo2max
```

## Fields

**Frontmatter**
- `week`, `start`: the ISO week and its Monday.
- `level`: `light` | `normal` | `push`.
- `load_warning`: `none`, or `"<rule>; accepted"`, or `"<rule>; overridden"`. The rule is one of `2 push weeks`, `3 normal+ weeks`, `form <= -20`, or `ramp > 6`. The Load Warning rules read this together with `level` from the last 3 Records.
- `ftp`: the FTP the week was planned against.

**Plan table.** The client script parses this table, so keep the columns in this order.
- `Session`: `Recovery` | `Quality` | `Endurance` | `Strength` | `Other` | `Test`. `Strength` and `Other` come from the Week Template's cells of those kinds (`docs/athlete-profile.md`). It ends in ` @<place>` when the day isn't at the default Place (`Strength @gym`), copied from the template cell. The Equipment checks and whether a ride is pushed as indoor use that Place; an unknown Place is an error.
- `Workout`: one or more Bank IDs separated by commas, in the order done (`physio, kb-goblet-squat, kb-swing, kb-floor-press, kb-row, dead-bug`). Consecutive Exercise IDs form one composed block, pushed as one note "Strength (N rounds)" with the rounds from `level` (picking rule 6 in `bank/README.md`), or "Mobility (2 rounds)" for `mobility` Exercises (picking rule 9). Mobility and strength Exercises are always separate blocks. So a Workout and a composed block can be paired (`physio, …` above is the athlete's Personal mobility Workout, `athlete/bank/workouts/physio.md`, then strength), and a mobility Workout followed by 2–3 mobility Exercises is one Mobility Session. In a Push week, one Quality ride may carry an Extension, `+<minutes>` after its ID (`th-2 +15`): 10–15 extra minutes at Endurance before the cooldown (picking rule 4 in `bank/README.md`). Leave it empty on a `Recovery` row for a full rest day, such as illness. In a partial week (a Week Record started mid-week), leave both `Session` and `Workout` empty on the unplanned days.
- `Add-on`: empty, or the IDs of 2–4 Exercises separated by commas (`kb-suitcase-carry, bird-dog`), all strength or all mobility, pushed as one note "Add-on (N rounds)". A strength Add-on takes its rounds from `level`, and a mobility one is always 2 rounds. Slow Burn plans only strength Add-ons, on Endurance and Test rows. The athlete may choose either kind on any row with a Session: a strength one on a Quality row is a warning, and so is either kind on a full rest day ("One Session a day" in `docs/planning-rules.md`).
- `Done`, filled at the Review:
  - `✓` done
  - `✓ 6` a Quality Session done, with its effort (1–10)
  - `✓ 8 (2 cut)` the same, with how many reps were cut short. Written only when some were
  - `~` partly done, or `~ (2 cut)` for a Quality Session with reps cut short
  - `✗` missed
  - `↔ run` an Endurance Session swapped for its Alternative, naming the sport (`↔ run`, `↔ swim`, `↔ ride`)

**Adjustments.** One dated line per change. The Plan table is edited to match, so it always shows the current plan, and this list records every change. A day that keeps its Session but gets other Exercises says only that: `end-ride-60, with push-up instead of band-row` or `th-2, with the Add-on cat-cow, open-book`. When a day becomes rest because of illness, end its line with `→ rest (ill)`: the solo page reads it, so it can warn when the first day back is a hard one.

**Review.** Filled at the next Check-in:
- rides come from intervals.icu (completion and time), or are what you report when it isn't connected;
- runs, swims, strength, mobility and walks are what you report;
- the effort for each Quality Session, and any reps cut short, are asked for then.

**Next.** The state carried into the following Check-in:
- the current step on each Ladder, grouped by sport (`ride: ss-2 · th-3 · vo2-2`), after applying the climb rules in `bank/README.md`;
- which Ladder the rotating Quality slot uses next (the first Quality day for the maintainer: `Tue → vo2max`). It can name the sport instead of the day (`ride → vo2max`), as the solo page does. With two sports that have Ladders, name the sport.

**After a profile change,** the last Next block may not fit the profile any more:
- **A sport became Primary since:** the Ladders line names every Primary sport with Ladders, so a sport it leaves out wasn't Primary then. It starts from the starting state below. The same goes when there's no Ladders line at all and no Record has a Quality Session, a test or a Ladder step for the sport.
- **The Record can't show which it is:** the Ladders line is missing though an earlier week had that sport's Ladders, or it leaves out a sport that week had a Quality Session or test for. The line may have been forgotten, so don't start over silently: say so, and let the athlete choose the starting steps.
- **The rotating slot goes through other Ladders now** (picking rule 1 in `bank/README.md`, because the sport has another number of slots) and the one the line names isn't among them: use the first of the new ones.

Tell the athlete what changed, and say it in the week's Reasoning. A line that's there but can't be read is still an error to put right, not a fresh start.

Older Records also carry a "Last FTP test" or "Last run test" line. It isn't needed any more, because tests happen only when the athlete asks: ignore it, and don't copy it forward.

**Profile changes.** When the Athlete Profile changes (new Equipment, a Sport Tier moved, regenerated Week Templates), say so in that week's Reasoning, so the Records explain why the plan's shape changed.

**Older Records.** Records written before the Athlete Profile existed stay as they are. So do Records naming the retired strength IDs (`str-a`, `addon-core`, …) or the retired Core PT Workout: they're history, not pushed again, and `bank/README.md` maps each to its replacement. A Monday row such as `Recovery | pt, str-a` stays as written, and the Load Warning rules only read `level`.

Before the first Record exists, start from the starting steps in `bank/README.md` (set by `experience` in the Athlete Profile; `some` gives ss-2, th-2, vo2-2) and the rotating Quality slot on its first Ladder (threshold for the maintainer).
