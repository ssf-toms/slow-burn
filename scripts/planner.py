#!/usr/bin/env python3
"""The planning rules in code, for solo planning (ADR 0006). No web or network code.

The prose defines the rules: bank/README.md ("picking rule N"), docs/planning-rules.md
and docs/week-records.md. Change a rule there and here in the same commit.

  read_record(path)                      a Week Record as data
  read_state(records, profile, bank)     the state after the last Record, from its Next block
  read_done(text)                        a Done cell as data
  next_state(record, state, bank)        the state after a reviewed week
  load_warnings(records, fitness, profile)

The state maps each Primary sport with Ladders to:
  steps     {ladder: current step}
  cycle     the Ladders its rotating Quality slot goes through: two when the sport has both
            Quality slots (the second slot is always Sweet Spot or Tempo), three when it has one
  rotating  the Ladder the rotating slot uses next
  failed    {ladder: failed attempts in a row on the current step}, zeros left out
Ladder names are the Bank's `ladder` values (sweet-spot, run-tempo, ...).
"""
import datetime as dt
import re
from pathlib import Path

import icu

# Picking rule 1: each sport's Ladders in one-slot rotation order. The first is Sweet Spot,
# or Tempo in its role.
LADDERS = {"ride": ("sweet-spot", "threshold", "vo2max"),
           "run": ("run-tempo", "run-threshold", "run-vo2max")}
STARTING_STEP = {"new": 1, "some": 2, "experienced": 3}  # picking rule 3
TEST_SPIN = "test-spin"  # the easy spin after a test, `kind: test` but not a test itself
SWAP_SPORTS = ("ride", "run", "swim")  # Done `↔ <sport>`, docs/week-records.md
# Next lines older Records carry that no longer matter (docs/week-records.md, "Next").
OLD_NEXT_LINES = re.compile(r"(Last (FTP|run) test\b|(Strength|Add-on)\s*→)", re.I)


class StateError(icu.PlanError):
    """Something in a Record can't be read or is missing: ask the athlete, don't guess."""


# ── reading Records ──────────────────────────────────────────────────────
def read_record(path):
    """A Week Record as data: week, start, level, load_warning, its Plan `days` as
    icu.parse_week gives them, and the lines of its Next block."""
    fm, days = icu.parse_week(path)
    body = icu.split_frontmatter(Path(path).read_text(encoding="utf-8"))[1]
    found = re.search(r"^## Next[ \t]*\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    lines = [re.sub(r"^[-*]\s+", "", l.strip()) for l in (found.group(1) if found else "").splitlines()]
    return dict(week=fm["week"], start=days[0]["date"], level=fm["level"],
                load_warning=fm.get("load_warning"), days=days, next=[l for l in lines if l])


def read_done(text):
    """A Done cell (docs/week-records.md, "Plan table"): its mark (done, partly, missed,
    swapped, or None when empty), a Quality Session's effort, and the sport swapped to."""
    text = text.strip()
    mark, effort, sport = {"": None, "✓": "done", "~": "partly", "✗": "missed"}.get(text, "?"), None, None
    if re.fullmatch(r"✓\s*([1-9]|10)", text):
        mark, effort = "done", int(text[1:])
    elif text.startswith("↔") and text[1:].strip() in SWAP_SPORTS:
        mark, sport = "swapped", text[1:].strip()
    if mark == "?":
        raise StateError(f"can't read the Done value {text!r}")
    return dict(mark=mark, effort=effort, sport=sport)


# ── the state ────────────────────────────────────────────────────────────
def ladder_sports(profile):
    """The Primary sports that have Ladders: the only ones with Quality Sessions
    (generation rule 2, docs/planning-rules.md)."""
    return [s for s in LADDERS if (profile.get("tiers") or {}).get(s) == "primary"]


def ladder_steps(bank, ladder):
    """{step: Workout ID} for one Ladder, lowest step first."""
    steps = {}
    for wid, w in bank.items():
        if w["kind"] == "quality" and w["ladder"] == ladder:
            steps.setdefault(int(w["step"]), wid)
    return dict(sorted(steps.items()))


def rotation_cycle(sport, profile):
    """Picking rule 1: with two slots, the first alternates Threshold and VO2max. With one,
    it goes Sweet Spot (or Tempo) → Threshold → VO2max."""
    two_slots = len(ladder_sports(profile)) == 1
    return LADDERS[sport][1:] if two_slots else LADDERS[sport]


def starting_sport(sport, profile, bank):
    """Before a sport has any history: the starting steps (picking rule 3), and the rotating
    slot on its first Ladder (docs/week-records.md, last paragraph)."""
    step = STARTING_STEP.get(profile.get("experience"))
    if step is None:
        raise icu.ProfileError(f"`experience` must be one of {', '.join(STARTING_STEP)}: "
                               "it sets the starting Ladder steps")
    ladders = dict.fromkeys(w["ladder"] for w in bank.values()
                            if w["kind"] == "quality" and w["sport"] == sport)
    cycle = rotation_cycle(sport, profile)
    return dict(steps={l: min(step, max(ladder_steps(bank, l))) for l in ladders},
                cycle=cycle, rotating=cycle[0], failed={})


def ladder_named(name, sport):
    """The sport's Ladder a Next block calls `name`: "vo2max", "Sweet Spot", "tempo"."""
    def plain(s):
        return re.sub(r"[\s-]+", "-", s.strip().lower()).replace("run-", "", 1)
    return next((l for l in LADDERS[sport] if plain(l) == plain(name)), None)


def read_ladders_line(text, bank):
    """{sport: {steps, rotating}} from the text after `Ladders:`. Without a sport it means
    ride, the older form. ValueError says what can't be read."""
    out, sport = {}, "ride"
    for part in (p.strip() for p in text.split("·")):
        m = re.match(rf"({'|'.join(LADDERS)})\s*:\s*(.*)", part)
        if m:
            sport, part = m.groups()
        label, arrow, name = (x.strip() for x in part.partition("→"))
        if arrow:
            if label in LADDERS:
                sport = label
            elif label not in icu.DAYS:
                raise ValueError(f"{label!r} is not a day or a sport with Ladders")
            ladder = ladder_named(name, sport)
            if not ladder:
                raise ValueError(f"{name!r} is not a {sport} Ladder")
            here = out.setdefault(sport, dict(steps={}, rotating=None))
            if here["rotating"]:
                raise ValueError(f"the {sport} rotating slot is there twice")
            here["rotating"] = ladder
            continue
        w = bank.get(part)
        if not w or w["kind"] != "quality" or w["sport"] != sport:
            raise ValueError(f"{part!r} is not a {sport} Ladder step in the Bank")
        steps = out.setdefault(sport, dict(steps={}, rotating=None))["steps"]
        if w["ladder"] in steps:
            raise ValueError(f"{w['ladder']} twice")
        steps[w["ladder"]] = int(w["step"])
    return out


def read_next(record, profile, bank):
    """{sport: {steps, rotating}} from a Record's Next block (docs/week-records.md, "Next")."""
    def unreadable(line, why):
        return StateError(f"{record['week']}, Next: can't read \"{line}\": {why}")
    found, line_of = {}, {}
    for line in record["next"]:
        if OLD_NEXT_LINES.match(line):
            continue
        m = re.match(r"Ladders:\s*(.*)", line)
        if not m:  # free notes are fine, unless they seem to carry state
            steps = [t for t in re.findall(r"[\w-]+", line) if bank.get(t, {}).get("kind") == "quality"]
            if steps or "→" in line:
                raise unreadable(line, f"it mentions {', '.join(steps) or '→'} "
                                       "but doesn't start with `Ladders:`")
            continue
        try:
            read = read_ladders_line(m.group(1), bank)
        except ValueError as e:
            raise unreadable(line, e) from None
        for sport, here in read.items():
            if sport in found:
                raise unreadable(line, f"{sport} is on an earlier line too")
            found[sport], line_of[sport] = here, line
    sports = ladder_sports(profile)
    if sports and not found:
        raise StateError(f"{record['week']}, Next: no Ladders line")
    for sport in (s for s in sports if s in found):
        here, line = found[sport], line_of[sport]
        missing = [l for l in LADDERS[sport] if l not in here["steps"]]
        if missing:
            raise unreadable(line, f"no {', '.join(missing)} step")
        if not here["rotating"]:
            raise unreadable(line, f"it doesn't say which Ladder the rotating {sport} slot uses next")
        cycle = rotation_cycle(sport, profile)
        if here["rotating"] not in cycle:
            raise unreadable(line, f"the rotating {sport} slot goes between {' and '.join(cycle)} "
                                   f"in this profile, not {here['rotating']}")
    return {s: found[s] for s in sports if s in found}


def read_state(records, profile, bank):
    """The state after the last of `records` (oldest first), read from its Next block. Earlier
    ones only show failed attempts in a row, so pass a few months of them. With no Records it's the starting state, as it is for a sport that became Primary since."""
    found = read_next(records[-1], profile, bank) if records else {}
    state = {}
    for sport in ladder_sports(profile):
        if sport not in found:
            state[sport] = starting_sport(sport, profile, bank)
            continue
        failed = {l: failed_in_a_row(records, l, step, bank) for l, step in found[sport]["steps"].items()}
        state[sport] = dict(found[sport], cycle=rotation_cycle(sport, profile),
                            failed={l: n for l, n in failed.items() if n})
    return state


# ── climbing and rotation ────────────────────────────────────────────────
def outcome(done, cut_short=None):
    """What a Quality Session means for its Ladder, by picking rule 2: "climb", "repeat" or
    "failed", or None when there was no attempt. `cut_short` is the number of reps cut short,
    if known: a Record has no field for it."""
    if done["mark"] == "missed":
        return None
    effort = done["effort"] or 0
    if effort >= 9 or (cut_short or 0) > 1:
        return "failed"
    if effort == 8 or cut_short == 1 or done["mark"] == "partly":
        return "repeat"
    if not effort:
        raise StateError("needs its effort, 1–10 (`✓ 6`)")
    return "climb"


def quality_attempts(record, bank):
    """(Workout, Done, outcome) for each Quality Workout attempted or missed in a Record."""
    for d in record["days"]:
        for wid in d["workouts"]:
            w = bank.get(wid)
            if w is None and d["session"] == "Quality":
                raise StateError(f"{record['week']}, {d['day']}: {wid} is not in the Bank")
            if w is None or w["kind"] != "quality":
                continue
            try:
                done = read_done(d["done"])
                if done["mark"] is None:
                    raise StateError("no Done value")
                if done["mark"] == "swapped":
                    raise StateError("only an Endurance Session can be swapped for its Alternative")
                yield w, done, outcome(done, d.get("cut_short"))
            except StateError as e:
                raise StateError(f"{record['week']}, {d['day']}: {wid}: {e}") from None


def tested_sports(record, bank):
    """The sports with a fitness test done in this Record (picking rule 7)."""
    sports = set()
    for d in (d for d in record["days"] if d["session"] == "Test"):
        tests = [bank[i] for i in d["workouts"]
                 if i != TEST_SPIN and bank.get(i, {}).get("kind") == "test"]
        try:
            done = read_done(d["done"])
        except StateError as e:
            raise StateError(f"{record['week']}, {d['day']}: {e}") from None
        if done["mark"] is None:
            raise StateError(f"{record['week']}, {d['day']}: no Done value")
        if done["mark"] == "done":
            sports |= {w["sport"] for w in tests}
    return sports


def moved(bank, ladder, step, by):
    """`step` moved one up (by=1) or down (by=-1), held at the Ladder's ends."""
    steps = list(ladder_steps(bank, ladder))
    if by > 0:
        return min((s for s in steps if s > step), default=step)
    return max((s for s in steps if s < step), default=step)


def next_state(record, state, bank):
    """The state after `record`, a reviewed week that was planned from `state`.

    A day may carry `cut_short`, the reps cut short in its Quality Session. A Done value the
    rules need but can't use is a StateError naming the day."""
    new = {s: dict(here, steps=dict(here["steps"]), failed=dict(here["failed"]))
           for s, here in state.items()}
    if record["level"] != "light":  # picking rules 1 and 2: a Light week leaves both alone
        for w, done, result in quality_attempts(record, bank):
            if w["sport"] not in new or result is None:
                continue
            here, ladder, step = new[w["sport"]], w["ladder"], int(w["step"])
            # Picking rule 2 moves from the step that was done, normally the current one.
            failed = here["failed"].pop(ladder, 0) if here["steps"].get(ladder) == step else 0
            here["failed"].pop(ladder, None)
            if result == "climb":
                step = moved(bank, ladder, step, 1)
            elif result == "failed" and failed:
                step = moved(bank, ladder, step, -1)
            elif result == "failed":
                here["failed"][ladder] = 1
            here["steps"][ladder] = step
            # Picking rule 1: the rotation moves on only after its Session was done.
            due, cycle = state[w["sport"]]["rotating"], here["cycle"]
            if done["mark"] == "done" and ladder == due:
                here["rotating"] = cycle[(cycle.index(due) + 1) % len(cycle)]
    for sport in tested_sports(record, bank) & set(new):  # picking rule 2, after a retest
        here = new[sport]
        here["steps"] = {l: moved(bank, l, s, -1) for l, s in here["steps"].items()}
        here["failed"] = {}
    return new


def failed_in_a_row(records, ladder, step, bank):
    """Failed attempts at the Ladder's current step since the last one that wasn't
    (picking rule 2). The Next block doesn't hold them, so look back through the Records."""
    count = 0
    for r in reversed(records):
        if r["level"] == "light":
            continue
        try:
            attempts = [(int(w["step"]), result) for w, _done, result in quality_attempts(r, bank)
                        if w["ladder"] == ladder and result]
        except StateError:  # an old Record that can't be read: count only what's certain
            return count
        for at, result in reversed(attempts):
            if at != step or result != "failed":
                return count
            count += 1
    return count


# ── Load Warnings ────────────────────────────────────────────────────────
TRIGGERED, CLEAR, NOT_ENOUGH, NOT_APPLICABLE = "triggered", "clear", "not enough data yet", "n/a"
HISTORY_DAYS = 6 * 7  # ride history rules 3 and 4 need


def load_warnings(records, fitness, profile):
    """The four Load Warning rules (docs/planning-rules.md), in order, each as {rule, status}.
    `rule` is written as `load_warning` in a Record's frontmatter has it.

    `records` are the past weeks, oldest first. `fitness` is intervals.icu wellness rows
    ({id: date, ctl, atl, rampRate}), or None without it. Fetch at least 6 weeks: ride history
    is counted from the first row with any fitness to the latest."""
    levels = [r["level"] for r in records]
    push = len(levels) >= 2 and all(l == "push" for l in levels[-2:])                   # rule 1
    normal = len(levels) >= 3 and all(l in ("normal", "push") for l in levels[-3:])     # rule 2
    form = ramp = NOT_ENOUGH
    if (profile.get("tiers") or {}).get("ride") not in ("primary", "secondary"):
        form = ramp = NOT_APPLICABLE  # generation rule 7
    else:
        rows = sorted((w for w in fitness or [] if w.get("ctl") is not None and w.get("atl") is not None),
                      key=lambda w: w["id"])
        first = next((w for w in rows if w["ctl"] > 0), None)
        if first and days_between(first["id"], rows[-1]["id"]) + 1 >= HISTORY_DAYS:
            latest = rows[-1]
            # rule 3, rounded as `icu.py fitness` prints it
            form = TRIGGERED if round(latest["ctl"] - latest["atl"], 1) <= -20 else CLEAR
            if latest.get("rampRate") is not None:                                      # rule 4
                ramp = TRIGGERED if latest["rampRate"] > 6 else CLEAR
    return [dict(rule="2 push weeks", status=TRIGGERED if push else CLEAR),
            dict(rule="3 normal+ weeks", status=TRIGGERED if normal else CLEAR),
            dict(rule="form <= -20", status=form),
            dict(rule="ramp > 6", status=ramp)]


def days_between(first, last):
    """Days from one ISO date to another."""
    return (dt.date.fromisoformat(last) - dt.date.fromisoformat(first)).days
