# Planning rules

**These rules are also in code,** so that solo planning follows them too: `scripts/planner.py` drafts by them, `scripts/icu.py` checks a week against them, and `scripts/solo_templates.py` checks Week Templates. This page defines the rules. Change it and the code in the same commit (ADR 0006).

The rules for shaping a Week Plan, shared by Setup, the Check-in and the Adjustment, guided or solo. Terms follow `GLOSSARY.md`. The rules for choosing which Workout goes in each slot (Ladders, rotation, FTP test) live in `bank/README.md`. The Athlete Profile format, including the template cell syntax, is in `docs/athlete-profile.md`.

## Generating Week Templates

Every Week Plan starts from the Week Template for its Week Level. The templates aren't fixed: Setup generates Light, Normal and Push from the Athlete Profile, the athlete approves them, and they're stored in the profile (ADR 0003). The Check-in fills the stored template and doesn't regenerate it.

Apply these rules in order:

1. **Training days:** Push has `availability.days_per_week` training days, Normal one fewer, Light two fewer. Every other day is a Recovery Day: a Mobility Session, a walk, rest, or a recovery-type `other` activity. There's always at least one Recovery Day. A strength Add-on makes a Recovery Day a training day, and a mobility Add-on doesn't. In a planned week, no Recovery Day at all is a warning, and so are more training days than the Level has.
2. **Quality slots:** Normal and Push get two Quality Sessions, Light at most one. They go only to Primary sports that have Ladders (`ride` and `run`). With one such sport, it gets both slots. With two, one each, and Light's one slot alternates between them, Light week to Light week. With three, the slots rotate week to week. With none, there are no Quality Sessions and the training days are Endurance, Strength or `Other`.
3. **Tier counts:** each Primary activity is on at least 2 training days a week, each Secondary on 1–2, and each Occasional on at most 1, or only as an Alternative. A strength Add-on counts as a strength day. For the Recovery activities (mobility and walk), a Primary or Secondary Tier is met on Recovery Days as well as training days: a Mobility Session on a Recovery Day counts toward its 2 or 1–2 days. If the training days can't hold every Primary at 2 and every Secondary at 1 (as in a short Light week), the Primaries keep their days and a Secondary that doesn't fit becomes a named Alternative. Judgement fills the remaining days, and the athlete approves the result.
4. **Spacing:** Quality Sessions are never on consecutive days. Strength has no spacing rules of its own.
5. **Fixed days:** the days in `availability.fixed` are placed first, before any other rule fills the week, each at its `@<place>` if it names one (`Wed: strength @gym` becomes `Strength: strength @gym` on Wednesday at every Level). Then mark ` @<place>` on any other day that needs Equipment only a non-default Place has (a swim at the gym's pool). Days at the default Place carry no mark.
6. **Dose:** the template sets the Session kind, and the Level sets each Workout's Dose. The Endurance ride length is the first case of this: a range for each Level (50–60′ in Light, 60–75′ in Normal with at most one 75′ ride, 60–75′ in Push with at least one), plus an optional Extension of one Push Quality ride (picking rule 4 in `bank/README.md`).
7. **Conditional parts:**
   - Tests are optional: one is planned only when the athlete asks for it, and never suggested (picking rule 7 in `bank/README.md`). The FTP test needs ride to be Primary, and the run test needs run to be Primary.
   - Setup asks for `experience` only if ride or run is Primary, and for `threshold_run_pace` only if run is Primary.
   - Load Warning rules 3 and 4 apply only if ride is Primary or Secondary (not Occasional). Otherwise use rules 1 and 2 plus judgement.
   - Setup asks for FTP and heart rate only if ride is tiered.
   - The MyWhoosh steps apply only if a Place has `smart-trainer`.

The same rules hold for every template:
- **One Session a day.** Only an Add-on can follow it: all strength or all mobility, never mixed.
  - **What the draft, Claude and the templates plan by themselves:** strength Add-ons only, after an Endurance Session or a Test Session's easy spin. It needs `strength` tiered.
  - **What the athlete may choose:** either kind, after any Session. Strength needs `strength` tiered, and mobility needs `mobility` tiered. A strength Add-on after a Quality Session is a warning, and a mobility one never is. A full rest day (a Recovery row with no Workout) takes no Add-on: that's a warning too.
- **Pairings:** a Session combines Workouts (such as mobility then strength) only if the pair is in `pairings`. Nothing is ever paired with a Quality Session.
- **Alternatives:** if `alternatives: on`, every Endurance Session names an Alternative in another tiered sport, so you can swap on the day.
- **Equipment:** a Workout or Exercise can be planned only if every tag it needs is at the day's Place: its `@<place>`, or the default Place, the first in `places` (the one exception, `smart-trainer` on a structured ride, is in `docs/athlete-profile.md`). A ride is pushed as indoor only if the day's Place has a smart trainer. A slot the Bank can't fill is listed as a gap in the profile's Notes, and closed only by a checked Personal Workout or Exercise (`/add-workout`).
- **Avoided Exercises:** an Exercise on the profile's `avoid` list is never planned (`docs/athlete-profile.md`).
- **Real life wins.** If the user names a one-off constraint (a busy day, travel), move Sessions around it within the Adjustment rules below rather than forcing the template. A lasting change means re-running Setup.

### Worked example

The maintainer's profile: ride and mobility Primary, strength Secondary, run and walk Occasional, `days_per_week: 6`, `fixed: {}`, `pairings: [mobility+strength]`, `alternatives: on`, and a smart trainer.

| Day | Light | Normal | Push |
|-----|-------|--------|------|
| Mon | Strength: mobility, strength | Strength: mobility, strength | Strength: mobility, strength |
| Tue | Quality: ride | Quality: ride | Quality: ride |
| Wed | Endurance: ride (alt: run) + Add-on | Endurance: ride (alt: run) + Add-on | Endurance: ride (alt: run) + Add-on |
| Thu | Recovery: mobility | Quality: ride | Quality: ride |
| Fri | Recovery: mobility or walk | Recovery: mobility | Endurance: ride (alt: run) |
| Sat | Endurance: ride (alt: run) | Endurance: ride (alt: run) | Endurance: ride (alt: run) |
| Sun | Recovery: mobility | Recovery: mobility or walk | Recovery: mobility or walk |

How the rules were applied:
- **Fixed days:** none. Monday's mobility then strength is the athlete's choice at Setup, not a fixed day, so it can move at an Adjustment. It's a Strength Session, so Monday is a training day.
- **Training days:** 4 (Light), 5 (Normal) and 6 (Push), so Push keeps Sunday as a Recovery Day.
- **Quality:** ride is the only Primary sport with Ladders, so it gets both slots, Tuesday and Thursday. Light keeps one, on Tuesday (an easy Sweet Spot, see rule 1 in `bank/README.md`).
- **Tiers:** ride is on at least 2 days at every Level. Mobility is on Monday and at least one Recovery Day. Strength is Monday plus Wednesday's Add-on. Run is an Alternative only, and the walk can replace mobility on at most one Recovery Day a week.
- **Dose:** Light rides are 50–60′, Normal 60–75′ with Saturday as its one 75′ ride, and Push 60–75′ with at least Saturday at 75′.

## Off-rule days

An off-rule day is one the athlete chose although it goes against these rules, such as a strength Add-on after a Quality Session. The athlete may choose any, solo or guided, but Claude never proposes one.

`push-week` refuses a plan with plan warnings (one row breaks a rule), and lists them. Week warnings (such as Quality Sessions on consecutive days) are printed without stopping it, so they need no flag. In a guided week, take each plan warning by whose choice it was:

- **The athlete's:** they asked for it in this conversation, or it was already in a week they planned solo. Leave the day as it is. List these warnings in plain words and ask whether to push anyway. After a yes, run `push-week` again with `--allow-warnings`. After a no, change the day with them.
- **Claude's own:** fix the plan. If you can't tell whose it was, ask.

The flag lets every warning through, not only the ones the athlete said yes to, so fix Claude's own first. If a later run lists a new warning, ask again. Real errors, listed under "Plan problems", are refused even with the flag: fix them.

## Load Warnings

Evaluate the rules at every Check-in, and report each one as triggered, clear or not applicable:

1. **2 Push weeks:** the last two Week Records were both `push`.
2. **3 Normal+ weeks:** the last three Week Records were all `normal` or `push`.
3. **Form ≤ −20:** intervals.icu form (fitness minus fatigue) on the latest day.
4. **Ramp > 6:** the intervals.icu ramp rate on the latest day.

- **If any rule triggers,** recommend Light and say which rule triggered. It's advice only: the user decides, and the outcome goes in `load_warning` as `"<rule>; accepted"` or `"<rule>; overridden"`.
- **Rules 3 and 4 apply only if ride is Primary or Secondary** (not Occasional, generation rule 7). Otherwise report them as not applicable and use rules 1 and 2 plus judgement about the reported Sessions.
- **Rules 3 and 4 count rides only** (ADR 0002). Weigh the runs and other Sessions the user reports by judgement, and mention that you did.
- **Rules 3 and 4 need at least 6 weeks of ride history.** Until then, report them as "not enough data yet" and rely on rules 1 and 2.

## Adjustment rules

When a Week Plan changes mid-week:

- **Quality Sessions:** keep them on non-consecutive days, with at least one non-Quality day between.
- **A missed Quality Session** is dropped. It moves only into a day that keeps the spacing above and replaces an Endurance Session.
- **Endurance Sessions** swap freely: to their Alternative (if `alternatives: on`), or between days.
- **Recovery Days** stay in the week. They are a Mobility Session, a walk, rest, or a recovery-type `other` activity. When a day is lost and the week has no Recovery Day to spare, an Endurance Session gives way first.
- **An unavailable day** becomes rest, and counts as one of the week's Recovery Days. Its Session moves onto a template Recovery Day if the week then still has as many Recovery Days as the template, otherwise onto an Endurance day. A Quality Session moves only where the spacing allows. A Session with nowhere to go is dropped. So is an `other` activity on its day in `availability.fixed`, such as a class: it can't move. A Recovery Day in `availability.fixed` stays as it is. An Endurance Session that gives way to a Quality Session takes a Recovery Day the same way, if there's one to spare.
- **One Session a day** still holds, with its Add-on rules.
- **No Workout to fill a Session:** if a moved or swapped Session has no Workout the profile can fill (missing Equipment, or a gap in the Bank), flag it to the user. Fill it only from the Workout Bank, Core or Personal; a new Personal Workout goes through `/add-workout` first.
- **Illness:** each sick day becomes a Recovery row with an empty Workout (rest). The first day back is Endurance or a walk, never Quality. A walk on a Recovery Day counts as that first day; mobility and rest don't. A strength Add-on makes its day a training day here too, so mobility followed by one is a first day back that isn't easy. Endurance or a walk is still an easy one, whatever its Add-on. If symptoms are above the neck only (a cold) and mild, a walk is fine. This holds at a Check-in too: if last week ended in illness, and the coming week's first day back isn't Endurance or a walk, an Endurance Session changes places with whatever was there, or if none can without putting Quality Sessions on consecutive days, that day becomes a walk. An `other` activity on its day in `availability.fixed`, such as a class, can't move: it's dropped, and the day becomes a walk. In solo, the page asks whether the athlete is just back from being ill.
