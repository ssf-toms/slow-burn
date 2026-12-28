#!/usr/bin/env python3
"""The planning rules in code, for solo planning (ADR 0006). No web or network code.

The prose defines the rules: bank/README.md ("picking rule N"), docs/planning-rules.md
and docs/week-records.md. Change a rule there and here in the same commit.

  read_record(path)                      a Week Record as data
  read_state(records, profile, bank, chosen)
                                         the state after the last Record, from its Next block
  read_done(text), done_text(done)       a Done cell as data, and back
  next_state(record, state, bank)        the state after a reviewed week
  ladder_moves(record, state, bank)      what each Quality attempt in it does to its Ladder
  load_warnings(records, fitness, profile)
  read_profile(text), load_profile()     the profile with its Week Templates and Notes
  load_records()                         every Week Record, oldest first
  target_week(records)                   the Monday to plan
  draft(profile, bank, state, records, level, unavailable, start, after_illness)
                                         a drafted week
  swaps(plan, day, profile, bank, state, records, exercise)    what could replace a Session
  choices(plan, day, profile, bank, state, records)            anything a day could hold, by kind
  addons(plan, day, profile, bank, state, records)             the Add-ons a day could have
  additions(plan, day, field, kind, profile, bank, state, records)
                                         the Exercises that could join an Add-on or a Session
  without(d, bank, exercise)             a day without one Exercise, or without its Add-on
  addon_kinds(d, profile), takes_exercises(d)
                                         what a day can be given: an Add-on, more Exercises
  step_warnings(days, state, bank)       Ladder steps above the athlete's own
  move(plan, day, to, profile, bank)     a Session moved to another day, and what that changes
  open_record(path)                      a Week Record with the version a save needs
  save_checkin(plan, bank, profile, review)
  save_adjustment(path, version, days, changes, reason, bank, profile, today)

`planner.py draft --level normal` prints a draft and writes nothing.

The state maps each Primary sport with Ladders to:
  steps     {ladder: current step}
  cycle     the Ladders its rotating Quality slot goes through: two when the sport has both
            Quality slots (the second slot is always Sweet Spot or Tempo), three when it has one
  rotating  the Ladder the rotating slot uses next
  failed    {ladder: failed attempts in a row on the current step}, zeros left out
  changed   only after a profile change: what it did to the sport's Ladders (read_state)
Ladder names are the Bank's `ladder` values (sweet-spot, run-tempo, ...).
"""
import datetime as dt
import hashlib
import itertools
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import Counter
from pathlib import Path
from typing import NamedTuple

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


class StepsUnclear(StateError):
    """The Records don't show where the Ladders of these `sports` are: let the athlete choose."""
    def __init__(self, week, sports):
        super().__init__(f"{week}, Next: no Ladders line for {' or '.join(sports)}, though an earlier week had hard "
                         "Sessions or steps for it. Write the line, or choose its starting steps on the solo page")
        self.sports = sports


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


DONE_MARKS = {"done": "✓", "partly": "~", "missed": "✗", "swapped": "↔", None: ""}


def read_done(text):
    """A Done cell (docs/week-records.md, "Plan table"): its mark (done, partly, missed,
    swapped, or None when empty), a Quality Session's effort and `cut`, the reps cut short in
    it, and the sport swapped to. What the cell doesn't say is None."""
    text = text.strip()
    cut = re.search(r"\s*\(([1-9]\d*) cut\)$", text)
    rest = text[:cut.start()] if cut else text
    mark, effort, sport = {"": None, "✓": "done", "~": "partly", "✗": "missed"}.get(rest, "?"), None, None
    if re.fullmatch(r"✓\s*([1-9]|10)", rest):
        mark, effort = "done", int(rest[1:])
    elif rest.startswith("↔") and rest[1:].strip() in SWAP_SPORTS:
        mark, sport = "swapped", rest[1:].strip()
    if mark == "?" or cut and not (effort or mark == "partly"):
        raise StateError(f"can't read the Done value {text!r}")
    return dict(mark=mark, effort=effort, sport=sport, cut=int(cut.group(1)) if cut else None)


def done_text(done):
    """What read_done reads, as the text of the cell. `cut` is written only when reps were cut."""
    extra = done.get("effort") or done.get("sport")
    return (DONE_MARKS[done["mark"]] + (f" {extra}" if extra else "")
            + (f" ({done['cut']} cut)" if done.get("cut") else ""))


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


def starting_sport(sport, profile, bank, experience=None):
    """Before a sport has any history: the starting steps (picking rule 3) for `experience`, the
    profile's if left out, and the rotating slot on its first Ladder (docs/week-records.md, last
    paragraph)."""
    step = STARTING_STEP.get(experience or profile.get("experience"))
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


def ladder_ids(line, bank):
    """The Ladder steps a line of text names, by Workout ID."""
    return [t for t in re.findall(r"[\w-]+", line) if bank.get(t, {}).get("kind") == "quality"]


def read_next(record, profile, bank):
    """{sport: {steps, rotating}} from a Record's Next block (docs/week-records.md, "Next"). A
    sport the block doesn't mention is left out. A `rotating` Ladder may be one that the
    profile's slots don't go through any more."""
    def unreadable(line, why):
        return StateError(f"{record['week']}, Next: can't read \"{line}\": {why}")
    found, line_of = {}, {}
    for line in record["next"]:
        if OLD_NEXT_LINES.match(line):
            continue
        m = re.match(r"Ladders:\s*(.*)", line)
        if not m:  # free notes are fine, unless they seem to carry state
            steps = ladder_ids(line, bank)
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
    for sport in (s for s in sports if s in found):
        here, line = found[sport], line_of[sport]
        missing = [l for l in LADDERS[sport] if l not in here["steps"]]
        if missing:
            raise unreadable(line, f"no {', '.join(missing)} step")
        if not here["rotating"]:
            raise unreadable(line, f"it doesn't say which Ladder the rotating {sport} slot uses next")
    return found


def had_ladders(record, sport, bank):
    """Whether a Record shows that the sport was Primary: a Quality or Test Session in its Plan, or
    a step in its Next block. A Quality Workout the Bank has lost could be any sport's."""
    planned = [(d, bank.get(i)) for d in record["days"] for i in d["workouts"]]
    return any(d["session"] == "Quality" if w is None else w["sport"] == sport and w["kind"] in ("quality", "test")
               for d, w in planned) or any(bank[i]["sport"] == sport for line in record["next"] for i in ladder_ids(line, bank))


def read_state(records, profile, bank, chosen=None):
    """The state after the last of `records` (oldest first), read from its Next block. Earlier
    ones show failed attempts in a row, and whether a sport was Primary before: pass them all.
    With no Records it's the starting state.

    When the profile changed since (docs/week-records.md, "After a profile change"), a sport's
    `changed` says what that did: "new", it became Primary and has the starting state; "rotation",
    the rotating slot goes through other Ladders now. If a sport is missing from the Next block but
    may have been Primary already, that's StepsUnclear, unless `chosen` has where the athlete wants
    it to start, {sport: experience}: then it's "chosen"."""
    found = read_next(records[-1], profile, bank) if records else {}
    state, unclear = {}, []
    for sport in ladder_sports(profile):
        if sport not in found:
            # A Ladders line names every sport that was Primary, so with one only its own week counts.
            if any(had_ladders(r, sport, bank) for r in (records[-1:] if found else records)):
                start = (chosen or {}).get(sport)
                if start is None:
                    unclear.append(sport)
                    continue
                state[sport] = dict(starting_sport(sport, profile, bank, start), changed="chosen")
            else:
                state[sport] = dict(starting_sport(sport, profile, bank), **({"changed": "new"} if records else {}))
            continue
        cycle = rotation_cycle(sport, profile)
        failed = {l: failed_in_a_row(records, sport, l, profile, bank) for l in found[sport]["steps"]}
        state[sport] = dict(found[sport], cycle=cycle, failed={l: n for l, n in failed.items() if n})
        if found[sport]["rotating"] not in cycle:
            state[sport].update(rotating=cycle[0], changed="rotation")
    if unclear:
        raise StepsUnclear(records[-1]["week"], unclear)
    return state


# ── climbing and rotation ────────────────────────────────────────────────
def outcome(done):
    """What a Quality Session means for its Ladder, by picking rule 2: "climb", "repeat" or
    "failed", or None when there was no attempt."""
    if done["mark"] == "missed":
        return None
    effort, cut = done["effort"] or 0, done["cut"] or 0
    if effort >= 9 or cut > 1:
        return "failed"
    if effort == 8 or cut == 1 or done["mark"] == "partly":
        return "repeat"
    if not effort:
        raise StateError("needs its effort, 1–10 (`✓ 6`)")
    return "climb"


def quality_attempts(record, bank):
    """(day, Workout, Done, outcome) for each Quality Workout attempted or missed in a Record."""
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
                yield d["day"], w, done, outcome(done)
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


def after_attempt(bank, ladder, own, failed, step, result):
    """Picking rule 2: (the athlete's step, failed attempts in a row on it) after an attempt at
    `step`, from `own` and `failed` before it. Another step than their own never moves them down."""
    if step != own:
        return (moved(bank, ladder, step, 1), 0) if step > own and result == "climb" else (own, failed)
    if result == "climb":
        return moved(bank, ladder, own, 1), 0
    if result == "failed":
        return (moved(bank, ladder, own, -1), 0) if failed else (own, 1)
    return own, 0


def ladder_moves(record, state, bank):
    """What each Quality attempt in a week planned from `state` does to its Ladder, in day order,
    each from where the one before left it: day, workout, done, result (see outcome), own and
    step, the athlete's step before and after, and failed, the failed attempts in a row after.
    Missed Sessions and sports whose Ladders aren't tracked are left out."""
    here, out = {}, []
    for day, w, done, result in quality_attempts(record, bank):
        if w["sport"] not in state or result is None:
            continue
        sport, ladder, step = state[w["sport"]], w["ladder"], int(w["step"])
        own, failed = here.get(ladder) or (sport["steps"].get(ladder, step), sport["failed"].get(ladder, 0))
        here[ladder] = after_attempt(bank, ladder, own, failed, step, result)
        out.append(dict(day=day, workout=w, done=done, result=result, own=own,
                        step=here[ladder][0], failed=here[ladder][1]))
    return out


def next_state(record, state, bank):
    """The state after `record`, a reviewed week that was planned from `state`.

    A Done value the rules need but can't use is a StateError naming the day."""
    new = {s: dict(here, steps=dict(here["steps"]), failed=dict(here["failed"]))
           for s, here in state.items()}
    for m in ladder_moves(record, state, bank):
        sport, ladder = m["workout"]["sport"], m["workout"]["ladder"]
        here = new[sport]
        here["steps"][ladder] = m["step"]
        here["failed"].pop(ladder, None)
        if m["failed"]:
            here["failed"][ladder] = m["failed"]
        # Picking rule 1: the rotation moves on only after its Session was done, at the athlete's
        # step or above.
        due, cycle = state[sport]["rotating"], here["cycle"]
        if m["done"]["mark"] == "done" and ladder == due and int(m["workout"]["step"]) >= m["own"]:
            here["rotating"] = cycle[(cycle.index(due) + 1) % len(cycle)]
    for sport in tested_sports(record, bank) & set(new):  # picking rule 2, after a retest
        here = new[sport]
        here["steps"] = {l: moved(bank, l, s, -1) for l, s in here["steps"].items()}
        here["failed"] = {}
    return new


def failed_in_a_row(records, sport, ladder, profile, bank):
    """Failed attempts in a row at the Ladder's step in the last Next block (picking rule 2). No
    Next block holds them, so go through the Records again. The steps are the ones each Next
    block gives: where that isn't what the week's attempts led to, the count starts over."""
    own, failed = None, 0
    for r in records:
        try:
            wrote = read_next(r, profile, bank).get(sport, {}).get("steps", {}).get(ladder)
        except StateError:
            wrote = None
        own = wrote if own is None else own  # the first one doesn't say where its week started
        try:
            for _day, w, _done, result in quality_attempts(r, bank):
                if w["ladder"] == ladder and result and own is not None:
                    own, failed = after_attempt(bank, ladder, own, failed, int(w["step"]), result)
            if sport in tested_sports(r, bank):
                own, failed = None, 0
        except StateError:  # an old Record that can't be read: count only what's certain
            own, failed = None, 0
        if own != wrote:
            own, failed = wrote, 0
    return failed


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


# ── drafting a week ──────────────────────────────────────────────────────
REST = "rest"
# What may fill a Week Template cell of each kind (docs/athlete-profile.md, "Week Templates"),
# besides `other:<id>` on Recovery and Other days.
FILLS = {"Recovery": (icu.MOBILITY, "walk", REST), "Quality": tuple(LADDERS),
         "Endurance": tuple(icu.LENGTHS), "Strength": (icu.MOBILITY, "strength", "walk"), "Other": ()}
CELL = re.compile(r"(?P<kind>\w+)\s*:\s*(?P<fill>.+?)(?:\s*\(alt:\s*(?P<alt>\w+)\s*\))?"
                  r"(?P<addon>\s*\+\s*Add-on)?(?:\s+@(?P<place>\S+))?")
LADDER_NAMES = {"sweet-spot": "Sweet Spot", "threshold": "Threshold", "vo2max": "VO2max",
                "run-tempo": "Tempo", "run-threshold": "Threshold", "run-vo2max": "VO2max"}
# Exercises the draft aims for (picking rules 6 and 9): the top of 5–6 and 2–3, because six
# patterns fill a Session, and the least a composed Mobility Session holds.
STRENGTH_SIZE, ADD_ON_SIZE, MOBILITY_SIZE = 6, 3, icu.MOBILITY_BLOCK[0]
# Picking rule 6, Loaded first: the Equipment that counts as weights, and the patterns it's for.
WEIGHTS = {"kettlebell", "dumbbells", "barbell", "cable", "machines"}
LOADED_PATTERNS = ("squat", "hinge", "push", "pull")
# The kinds a free choice starts with (picking rule 10), in the order they're offered.
CHOICES = ("hard", "easy", "strength", icu.MOBILITY, "walk", REST, "other")
ADD_ONS = ("strength", icu.MOBILITY)  # the kinds of Add-on an athlete can choose, never mixed
GROUPED_BY = {"strength": "pattern", icu.MOBILITY: "area"}  # what composed Exercises of each kind vary by
TIERS = ("primary", "secondary", "occasional")
COMPOSED = "composed"  # a Mobility Session made of Exercises, next to the whole Workouts' IDs


def read_profile(text):
    """An Athlete Profile file as data: its frontmatter fields, plus `templates`
    ({level: {day: cell}}) and `notes`, the free text, which no rule here can follow."""
    profile, body = icu.split_frontmatter(text)

    def section(title):
        found = re.search(rf"^## {title}[ \t]*\n(.*?)(?=^## |\Z)", body, re.S | re.M)
        return found.group(1).strip() if found else ""
    rows = [[c.strip() for c in l.strip().strip("|").split("|")]
            for l in section("Week Templates").splitlines() if l.startswith("|")]
    levels = [h.lower() for h in rows[0][1:]] if rows else []
    cells = {r[0]: r[1:] for r in rows[2:]}
    if set(levels) != set(icu.QUALITY_MAX) or list(cells) != icu.DAYS \
            or any(len(r) != len(levels) for r in cells.values()):
        raise icu.ProfileError("no `## Week Templates` table with Light, Normal and Push columns "
                               "and a row for each day, Mon to Sun (docs/athlete-profile.md)")
    templates = {l: {day: r[i] for day, r in cells.items()} for i, l in enumerate(levels)}
    return dict(profile, templates=templates, notes=section("Notes"))


def load_profile():
    """The athlete's profile, from ATHLETE_DIR as icu.py finds it, with its templates and Notes."""
    icu.load_profile()  # says what to do when there isn't one
    return read_profile((icu.athlete_dir() / "profile.md").read_text(encoding="utf-8"))


def load_records():
    """Every Week Record in ATHLETE_DIR/weeks, oldest first. A PlanError names the file it's in."""
    def read(path):
        try:
            return read_record(path)
        except KeyError as e:
            raise icu.PlanError(f"{path.name}: no {e} in the frontmatter") from None
        except (icu.PlanError, ValueError) as e:
            raise icu.PlanError(f"{path.name}: {e}") from None
    return sorted((read(p) for p in (icu.athlete_dir() / "weeks").glob("*.md")), key=lambda r: r["start"])


def parse_cell(text):
    """A Week Template cell as data. `options` holds what each ` or ` choice is made of."""
    m = CELL.fullmatch(text.strip())
    options = [[a.strip() for a in o.split(",")] for o in re.split(r"\s+or\s+", m["fill"])] if m else []
    if not m or m["kind"] not in FILLS or not all(
            a in FILLS[m["kind"]] or (a.startswith(icu.OTHER) and m["kind"] in ("Recovery", "Other"))
            for o in options for a in o):
        raise icu.ProfileError(f"can't read {text!r}")
    return dict(kind=m["kind"], options=options, alt=m["alt"], addon=bool(m["addon"]), place=m["place"])


def template_cells(profile, level):
    """{day: parsed cell} for one Level."""
    cells = {}
    for day, text in profile["templates"][level].items():
        try:
            cells[day] = parse_cell(text)
        except icu.ProfileError as e:
            raise icu.ProfileError(f"Week Templates, {day}, {level}: {e}") from None
    return cells


def long_days(profile):
    """{sport: its long day} for picking rule 4. The profile has no field for it, so it's the
    sport's Endurance day in the Push template: Saturday, else Sunday, else its last one."""
    days = {}
    for day, cell in template_cells(profile, "push").items():
        for sport in {a for o in cell["options"] for a in o} if cell["kind"] == "Endurance" else ():
            days.setdefault(sport, []).append(day)
    return {sport: longest_of(on) for sport, on in days.items()}


def longest_of(days):
    return next((d for d in ("Sat", "Sun") if d in days), days[-1])


def unloaded(w):
    """Whether a Strength Session would rather have another Exercise: one that uses weights."""
    return w["pattern"] in LOADED_PATTERNS and not WEIGHTS & set(w["equipment"])


def activity_name(option):
    """A template option in words: "mobility and strength"."""
    return " and ".join(a.removeprefix(icu.OTHER) for a in option)


def classes(cells, profile):
    """The days whose cell is a class: an `other` activity on its day in `availability.fixed`. It
    never moves."""
    fixed = (profile.get("availability") or {}).get("fixed") or {}
    return {d for d, c in cells.items() if c and c["kind"] == "Other" and fixed.get(d, "").startswith(icu.OTHER)}


def fit(cells, unavailable, profile):
    """The Adjustment rules for unavailable days (docs/planning-rules.md): each becomes rest and
    counts as one of the week's Recovery Days, so its Session can move onto a template Recovery
    Day, or else onto an Endurance day, where an Endurance Session gives way. Quality moves only
    where the spacing allows. A Session with nowhere to go is dropped, and so is a class (an
    `other` activity) on its day in `fixed`. Returns the cells, with None for an unavailable
    day, and {day: what happened to it}."""
    out = {day: None if day in unavailable else cell for day, cell in cells.items()}
    notes = {day: [f"{day} is unavailable, so it's rest."] for day in icu.DAYS if day in unavailable}
    fixed = (profile.get("availability") or {}).get("fixed") or {}
    long = set(long_days(profile).values())
    index = icu.DAYS.index
    dropped = classes(cells, profile) & unavailable
    for day in dropped:
        notes[day].append("Its Other Session is dropped: it's always on that day.")
    displaced = {}  # {Endurance day: the unavailable day whose Quality Session took it}

    def free(kind):
        """The days a Session of this kind may move onto. A Recovery Day in `fixed` stays one."""
        return [d for d, c in out.items() if c and c == cells[d] and (
            c["kind"] == "Recovery" and d not in fixed or c["kind"] == "Endurance" and kind != "Endurance")]

    def spaced(targets):
        quality = {index(d) for d, c in out.items() if c and c["kind"] == "Quality"}
        landed = [index(t) for t in targets if t]
        return not any(abs(t - q) == 1 for t in landed for q in quality | set(landed))

    # The harder to place first, and Endurance last: it's what gives way.
    for kind in ("Quality", "Strength", "Other", "Endurance"):
        movers = [d for d in icu.DAYS if cells[d]["kind"] == kind and (d in unavailable or d in displaced)
                  and d not in dropped]

        def cost(targets):
            """Fewest dropped, then onto Recovery Days, then away from fixed and long days, then
            the nearest."""
            pairs = [(m, t) for m, t in zip(movers, targets) if t]
            easy = [t for _, t in pairs if cells[t]["kind"] == "Endurance"]
            return (targets.count(None), len(easy), sum(t in fixed for t in easy), sum(t in long for t in easy),
                    sum(abs(index(m) - index(t)) for m, t in pairs), [index(t) for _, t in pairs])
        plans = [t for t in itertools.product(free(kind) + [None], repeat=len(movers))
                 if len(set(t) - {None}) == len(t) - t.count(None) and (kind != "Quality" or spaced(t))]
        for day, target in zip(movers, min(plans, key=cost)):
            if target is None:
                if day in displaced:
                    notes[day].append("There's no Recovery Day to spare for that one, so it's dropped.")
                    continue
                why = ("no free day keeps Quality Sessions apart" if kind == "Quality" else
                       "there's no Recovery Day to spare" if kind == "Endurance" else "there's no day left for it")
                notes[day].append(f"Its {kind} Session is dropped: {why}.")
                continue
            if day in displaced:
                notes[day].append(f"That one moves to {target}.")
                notes[target] = [f"Moved from {day}, which has {displaced[day]}'s Quality Session now."]
            else:
                notes[day].append(f"Its {kind} Session moves to {target}.")
                notes[target] = [f"Moved from {day}, which is unavailable, in place of "
                                 + replaced_name(cells[target])]
            if cells[target]["kind"] == "Endurance":
                if kind == "Quality":
                    displaced[target] = day
                else:
                    notes[target].append("There's no Recovery Day to spare for that one, so it's dropped.")
            out[target] = cells[day]
    return out, notes


def hard_day_back(days):
    """The Illness rule (docs/planning-rules.md): the first day back, if it isn't Endurance or a
    walk, or None. `days` are (day, Session kind, what it holds as the template's activities,
    whether a strength Add-on follows). A walk on a Recovery Day is a day back, but mobility and
    rest aren't, unless a strength Add-on makes them a training day."""
    for day, kind, activities, strength_addon in days:
        if kind == "Endurance" or kind == "Recovery" and "walk" in activities:
            return None
        if icu.is_training(kind, strength_addon):
            return day
    return None


def ease_in(cells, notes, profile):
    """The Illness rule at a Check-in (docs/planning-rules.md): the week's first training day is
    Endurance or a walk. It changes places with an Endurance day that keeps Quality Sessions
    apart; without one, or when it's a class, it's a walk. Takes what `fit` returned."""
    out, notes = dict(cells), dict(notes)
    # Of an ` or `, only what every choice has is certain.
    first = hard_day_back((d, c["kind"], set.intersection(*map(set, c["options"])), c["addon"])
                          for d, c in out.items() if c)
    if first is None:
        return out, notes
    fixed = (profile.get("availability") or {}).get("fixed") or {}
    long = set(long_days(profile).values())
    why, session = "The first day back after being ill is an easy one.", out[first]

    def apart(day):
        quality = [icu.DAYS.index(day if d == first else d) for d, c in out.items() if c and c["kind"] == "Quality"]
        return session["kind"] != "Quality" or not any(
            abs(a - b) == 1 for a, b in itertools.combinations(quality, 2))
    fixed_class = first in classes(out, profile)
    easy = [d for d, c in out.items() if c and c["kind"] == "Endurance" and apart(d)]
    if easy and not fixed_class:
        day = min(easy, key=lambda d: (d in fixed, d in long, icu.DAYS.index(d)))
        out[first], out[day] = out[day], session
        notes[day] = notes.get(day, []) + [f"Changed places with {first}, because you're just back from being ill."]
        notes[first] = notes.get(first, []) + [why, f"Its {session['kind']} Session is on {day}."]
    else:
        out[first] = dict(kind="Recovery", options=[["walk"]], alt=None, addon=False, place=None)
        notes[first] = notes.get(first, []) + [why, f"Its {session['kind']} Session is dropped: " + (
            "it's always on that day." if fixed_class else "no Endurance day can change places with it.")]
    return out, notes


def replaced_name(cell):
    """What a Session takes the place of, in words."""
    if cell["kind"] == "Recovery":
        return "a Recovery Day."
    return (f"an Endurance {' or '.join(map(activity_name, cell['options']))}"
            + (" and its Add-on." if cell["addon"] else "."))


def target_week(records, today=None):
    """The Monday to plan: the coming one, or today's when it's Monday and the week has no
    Record yet (/checkin, step 1)."""
    today = today or dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    if today == monday and all(r["start"] != monday for r in records):
        return monday
    return monday + dt.timedelta(days=7)


def draft(profile, bank, state, records, level, unavailable=(), start=None, after_illness=False):
    """A Week Plan for solo planning: the profile's Week Template for `level`, fitted around the
    `unavailable` days (["Tue", ...]) and filled by the picking rules (bank/README.md).

    `profile` comes from read_profile or load_profile, `state` from read_state or next_state, and
    `records` are the past weeks, oldest first. `start` is the week's Monday, by default the one
    after the last Record. `after_illness`: last week ended in illness, so the first training day
    is easy. The same inputs give the same week. Returns:
      week, start, level
      days      as icu.parse_week gives them, so the whole-week checks and build_events take them,
                each with `activities` (what the template asks for), `reason`, `alternative` (the
                one push-week offers, or None) and `gap` (what's missing, or None)
      gaps      what the Bank can't cover in the week as a whole
      warnings  icu.week_warnings
      notes     the profile's Notes, to show next to the draft: code can't follow free text"""
    unknown = [d for d in unavailable if d not in icu.DAYS]
    if unknown:
        raise icu.PlanError(f"unknown day {', '.join(map(repr, unknown))} (known: {', '.join(icu.DAYS)})")
    if level not in icu.QUALITY_MAX:
        raise icu.PlanError(f"unknown Level {level!r} (known: {', '.join(icu.QUALITY_MAX)})")
    if start is None:
        start = records[-1]["start"] + dt.timedelta(days=7) if records else target_week(records)
    cells, notes = fit(template_cells(profile, level), set(unavailable), profile)
    if after_illness:
        cells, notes = ease_in(cells, notes, profile)
    week = Week(profile, bank, state, records, level)
    for i, day in enumerate(icu.DAYS):
        cell = cells[day] or dict(kind="Recovery", options=[[REST]], alt=None, addon=False, place=None)
        week.days.append(dict(day=day, date=start + dt.timedelta(days=i), session=cell["kind"],
                              place=cell["place"], workouts=[], addon=[], extend=None, done="",
                              activities=[], alternative=None, gap=None, reason="", why=notes.get(day, []),
                              cell=cell))
    week.fill()
    gaps = week.gaps()
    for d in week.days:
        d["reason"] = " ".join(d.pop("why"))
        del d["cell"]
    return dict(week=icu.week_id(start), start=start, level=level, days=week.days, gaps=gaps,
                warnings=icu.week_warnings(week.days, week.bank, level, profile),
                notes=profile.get("notes", ""))


class Choice(NamedTuple):
    """Something a day could hold instead, for `choices`, which says what `group` and `own` are."""
    label: str
    row: dict
    group: str = None
    own: bool = False


class Week:
    """A week being filled: the picking rules, over the days chosen so far and past Records."""

    def __init__(self, profile, bank, state, records, level, days=()):
        self.profile, self.state, self.records, self.level = profile, state, records, level
        others = {i: dict(w, kind="other") for i, w in icu.other_workouts(profile).items()}
        self.bank = {**bank, **others}
        self.order = {i: n for n, i in enumerate(self.bank)}
        self.places = icu.places(profile)
        self.avoid = icu.avoided(profile, self.bank)
        self.days = list(days)
        self.last_week = {d["day"]: d for d in records[-1]["days"]} if records else {}
        self.used = {}  # when each ID, activity and form of Mobility Session was last planned
        for d in (d for r in records for d in r["days"]):
            for key in icu.row_ids(d) + self.activities(d) + self.mobility_forms_in(d):
                self.used[key] = max(d["date"], self.used.get(key, d["date"]))

    # ── what there is to pick from ──
    def activities(self, d):
        """What a row holds, in the template's words: ["mobility", "strength"], ["rest"]."""
        if not d["workouts"]:
            return d.get("activities") or ([REST] if d["session"] == "Recovery" else [])
        known = [self.bank[i] for i in d["workouts"] if i in self.bank]
        return list(dict.fromkeys(w["id"] if w["sport"] == "other" else w["sport"] for w in known))

    def mobility_forms_in(self, d):
        """The whole mobility Workouts in a row, or COMPOSED when it has only Exercises."""
        mobility = [self.bank[i] for i in d["workouts"] if i in self.bank and self.bank[i]["sport"] == icu.MOBILITY]
        return [w["id"] for w in mobility if not icu.is_exercise(w)] or [COMPOSED] * bool(mobility)

    def equipment(self, place):
        return icu.day_place(dict(day="Week Templates", place=place), self.profile)[1]

    def lacking(self, w, place):
        """What keeps a Workout or Exercise from being planned at `place` this week."""
        out = [t for t in icu.needed_equipment(w) if t not in self.equipment(place)]
        out += [p for p in icu.PACES if icu.placeholder(p) in w["prose"] and not self.profile.get(p)]
        if w.get("levels") and self.level not in w["levels"]:
            out.append(f"a {' or '.join(w['levels'])} week")
        return out

    def usable(self, place, sport, kind):
        """(the Workouts or Exercises that can be planned at `place`, why there are none). Never
        one on the profile's `avoid` list."""
        found = [w for w in self.bank.values() if w["sport"] == sport and w["kind"] == kind]
        what = "Exercise" if kind == "exercise" else "Workout"
        if not found:
            return [], f"the Bank has no {sport} {what}"
        found = [w for w in found if w["id"] not in self.avoid]
        if not found:
            return [], f"every {sport} {what} is on the profile's avoid list"
        fits = [w for w in found if not self.lacking(w, place)]
        needs = dict.fromkeys(t for w in found for t in self.lacking(w, place))
        at = f" at {place}" if place else ""
        return fits, None if fits else f"no {sport} {what} fits{at}: they need {', '.join(needs)}"

    def fillable(self, activity, kind, place):
        if activity == REST or activity in self.bank:
            return True
        form = {"walk": "recovery", "strength": "exercise", icu.MOBILITY: "exercise"}
        return bool(self.usable(place, activity, form.get(activity, "endurance"))[0])

    def least_used(self, workouts):
        """Least planned this week, then least recently used, then Bank order. No
        chance in it, so the same inputs give the same week and a reload shows the same draft."""
        count = Counter(i for d in self.days for i in icu.row_ids(d))
        return sorted(workouts, key=lambda w: (count[w["id"]], self.used.get(w["id"], dt.date.min),
                                               self.order[w["id"]]))

    # ── filling the draft ──
    def fill(self):
        """Fill every day. The order matters: later picks look at earlier ones."""
        days = self.days
        for d in (d for d in days if d["session"] == "Quality"):
            d["activities"] = self.choose_quality(d["cell"]["options"])
        for d in (d for d in days if d["cell"]["kind"] != "Quality"):
            d["activities"] = self.choose(d)
        for d in (d for d in days if d["session"] == "Quality"):
            self.fill_quality(d)
        easy = [d for d in days if d["session"] == "Endurance"]
        long = self.long_days_of(easy)
        for d in sorted(easy, key=lambda d: (d["day"] not in long.values(), not d["cell"]["alt"])):
            self.fill_endurance(d, long.get(d["activities"][0]) == d["day"])
        for d in sorted(days, key=lambda d: "strength" not in d["activities"]):
            self.fill_rest(d)
        for d in (d for d in days if "strength" in d["activities"]):
            self.fill_strength(d)
        for d in (d for d in days if d["cell"]["addon"]):
            self.fill_addon(d)
        for d in (d for d in days if d["gap"] and not d["why"]):
            d["why"].append("The Bank can't fill this Session.")

    def choose_quality(self, options):
        """Generation rule 2: a slot two sports share alternates between them, from one week
        at this Level to the next (Light week to Light week)."""
        for r in reversed(self.records):
            had = [a for d in r["days"] if d["session"] == "Quality" for a in self.activities(d)]
            if r["level"] == self.level and had:
                return next((o for o in options if o[0] not in had), options[0])
        return options[0]

    def choose(self, d):
        """One option of an ` or `: one the Bank can fill, one that brings a Primary sport to its
        2 days a week, one that keeps an Occasional activity to 1 (generation rule 3), then one
        last week didn't have."""
        options, place = d["cell"]["options"], d["place"]
        tiers = self.profile.get("tiers") or {}
        planned = Counter(a for o in self.days if o is not d
                          for a in (o["activities"] or (o["cell"]["options"][0] if len(o["cell"]["options"]) == 1
                                                        else [])))
        last_week = {a for o in self.last_week.values() for a in self.activities(o)}

        def key(option):
            short = d["session"] == "Endurance" and tiers.get(option[0]) == "primary" and planned[option[0]] < 2
            over = any(tiers.get(a) == "occasional" and planned[a] for a in option)
            return (not all(self.fillable(a, d["session"], place) for a in option), not short, over,
                    any(a in last_week for a in option),
                    max(self.used.get(a, dt.date.min) for a in option), options.index(option))
        chosen = min(options, key=key)
        if len(options) > 1:
            others = " or ".join(activity_name(o) for o in options if o != chosen)
            d["why"].append(f"{activity_name(chosen).capitalize()} this time, rather than {others}.")
        return chosen

    def fill_quality(self, d):
        sport = d["activities"][0]
        if sport == "run" and not self.profile.get("threshold_run_pace"):
            d["session"] = "Endurance"  # docs/athlete-profile.md, `threshold_run_pace`
            d["why"].append("Easy instead of a Quality run, because the profile has no threshold run pace.")
            return
        nth = [q["day"] for q in self.days if q["session"] == "Quality" and q["activities"] == [sport]].index(d["day"])
        w, why = self.quality_pick(sport, nth)
        if w is None and self.level == "light" and sport in self.state:
            d["session"] = "Endurance"
        elif w is None:
            d["gap"] = why
        elif self.lacking(w, d["place"]):
            d["gap"] = f"{w['id']} needs {', '.join(self.lacking(w, d['place']))}"
        else:
            d["workouts"] = [w["id"]]
        d["why"].append(why if d["gap"] is None else "The Bank can't fill this Quality Session.")

    def quality_pick(self, sport, nth):
        """Picking rule 1: the Ladder and step for the sport's nth Quality Session this week.
        Returns (Workout or None, why)."""
        here = self.state.get(sport)
        if not here:
            return None, f"{sport} isn't a Primary sport with Ladders"
        easy = LADDERS[sport][0]
        if self.level == "light":
            name = LADDER_NAMES[easy]
            w = self.step_below(easy, here)
            return w, (f"A Light week's Quality is {name}, a step below your current one." if w else
                       f"Easy instead of Quality: a Light week takes {name} a step below yours, "
                       "and you're on the bottom step.")
        ladder = here["rotating"] if nth == 0 else easy
        steps, step, name = ladder_steps(self.bank, ladder), here["steps"][ladder], LADDER_NAMES[ladder]
        if step not in steps:
            return None, f"the Bank has no step {step} on the {sport} {name} Ladder"
        turn = (f"It's {name}'s turn in the rotation" if nth == 0
                else f"The second Quality {sport} of the week is always {name}")
        again = ", again after a hard attempt" if here["failed"].get(ladder) else ""
        return self.bank[steps[step]], f"{turn}. You're on step {step} of {max(steps)}{again}."

    def step_below(self, ladder, here):
        steps, step = ladder_steps(self.bank, ladder), here["steps"][ladder]
        below = moved(self.bank, ladder, step, -1)
        return self.bank[steps[below]] if below != step else None

    def long_days_of(self, easy):
        """{sport: this week's long day}: the template's, or in a Push week without it (it's
        unavailable, say) another one, because Push has one (picking rule 4)."""
        on, usual, out = {}, long_days(self.profile), {}
        for d in easy:
            on.setdefault(d["activities"][0], []).append(d["day"])
        for sport, days in on.items():
            if usual.get(sport) in days:
                out[sport] = usual[sport]
            elif self.level == "push":
                out[sport] = longest_of(days)
        return out

    def endurance_ranked(self, day, sport, place, alt=None, long=False, workouts=None):
        """Picking rules 4 and 5: (the sport's Workouts that keep them, best first; the ones that
        don't), of those usable at `place`, or of `workouts`."""
        planned = {i for d in self.days for i in d["workouts"]}
        last = self.last_week.get(day, {}).get("workouts", [])
        lo, hi = icu.LENGTHS[sport][self.level]
        limit = {"ride": icu.LONG_RIDE, "run": icu.LONG_RUN + 1}.get(sport)

        def is_long(w):
            return limit is not None and (icu.workout_length(w) or 0) >= limit

        def keeps(w):
            n = icu.workout_length(w)
            if w["id"] in planned or (n is not None and not lo <= n <= hi) or self.level not in (w.get("levels") or [self.level]):
                return False
            if self.level == "push" and long and limit:
                return is_long(w)
            # Only the long day has the long one, except that a Push week may have both 75′ rides.
            return long or not is_long(w) or (sport == "ride" and self.level == "push")

        def other_sport(w):
            return alt is not None and (self.alternative(w) or {}).get("sport") != alt
        found = self.usable(place, sport, "endurance")[0] if workouts is None else workouts
        ranked = sorted(self.least_used(found),
                        key=lambda w: (other_sport(w), w["id"] in last, not (long and is_long(w))))
        return [w for w in ranked if keeps(w)], [w for w in ranked if not keeps(w)]

    def alternative(self, w):
        """The Alternative push-week offers for an Endurance Workout (picking rule 4)."""
        return icu.first_alternative(w, self.bank, self.profile) if w["kind"] == "endurance" else None

    def fill_endurance(self, d, long):
        sport, alt = d["activities"][0], d["cell"]["alt"]
        fits, _ = self.endurance_ranked(d["day"], sport, d["place"], alt, long)
        lo, hi = icu.LENGTHS[sport][self.level]
        span = f"{lo}–{hi}{' m' if sport == 'swim' else '′'}"
        if not fits:
            why = self.usable(d["place"], sport, "endurance")[1]
            d["gap"] = why or f"every {sport} the Bank has for {span} is already in the week"
            d["why"].append(f"The Bank can't fill this easy {sport}.")
            return
        w = fits[0]
        d["workouts"] = [w["id"]]
        self.explain_endurance(d, w, span, long)
        offered = self.bank.get(d["alternative"])
        if alt and offered and offered["sport"] != alt:
            d["why"].append(f"The template asks for a {alt}, but no {sport} that fits offers one first.")

    def explain_endurance(self, d, w, span, long=False):
        sport = w["sport"]
        limit = {"ride": icu.LONG_RIDE, "run": icu.LONG_RUN + 1}.get(sport)
        d["why"].append(f"The week's long {sport}." if long and limit and (icu.workout_length(w) or 0) >= limit
                        else f"An easy {sport} in the {self.level.capitalize()} range, {span}.")
        offered = self.alternative(w)
        d["alternative"] = offered["id"] if offered else None
        if offered:
            d["why"].append(f"You can swap it on the day for: {offered['name']}.")

    def round_robin(self, exercises, groups, field, size):
        """`size` of the ranked `exercises`, one from each group in turn, the first in each."""
        left, out = list(exercises), []
        while len(out) < size and any(w.get(field) in groups for w in left):
            for g in groups:
                w = next((w for w in left if w.get(field) == g), None)
                if w and len(out) < size:
                    out.append(w)
                    left.remove(w)
        return out

    def compose_strength(self, place, size, groups=icu.STRENGTH_PATTERNS, skip=(), session=True):
        """Picking rule 6: one Exercise per pattern in turn, least used first. In a Session (not an
        Add-on) those that use weights come before any that don't, even ones used last week, and
        core stands in for carry when the athlete avoids every carry."""
        exercises = self.least_used(w for w in self.usable(place, "strength", "exercise")[0] if w["id"] not in skip)
        if session:
            exercises.sort(key=unloaded)
            if "carry" in icu.accepted_gaps(self.bank, self.profile):
                groups = ["core" if g == "carry" else g for g in groups]
        return self.round_robin(exercises, groups, "pattern", size)

    def compose_mobility(self, place, size=MOBILITY_SIZE, skip=(), areas=(*icu.AREAS, None)):
        """Picking rule 9: one Exercise per area in turn, then those without an area."""
        exercises = self.least_used(w for w in self.usable(place, icu.MOBILITY, "exercise")[0] if w["id"] not in skip)
        return self.round_robin(exercises, areas, "area", size)

    def put(self, d, activity, ids):
        """Set what one activity of a row holds, keeping the row's order."""
        parts = d.setdefault("parts", {})
        parts[activity] = ids
        d["workouts"] = [i for a in d["activities"] for i in parts.get(a, [])]

    def explain_exercises(self, what, exercises, groups):
        """The composed exercises in words: what they cover, and any last week had too."""
        last = {i for d in self.last_week.values() for i in icu.row_ids(d)}
        again = [w["name"] for w in exercises if w["id"] in last]
        out = f"{what} for {', '.join(dict.fromkeys(g for g in groups if g))}."
        return out + (f" In last week's plan too, because nothing fresher fits as well: {', '.join(again)}." if again else "")

    def fill_strength(self, d):
        exercises = self.compose_strength(d["place"], STRENGTH_SIZE)
        if len(exercises) < icu.STRENGTH_BLOCK[0]:
            d["gap"] = self.short_of(exercises, "strength", d["place"], icu.STRENGTH_BLOCK[0])
            return
        self.put(d, "strength", [w["id"] for w in exercises])
        d["why"].append(self.explain_exercises("Strength", exercises, [w["pattern"] for w in exercises]))

    def short_of(self, exercises, sport, place, least):
        return (self.usable(place, sport, "exercise")[1]
                or f"only {len(exercises)} {sport} Exercises fit, and it needs {least}")

    def covered(self, field):
        """How many of the week's Exercises have each `field`: "pattern", or "area" for mobility."""
        planned = [self.bank[i] for d in self.days for i in icu.row_ids(d) if i in self.bank]
        return Counter(w[field] for w in planned if w.get(field))

    def patterns_first(self):
        """Picking rule 6, Balance: the patterns the week lacks come first, then those last week's
        Add-ons missed."""
        def patterns(ids):
            return [self.bank[i]["pattern"] for i in ids if i in self.bank and "pattern" in self.bank[i]]
        covered = self.covered("pattern")
        last = {p for o in self.last_week.values() for p in patterns(o["addon"])}
        used = {}
        for i, date in self.used.items():
            for p in patterns([i]):
                used[p] = max(date, used.get(p, date))
        return sorted(icu.STRENGTH_PATTERNS, key=lambda p: (covered[p], p in last, used.get(p, dt.date.min)))

    def areas_first(self):
        """Picking rule 9: the areas the week lacks come first, and Exercises without one last."""
        covered = self.covered("area")
        return (*sorted(icu.AREAS, key=lambda a: covered[a]), None)

    def groups_first(self, kind):
        """The patterns or areas of a `kind` of Exercise, those the week needs most first."""
        return self.areas_first() if kind == icu.MOBILITY else self.patterns_first()

    def fill_addon(self, d):
        """The template's strength Add-on (picking rule 6)."""
        exercises = self.compose_strength(d["place"], ADD_ON_SIZE, self.patterns_first(), session=False)
        if len(exercises) < icu.ADD_ON_BLOCK[0]:
            d["gap"] = " ".join(filter(None, [d["gap"], "Add-on: " + self.short_of(
                exercises, "strength", d["place"], icu.ADD_ON_BLOCK[0])]))
            return
        d["addon"] = [w["id"] for w in exercises]
        d["why"].append(self.explain_exercises("Add-on", exercises, [w["pattern"] for w in exercises]))

    def fill_rest(self, d):
        """Mobility, walks, `other` activities and rest."""
        for a in d["activities"]:
            if a == icu.MOBILITY:
                self.fill_mobility(d)
            elif a == "walk":
                walks, why = self.usable(d["place"], "walk", "recovery")
                if walks:
                    self.put(d, a, [self.least_used(walks)[0]["id"]])
                    d["why"].append("A walk, never a recovery ride.")
                else:
                    d["gap"] = why
            elif a.startswith(icu.OTHER):
                if a in self.bank:
                    self.put(d, a, [a])
                    d["why"].append(f"{self.bank[a]['name']}, from your template.")
                else:
                    d["gap"] = f"{a} is not in the profile's other activities"
            elif a == REST and not d["why"]:
                d["why"].append("A rest day in your template.")

    def fill_mobility(self, d):
        """Picking rule 9: a whole mobility Workout before strength if there is one. Otherwise that
        or a composed Session, taking turns."""
        exercises = self.compose_mobility(d["place"])
        whole = {w["id"]: w for w in self.usable(d["place"], icu.MOBILITY, "mobility")[0]}
        forms = list(whole) + [COMPOSED] * (len(exercises) >= icu.MOBILITY_BLOCK[0])
        if not forms:
            d["gap"] = self.short_of(exercises, icu.MOBILITY, d["place"], icu.MOBILITY_BLOCK[0])
            return
        before_strength = "strength" in d["activities"] and bool(whole)
        if before_strength:
            forms = list(whole)
        week = Counter(f for o in self.days for f in self.mobility_forms_in(o))
        form = min(forms, key=lambda f: (week[f], self.used.get(f, dt.date.min), forms.index(f)))
        if form == COMPOSED:
            self.put(d, icu.MOBILITY, [w["id"] for w in exercises])
            d["why"].append(self.explain_exercises("Mobility", exercises, [w.get("area") for w in exercises]))
        else:
            self.put(d, icu.MOBILITY, [form])
            d["why"].append(f"{whole[form]['name']}, "
                            + ("before the strength." if before_strength else
                               "taking turns with the week's other mobility."))

    def gaps(self):
        """What the week as a whole can't cover: patterns (picking rule 6) and areas (rule 9),
        except those the profile's `avoid` leaves empty."""
        for d in self.days:
            d.pop("parts", None)
        exercises = [self.bank[i] for d in self.days for i in icu.row_ids(d) if icu.is_exercise(self.bank[i])]
        out = []
        if icu.strength_warnings(self.days, self.bank, self.profile):
            have = {w["pattern"] for w in exercises} | icu.accepted_gaps(self.bank, self.profile)
            out += [f"{p}: no {p} Exercise fits the Equipment on this week's strength days"
                    for p in icu.STRENGTH_PATTERNS if p not in have]
        areas = {w.get("area") for w in exercises if icu.is_mobility(w)}
        if areas:
            areas |= icu.accepted_gaps(self.bank, self.profile, "area")
            out += [f"{a}: no {a} mobility Exercise fits the Equipment on this week's mobility days"
                    for a in icu.AREAS if a not in areas]
        return out

    # ── swaps ──
    def vacate(self, day, addon=()):
        """Take a day's Session out of the week, so it doesn't count as planned. `addon` stays."""
        at = icu.DAYS.index(day)
        self.days[at] = dict(self.days[at], workouts=[], addon=list(addon), extend=None, session="", activities=[])

    def replaced(self, d, session, workouts, activities, place=None, addon=False, extend=None):
        """Row `d` with something else in it. Only a new Endurance Session keeps the Add-on
        (picking rule 10, for swaps)."""
        return dict(d, session=session, place=place, workouts=[w["id"] for w in workouts],
                    addon=list(d["addon"]) if addon else [], extend=extend, done="",
                    activities=list(activities), alternative=None, gap=None, why=[])

    def places_first(self, place):
        return places_first(place, self.profile)

    def quality_options(self, d):
        """Another Ladder at its current step, or an easier step: never one the climb hasn't
        reached (picking rule 2). In a Light week only picking rule 1's step below."""
        sport = d["activities"][0]
        current = next((self.bank[i] for i in d["workouts"] if self.bank[i]["kind"] == "quality"), None)
        nth = sum(o["session"] == "Quality" and sport in self.activities(o)
                  for o in self.days[:icu.DAYS.index(d["day"])])
        found = [self.quality_pick(sport, nth)[0]]
        if self.level == "light":
            found += [self.quality_pick(s, 0)[0] for s in self.state]
        elif sport in self.state:
            here = self.state[sport]
            if current and current["ladder"] in here["steps"]:
                ladder, step = current["ladder"], int(current["step"])
                below = moved(self.bank, ladder, step, -1)
                found += [self.bank[ladder_steps(self.bank, ladder)[below]]]
            found += [self.bank.get(ladder_steps(self.bank, l).get(step)) for l, step in here["steps"].items()]
        for w in found:
            if w and not self.lacking(w, d["place"]):
                yield w["name"], self.quality_row(d, w, d["place"])
        if self.level == "push" and current and current["delivery"] == "workout" \
                and not any(o["extend"] for o in self.days):  # picking rule 4, Extension
            for minutes in icu.EXTENSION_MIN:
                row = self.replaced(d, "Quality", [current], [sport], d["place"], extend=(current["id"], minutes))
                row["why"].append(f"{minutes} extra easy minutes before the cooldown, for when you're fresh.")
                yield f"{current['name']} +{minutes}′", row

    def quality_row(self, d, w, place):
        row = self.replaced(d, "Quality", [w], [w["sport"]], place)
        row["why"].append(f"{LADDER_NAMES.get(w['ladder'], w['ladder'])}, step {w['step']}.")
        return row

    def test_options(self, d):
        """Picking rule 7: a test takes the place of a Primary sport's first Quality Session,
        never in the same week as the other sport's. It's only ever an option here."""
        sport = d["activities"][0]
        before = self.days[:icu.DAYS.index(d["day"])]
        if (self.profile.get("tiers") or {}).get(sport) != "primary" or any(
                o["session"] == "Test" for o in self.days) or any(
                o["session"] == "Quality" and sport in self.activities(o) for o in before):
            return
        spin = self.bank.get(TEST_SPIN)
        for w in self.usable(d["place"], sport, "test")[0]:
            if w["id"] != TEST_SPIN:
                follow = [spin] if sport == "ride" and spin and not self.lacking(spin, d["place"]) else []
                row = self.replaced(d, "Test", [w, *follow], [sport], d["place"])
                row["why"].append("A fitness test, because you chose one.")
                yield w["name"], row

    def endurance_options(self, d, sports):
        """Each sport's Endurance Workouts, those that keep the rules first (rules 4 and 5)."""
        keep, out = [], []
        long = self.long_days_of([o for o in self.days if o["session"] == "Endurance" and o["activities"]]
                                 + [dict(d, activities=[s]) for s in sports])
        for sport in sports:
            for place in self.places_first(d["place"]):
                fits, rest = self.endurance_ranked(d["day"], sport, place, None, long.get(sport) == d["day"])
                keep += [(w, place) for w in fits]
                out += [(w, place) for w in rest]
                if fits or rest:
                    break
        for w, place in keep + out:
            yield w["name"], self.endurance_row(d, w, place)

    def endurance_row(self, d, w, place):
        row = self.replaced(d, "Endurance", [w], [w["sport"]], place, addon=True)
        lo, hi = icu.LENGTHS[w["sport"]][self.level]
        offered = self.alternative(w)
        row["alternative"] = offered["id"] if offered else None
        n = icu.workout_length(w)
        row["why"].append(f"An easy {w['sport']}" + (f" in the {self.level.capitalize()} range."
                                                     if n is None or lo <= n <= hi else "."))
        return row

    def mobility_options(self, d):
        """Picking rule 9's three forms: whole Workouts, a composed Session, and both together."""
        if icu.MOBILITY not in (self.profile.get("tiers") or {}):
            return
        for place in self.places_first(d["place"]):
            whole = self.least_used(self.usable(place, icu.MOBILITY, "mobility")[0])
            fresh = self.compose_mobility(place, skip=d["workouts"])
            if len(fresh) < icu.MOBILITY_BLOCK[0]:
                fresh = self.compose_mobility(place)
            for w in whole:
                yield w["name"], [w], place
            if len(fresh) >= icu.MOBILITY_BLOCK[0]:
                yield self.listed("Mobility", fresh), fresh, place
            for w in whole:
                few = self.compose_mobility(place, icu.MOBILITY_TOP_UP[1])
                if len(few) >= icu.MOBILITY_TOP_UP[0]:
                    yield self.listed(w["name"], few), [w, *few], place
            if whole or len(fresh) >= icu.MOBILITY_BLOCK[0]:
                return

    @staticmethod
    def listed(title, exercises):
        return f"{title}: {', '.join(w['name'] for w in exercises)}"

    def strength_options(self, d):
        """Fresh Exercises for a Strength Session, and its mobility part changed or left out."""
        now = [self.bank[i] for i in d["workouts"] if i in self.bank]
        strength = [w for w in now if w["sport"] == "strength"]
        others = [w for w in now if w["sport"] != "strength"]
        fresh = self.compose_strength(d["place"], STRENGTH_SIZE, skip=d["workouts"])
        if len(fresh) >= icu.STRENGTH_BLOCK[0]:
            row = self.replaced(d, "Strength", others + fresh, d["activities"], d["place"])
            row["why"].append("Other strength Exercises.")
            yield self.listed("Strength", fresh), row
        if strength and icu.MOBILITY in d["activities"]:
            for label, workouts, place in self.mobility_options(d):
                if place == d["place"]:
                    row = self.replaced(d, "Strength", workouts + strength, d["activities"], place)
                    row["why"].append("Other mobility before the same strength.")
                    yield f"{label}, then the same strength", row
        if strength and others:
            row = self.replaced(d, "Strength", strength, ["strength"], d["place"])
            row["why"].append("Strength on its own.")
            yield "The same strength on its own", row

    def recovery_options(self, d):
        """What can fill a Recovery Day. A walk can stand in for any Session (picking rule 8)."""
        for label, workouts, place in self.mobility_options(d):
            row = self.replaced(d, "Recovery", workouts, [icu.MOBILITY], place)
            row["why"].append("A Mobility Session.")
            yield label, row
        for place in self.places_first(None):
            walks = self.least_used(self.usable(place, "walk", "recovery")[0])
            for w in walks:
                row = self.replaced(d, "Recovery", [w], ["walk"], place)
                row["why"].append("A walk instead.")
                yield w["name"], row
            if walks:
                break
        yield from self.other_options(d, "Recovery", "recovery")
        row = self.replaced(d, "Recovery", [], [REST])
        row["why"].append("A rest day.")
        yield "Rest", row

    def other_options(self, d, session, counts_as):
        for o in self.profile.get("other") or []:
            if o["counts_as"] == counts_as:
                w = self.bank[icu.OTHER + o["id"]]
                row = self.replaced(d, session, [w], [w["id"]])
                row["why"].append(f"{w['name']}.")
                yield w["name"], row

    def session_options(self, d):
        """(label, row) for everything that could take the Session's place, best fit first, and
        the tests on their own."""
        session = d["session"]
        sport = next((a for a in d["activities"] if a in icu.LENGTHS), None)
        out, tests = [], []
        if session in ("Quality", "Test") and sport in LADDERS:
            out += self.quality_options(d)
            tests += self.test_options(d) if session == "Quality" else []
        if session in ("Quality", "Test", "Endurance"):
            sports = [sport] if sport else []
            if self.profile.get("alternatives") == "on":
                current = next((self.bank[i] for i in d["workouts"] if i in self.bank), None)
                offered = self.alternative(current) if current else None
                tiered = [s for s in icu.LENGTHS if s in (self.profile.get("tiers") or {})]
                sports = list(dict.fromkeys(sports + ([offered["sport"]] if offered else []) + tiered))
            out += self.endurance_options(d, sports)
        if session == "Strength":
            out += self.strength_options(d)
        if session == "Other":
            out += self.other_options(d, "Other", "training")
        return out + list(self.recovery_options(d)), tests

    # ── free choices (picking rule 10) ──
    def tiered(self):
        """The activities with a Tier, the Primary ones first."""
        tiers = self.profile.get("tiers") or {}
        return sorted(tiers, key=lambda a: TIERS.index(tiers[a]) if tiers[a] in TIERS else len(TIERS))

    def has_equipment(self, w, place):
        return set(icu.needed_equipment(w)) <= self.equipment(place)

    def placed(self, d, workouts):
        """(Workout, Place) for each that a Place has the Equipment for, the day's own first. A
        missing pace or another Level's Workout is only a warning, so those stay in."""
        for w in workouts:
            place = next(((p,) for p in self.places_first(d["place"]) if self.has_equipment(w, p)), None)
            if place:
                yield w, place[0]

    def any_quality(self, d):
        """A Choice for every step of every Ladder, then the tests. The Ladder that
        suits the week best comes first in its sport: one it doesn't have yet, whose turn it is."""
        sports = self.tiered()
        planned = Counter(self.bank[i]["ladder"] for o in self.days for i in o["workouts"]
                          if self.bank.get(i, {}).get("kind") == "quality")
        for sport in sports:
            here = self.state.get(sport) or dict(steps={}, rotating=None)
            workouts = [w for w in self.bank.values() if w["kind"] == "quality" and w["sport"] == sport]
            names = [*LADDERS.get(sport, ()), *(w["ladder"] for w in workouts)]
            workouts.sort(key=lambda w: (planned[w["ladder"]], w["ladder"] != here["rotating"],
                                         names.index(w["ladder"]), int(w["step"])))
            for w, place in self.placed(d, workouts):
                row = self.quality_row(d, w, place)
                if d["extend"] and d["extend"][0] == w["id"]:  # what the day has now
                    row["extend"] = d["extend"]
                yield Choice(w["name"], row, w["ladder"],
                             here["steps"].get(w["ladder"]) == int(w["step"]))
        for sport in sports:
            for place in self.places_first(d["place"]):
                tests = list(self.test_options(dict(d, activities=[sport], place=place)))
                yield from (Choice(label, row, "test") for label, row in tests)
                if tests:
                    break

    def any_endurance(self, d):
        """A Choice for every Endurance Workout, those that keep picking rules 4 and 5 first."""
        sports = [s for s in self.tiered() if s in icu.LENGTHS]
        long = self.long_days_of([o for o in self.days if o["session"] == "Endurance" and o["activities"]]
                                 + [dict(d, activities=[s]) for s in sports])
        keep, rest = [], []
        for sport in sports:
            at = {w["id"]: p for w, p in self.placed(d, [
                w for w in self.bank.values() if w["kind"] == "endurance" and w["sport"] == sport])}
            ranked = self.endurance_ranked(d["day"], sport, None, None, long.get(sport) == d["day"],
                                           [self.bank[i] for i in at])
            for out, workouts in zip((keep, rest), ranked):
                out += [(w, at[w["id"]]) for w in workouts]
        for w, place in keep + rest:
            yield Choice(w["name"], self.endurance_row(d, w, place), w["sport"])

    def any_strength(self, d):
        """A Choice for a freshly composed Strength Session, then one after mobility if that's a
        Pairing: a whole mobility Workout if there is one (picking rule 9)."""
        if "strength" not in self.tiered():
            return
        paired = any(set(p.split("+")) == {icu.MOBILITY, "strength"} for p in self.profile.get("pairings") or [])
        for place in self.places_first(d["place"]):
            fresh = next((e for e in (self.compose_strength(place, STRENGTH_SIZE, skip=skip)
                                      for skip in (icu.row_ids(d), d["addon"], ()))
                          if len(e) >= icu.STRENGTH_BLOCK[0]), None)
            if not fresh:
                continue
            row = self.replaced(d, "Strength", fresh, ["strength"], place)
            row["why"].append("Freshly chosen strength Exercises.")
            yield Choice(self.listed("Strength", fresh), row)
            first = next(((label, w) for label, w, at in self.mobility_options(dict(d, place=place)) if at == place),
                         None) if paired else None
            if first:
                row = self.replaced(d, "Strength", first[1] + fresh, [icu.MOBILITY, "strength"], place)
                row["why"].append("Mobility, then freshly chosen strength Exercises.")
                yield Choice(f"{first[0]}, then {self.listed('strength', fresh)}", row)
            return

    def any_kind(self, d):
        """{kind: [Choice]} for everything the day could hold, kinds in CHOICES order."""
        out = {kind: [] for kind in CHOICES}
        out["hard"] += self.any_quality(d)
        out["easy"] += self.any_endurance(d)
        out["strength"] += self.any_strength(d)
        # Nothing composed should repeat what the day already has, its Add-on included.
        for label, row in self.recovery_options(dict(d, workouts=icu.row_ids(d))):
            what = row["activities"][0]
            out[what if what in CHOICES else "other"].append(Choice(label, row))
        out["other"] += (Choice(*o) for o in self.other_options(d, "Other", "training"))
        return out

    @staticmethod
    def lost_extension(d, row):
        """What to say when another hard Session doesn't take over the day's Extension, or None."""
        if d["extend"] and not row["extend"] and row["session"] == "Quality":
            return f"Leaves out the {d['extend'][1]} extra easy minutes before the cooldown."
        return None

    def keep_addon(self, row, addon):
        """Give a new row the day's Add-on, if it can have it. Returns why it can't, or None."""
        row["addon"] = []
        if not addon:
            return None
        if not row["workouts"]:
            return "Leaves out the Add-on: a rest day has none."
        if set(addon) & set(row["workouts"]):
            return "Leaves out the Add-on: this Session has some of the same Exercises."
        if not all(self.has_equipment(self.bank[i], row["place"]) for i in addon if i in self.bank):
            return "Leaves out the Add-on: this Session's Place doesn't have the Equipment for it."
        row["addon"] = list(addon)
        return None

    def exercise_options(self, d, exercise):
        """(label, row) for each Exercise that could take `exercise`'s place: its pattern first
        (its area for mobility), then weights before none in a Strength Session, then the least used."""
        old = self.bank.get(exercise)
        if exercise not in icu.row_ids(d) or not old or not icu.is_exercise(old):
            raise icu.PlanError(f"{d['day']}: {exercise} isn't an Exercise in this row")
        exercises = [w for w in self.usable(d["place"], old["sport"], "exercise")[0] if w["id"] not in icu.row_ids(d)]
        session = exercise in d["workouts"]
        for w in sorted(self.least_used(exercises), key=lambda w: (
                w["pattern"] != old["pattern"], w.get("area") != old.get("area"), session and unloaded(w))):
            def swapped(ids):
                return [w["id"] if i == exercise else i for i in ids]
            yield w["name"], dict(d, workouts=swapped(d["workouts"]), addon=swapped(d["addon"]),
                                  why=[d.get("reason", ""), f"You swapped {old['name']} for {w['name']}."])

    # ── Add-ons and Exercises, one at a time ──
    def addon_options(self, d):
        """(kind, row) for the day with each kind of Add-on it can have, with nothing its Session
        has already."""
        for kind in addon_kinds(d, self.profile):
            field, order, skip = GROUPED_BY[kind], self.groups_first(kind), icu.row_ids(d)
            if kind == "strength":
                what = "You added an Add-on"
                exercises = self.compose_strength(d["place"], ADD_ON_SIZE, order, skip, session=False)
            else:
                what = "You added a mobility Add-on"
                exercises = self.compose_mobility(d["place"], ADD_ON_SIZE, skip, order)
            if len(exercises) >= icu.ADD_ON_BLOCK[0]:
                gap = (d.get("gap") or "").partition("Add-on: ")[0].strip() or None  # the draft had none for it
                said = self.explain_exercises(what, exercises, [w.get(field) or "more" for w in exercises])
                yield kind, dict(d, addon=[w["id"] for w in exercises], gap=gap, reason=told(d, said, "You removed the Add-on."))

    def additions(self, d, field, kind):
        """(Exercise, its pattern or area, row) for each `kind` of Exercise that could join those in
        the day's `field`: a pattern or area the week lacks first, then as `exercise_options`."""
        ids = d[field] if field in ("workouts", "addon") else []
        block = [n for n, i in enumerate(ids) if i in self.bank and icu.is_exercise(self.bank[i]) and self.bank[i]["sport"] == kind]
        if not block or not takes_exercises(d):
            raise icu.PlanError(f"{d['day']} has no {kind} Exercises there to add to")
        group, order = GROUPED_BY[kind], self.groups_first(kind)
        exercises = [w for w in self.usable(d["place"], kind, "exercise")[0] if w["id"] not in icu.row_ids(d)]
        for w in sorted(self.least_used(exercises), key=lambda w: (
                order.index(w.get(group)), field == "workouts" and unloaded(w))):
            new = [*ids[:block[-1] + 1], w["id"], *ids[block[-1] + 1:]]
            yield w, w.get(group), dict(d, **{field: new}, reason=told(d, *exercise_words(w["name"], field)))


def addon_kinds(d, profile):
    """The kinds of Add-on a day can be given (picking rule 10): none on a full rest day or an empty
    one, or when it has one already."""
    return [kind for kind in ADD_ONS if kind in (profile.get("tiers") or {})] if d["workouts"] and not d["addon"] else []


def takes_exercises(d):
    """Whether the Exercises of a day can be joined by another (picking rule 10). An Add-on without a
    Session before it shouldn't be there, so it can only lose some."""
    return bool(d["workouts"])


def exercise_words(name, field):
    """What a row's reason says when an Exercise joins its `field`, and when it leaves."""
    to, out = (" to the Add-on", " from the Add-on") if field == "addon" else ("", "")
    return f"You added {name}{to}.", f"You removed {name}{out}."


def told(d, say, undo):
    """A row's reason with the sentence `say` added. If it has the sentence `undo`, which `say`
    takes back, that goes instead."""
    reason = d.get("reason") or ""
    if undo in reason:
        return " ".join(reason.replace(undo, "").split())
    return f"{reason} {say}".strip()


def places_first(place, profile):
    """The Places to try for a row, its own `place` first. None is the default Place."""
    return [place] + [p for p in (None, *list(icu.places(profile))[1:]) if p != place]


def row_warnings(d, bank, level, profile):
    """What push-week finds wrong with one row. Solo only warns about it."""
    try:
        place = icu.day_place(d, profile)
    except icu.PlanError as e:  # the profile has lost the row's Place
        return [str(e).removeprefix(f"{d['day']}: ")]
    return icu.plan_problems(d, bank, level, profile, place)


def open_day(plan, day, profile, bank, state, records):
    """What the options for a day start from: (the Week with the day in it, the day, added(row)),
    where `added` gives the warnings that `row` in the day's place would add to the plan. When the
    Session is to be replaced, Week.vacate takes it out first."""
    week = Week(profile, bank, state, [r for r in records if r["start"] < plan["start"]], plan["level"])
    at = icu.DAYS.index(day)
    old = plan["days"][at]
    week.days = [dict(o, activities=week.activities(o)) for o in plan["days"]]

    def warnings(row):
        days = plan["days"][:at] + [row] + plan["days"][at + 1:]
        return row_warnings(row, week.bank, week.level, profile) + icu.week_warnings(days, bank, week.level, profile)
    now = warnings(old)
    return week, week.days[at], lambda row: [w for w in warnings(row) if w not in now]


def swaps(plan, day, profile, bank, state, records, exercise=None):
    """What could replace a day's Session, or one Exercise in it (its ID as `exercise`), best fit
    first, each as {label, row, warnings}. `row` is the whole new day, to put in plan["days"].
    `warnings` are the ones it would add to the plan. A test comes last, and only here and in
    `choices`.

    `plan` is a draft, edited or not, or a Record from read_record. `state` is the one the week
    was planned from. Of `records`, only the weeks before the plan's count."""
    week, d, added = open_day(plan, day, profile, bank, state, records)
    week.vacate(day)
    seen = [(d["session"], icu.row_ids(d), d["extend"])]

    def offer(options):
        for label, row in options:
            what = (row["session"], icu.row_ids(row), row["extend"])
            if what in seen:
                continue
            seen.append(what)
            row["reason"] = " ".join(filter(None, row.pop("why")))
            yield dict(label=label, row=row, warnings=added(row))
    if exercise is not None:
        return list(offer(week.exercise_options(d, exercise)))
    options, tests = week.session_options(d)
    return sorted(offer(options), key=lambda o: bool(o["warnings"])) + list(offer(tests))


def choices(plan, day, profile, bank, state, records):
    """Anything a day could hold, for a free choice (picking rule 10): {kind: options}, in the
    order of CHOICES, without the kinds that have none. The arguments are those of `swaps`, and
    so are each option's label, row and warnings, with a warning for a step above the athlete's.
    What the day holds now is among them. An option also has:
      group  its Ladder ("vo2max"), "test", or an Endurance Workout's sport; None for the rest
      own    whether it's the athlete's own step on its Ladder. The first one is the one to preselect
      note   what it leaves out of the day and why: its Add-on, which the row otherwise keeps, or
             the Extension, when it's another hard Session. None when there's nothing to say"""
    week, d, added = open_day(plan, day, profile, bank, state, records)
    week.vacate(day, addon=d["addon"])  # it stays
    steps_now = step_warnings([d], state, bank)

    def option(choice):
        row = choice.row
        note = " ".join(filter(None, [week.lost_extension(d, row), week.keep_addon(row, d["addon"])])) or None
        row["reason"] = " ".join(filter(None, row.pop("why")))
        steps = [w for w in step_warnings([row], state, bank) if w not in steps_now]
        return dict(choice._asdict(), warnings=steps + added(row), note=note)
    return {kind: [option(o) for o in options] for kind, options in week.any_kind(d).items() if options}


def addons(plan, day, profile, bank, state, records):
    """The Add-ons a day without one could have, each composed, as {kind, label, row, warnings}:
    strength, then mobility. The arguments are those of `swaps`. Empty for a full rest day."""
    week, d, added = open_day(plan, day, profile, bank, state, records)
    return [dict(kind=kind, label=week.listed(kind.capitalize(), [week.bank[i] for i in row["addon"]]),
                 row=row, warnings=added(row)) for kind, row in week.addon_options(d)]


def additions(plan, day, field, kind, profile, bank, state, records):
    """The Exercises that could join the `kind` ("strength" or "mobility") ones in a day's `field`
    ("workouts" or "addon"), as {id, label, row, warnings}, those the week needs most first. Also:
      lacking  whether the week has none of its pattern or area yet
      first    whether it's the best one of its pattern or area"""
    week, d, added = open_day(plan, day, profile, bank, state, records)
    covered, seen, out = week.covered(GROUPED_BY[kind]), set(), []
    for w, group, row in week.additions(d, field, kind):
        out.append(dict(id=w["id"], label=w["name"], row=row, warnings=added(row),
                        lacking=group is not None and not covered[group], first=group not in seen))
        seen.add(group)
    return out


# What the draft and `addons` say about an Add-on in a row's reason (Week.explain_exercises).
ADDON_WHY = re.compile(r" ?(You added an? (?:mobility )?)?Add-on for [^.]*\.(?: In last week's plan too, [^.]*\.)?")


def without(d, bank, exercise=None):
    """Row `d` without one Exercise, or without its Add-on if none is given. The last Exercise of an
    Add-on takes the Add-on with it. None if there's nothing to remove, or if it's the last one a
    Session can't do without: that takes a swap or a full rest day."""
    def names(ids):
        return [bank[i]["name"] for i in ids if i in bank]
    if exercise is not None:
        workouts, addon = ([i for i in ids if i != exercise] for ids in (d["workouts"], d["addon"]))
        if len(workouts) < len(d["workouts"]):
            sports = {bank[i]["sport"] for i in workouts if i in bank}
            if not workouts or d["session"] == "Strength" and "strength" not in sports:
                return None
        elif len(addon) == len(d["addon"]):
            return None
        if addon or not d["addon"]:
            name = "".join(names([exercise])) or exercise
            joined, left = exercise_words(name, "addon" if len(addon) < len(d["addon"]) else "workouts")
            return dict(d, workouts=workouts, addon=addon, reason=told(d, left, joined))
    if not d["addon"]:
        return None
    # What was said about its Exercises goes too.
    reason = re.sub(r" ?You (?:added|removed) [^.]* (?:to|from) the Add-on\.", "", d.get("reason") or "")
    for name in names(d["addon"]):
        reason = re.sub(rf" ?You swapped [^.]* for {re.escape(name)}\.", "", reason)
    was = ADDON_WHY.search(reason)
    reason = ADDON_WHY.sub("", reason).strip()
    if not (was and was[1]):
        reason = f"{reason} You removed the Add-on.".strip()
    return dict(d, addon=[], reason=reason)


def step_warnings(days, state, bank):
    """A warning for each Quality Workout above the athlete's own step in `state`, which is the one
    the week was planned from (picking rule 10). icu.week_warnings can't give it: it has no state.
    A sport whose Ladders aren't tracked has no own step."""
    out = []
    for d in days:
        for w in (bank[i] for i in d["workouts"] if bank.get(i, {}).get("kind") == "quality"):
            own = state.get(w["sport"], {}).get("steps", {}).get(w["ladder"])
            above = sum(own < step <= int(w["step"]) for step in ladder_steps(bank, w["ladder"])) if own is not None else 0
            if above:
                out.append(f"{d['day']}: {w['id']} is {above} step{'' if above == 1 else 's'} above yours")
    return out


def move(plan, day, to, profile, bank):
    """Move a day's Session to another day of a plan (a draft, edited or not, or a Record from
    read_record). The two days change places, so nothing is lost. Returns:
      rows      the two changed days, whole, to put in plan["days"]
      warnings  the ones it would add to the plan
      note      a sentence saying where both Sessions went, `to`'s own included"""
    for d in (day, to):
        if d not in icu.DAYS:
            raise icu.PlanError(f"unknown day {d!r} (known: {', '.join(icu.DAYS)})")
    if day == to:
        raise icu.PlanError(f"{day}'s Session is already on {day}")
    a, b = (plan["days"][icu.DAYS.index(d)] for d in (day, to))
    for d in (a, b):
        if d["done"]:
            raise icu.PlanError(f"{d['day']} already has a Done value, so its Session stays there")
    everything = {**bank, **icu.other_workouts(profile)}

    def placed(d, on):
        reason = re.sub(r" ?You moved this from \w+\.", "", d.get("reason") or "")
        return dict(d, day=on["day"], date=on["date"],
                    reason=f"{reason} You moved this from {d['day']}.".strip())
    rows = sorted([placed(a, b), placed(b, a)], key=lambda d: d["date"])
    days = [next((r for r in rows if r["day"] == d["day"]), d) for d in plan["days"]]

    def warnings(week, pair):
        return ([f"{d['day']}: {w}" for d in pair for w in row_warnings(d, everything, plan["level"], profile)]
                + icu.week_warnings(week, bank, plan["level"], profile))

    def renamed(text):
        return re.sub(rf"\b({day}|{to})\b", lambda m: to if m[1] == day else day, text)
    before = warnings(plan["days"], (a, b))
    before += [renamed(w) for w in before]  # a problem that only moved along isn't a new one
    return dict(rows=rows, warnings=[w for w in warnings(days, rows) if w not in before],
                note=f"{session_name(a, everything)} moves to {to}, and {session_name(b, everything)} moves to {day}.")


def session_name(d, bank):
    """A day's Session in words: "Tue's Quality Session (Threshold 2)", "Sun's rest day"."""
    if not d["workouts"] and not d.get("gap"):
        return f"{d['day']}'s rest day" if d["session"] == "Recovery" else f"{d['day']}'s empty day"
    whole = [bank[i]["name"] if i in bank else i for i in d["workouts"] if not icu.is_exercise(bank.get(i, {}))]
    what = d["session"]
    if what == "Recovery":
        what = "Mobility" if d["workouts"] and all(bank.get(i, {}).get("sport") == icu.MOBILITY for i in d["workouts"]) else ""
    return " ".join(filter(None, [f"{d['day']}'s", what, "Session"])) + (f" ({', '.join(whole)})" if whole else "")


# ── writing Records ──────────────────────────────────────────────────────
# Both saves check everything, reading each file back, before they replace anything. They
# return what `saved` does: the files written, and why they weren't committed, if they weren't.
PLAN_COLUMNS = ("Day", "Date", "Session", "Workout", "Add-on", "Done")
ROW_FIELDS = ("day", "date", "session", "place", "workouts", "addon", "extend", "done")
LOAD_WARNING = re.compile(r"(2 push weeks|3 normal\+ weeks|form <= -20|ramp > 6); (accepted|overridden)")
GIT_TIMEOUT = 30  # seconds: a commit hook or a signing prompt must not hang a save
SAVING = threading.Lock()  # the page's server may get the same save twice at once


class RecordExists(icu.PlanError):
    """The week already has a Record, at `path`: open it as an Adjustment."""
    def __init__(self, path):
        super().__init__(f"{path.name} already exists: change it with an Adjustment")
        self.path = path


class RecordChanged(icu.PlanError):
    """The Record at `path` isn't the version that was opened: offer to reload it."""
    def __init__(self, path):
        super().__init__(f"{path.name} changed since it was opened: reload it")
        self.path = path


class DayPassed(icu.PlanError):
    """An Adjustment would change a day that has passed, or one with a Done value."""


def record_path(week):
    return icu.athlete_dir() / "weeks" / f"{week}.md"


def file_version(path):
    """What tells one content of a file from another, or None when there's no file."""
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def open_record(path):
    """read_record, plus its `path` and the `version` to give back when saving."""
    path = Path(path)
    version = file_version(path)  # first, so a change while reading is noticed at the save
    return dict(read_record(path), path=path, version=version)


def save_checkin(plan, bank, profile, review=None):
    """Write the coming week's Record and fill in last week's, then commit both.

    `plan`: level, days (as icu.parse_week gives them), reasoning, and load_warning, either
    None or "<rule>; accepted" or "<rule>; overridden".
    `review`: last week's path and version from open_record; done, {day: Done value}, where a
    day left out keeps its value; lines to add to the Review; and state, from next_state."""
    week = icu.week_id(plan["days"][0]["date"])
    path = record_path(week)
    with SAVING:
        if path.exists():
            raise RecordExists(path)
        writes = []
        if review:  # first, so a crash between the two can't leave last week without its Review
            last = Path(review["path"])
            text = filled_review(read_version(last, review["version"]), review, bank)
            writes.append((last, review["version"], text, lambda new: check_review(last, new, review, profile, bank)))
        writes.append((path, None, new_record(week, plan, profile),
                       lambda new: check_plan(new, plan["days"], bank, profile)))
        write_all(writes)
        return saved([w[0] for w in writes], f"Check-in {week}: {plan['level'].capitalize()}")


def can_change(d, today):
    """Whether an Adjustment may still change a day of a saved Plan."""
    return d["date"] >= today and not d["done"]


def save_adjustment(path, version, days, changes, reason, bank, profile, today):
    """Change the rows of a Record's Plan that differ from `days`, log `changes`, and commit.

    `days` is the whole week as it is now. `changes` are (date, text), one for each line under
    Adjustments. `reason` is the few words for the commit. DayPassed if a day before `today`
    would change, or one that has a Done value or would get one: that's the Review's to write.
    An error on a day that can't change, such as a Place that's gone, doesn't stop the save."""
    path = Path(path)
    with SAVING:
        text = read_version(path, version)
        week, old = icu.parse_week(path)[0]["week"], icu.parse_week(path)[1]
        changed = [(was, new) for was, new in zip(old, days) if plan_row(was) != plan_row(new)]
        for was, new in changed:
            if new["done"] or not can_change(was, today):
                raise DayPassed(f"{was['day']} can't be changed any more.")
        cells = {new["day"]: plan_cells(new) for _was, new in changed}
        text = add_lines(edit_plan(text, cells), "Adjustments", [
            f"- {dt.date.fromisoformat(str(date)):%m-%d}: {' '.join(what.split())}" for date, what in changes],
            before=("Review", "Next"))
        closed = tuple(f"{d['day']}: " for d in old if not can_change(d, today))
        write_all([(path, version, text, lambda new: check_plan(new, days, bank, profile, closed))])
        return saved([path], f"Adjustment {week}: {' '.join(reason.split()) or 'changed'}")


# building the text
def plan_row(d):
    """The fields of a day that its Plan row holds, whatever else the day carries."""
    row = {f: d.get(f) for f in ROW_FIELDS}
    return dict(row, place=row["place"] or None, done=row["done"] or "",
                extend=tuple(row["extend"]) if row["extend"] else None,
                workouts=list(row["workouts"] or []), addon=list(row["addon"] or []))


def plan_cells(d):
    """A day as the six cells of its Plan row: what icu.parse_week reads back."""
    d = plan_row(d)
    wid, minutes = d["extend"] or (None, None)
    workouts = [f"{i} +{minutes}" if i == wid else i for i in d["workouts"]]
    return [d["day"], f"{d['date']:%m-%d}", d["session"] + (f" @{d['place']}" if d["place"] else ""),
            ", ".join(workouts), ", ".join(d["addon"]), d["done"]]


def plan_table(days):
    rows = [list(PLAN_COLUMNS)] + [plan_cells(d) for d in days]
    widths = [max(map(len, column)) for column in zip(*rows)]
    lines = ["| " + " | ".join(c.ljust(w) for c, w in zip(row, widths)) + " |" for row in rows]
    return "\n".join([lines[0], "|" + "|".join("-" * (w + 2) for w in widths) + "|", *lines[1:]])


def new_record(week, plan, profile):
    level, warning = plan["level"], plan.get("load_warning")
    if level not in icu.ROUNDS:
        raise icu.PlanError(f"unknown level {level!r}")
    if warning and not LOAD_WARNING.fullmatch(warning):
        raise icu.PlanError(f"load_warning {warning!r} isn't a rule, then accepted or overridden")
    fields = [f"week: {week}", f"start: {plan['days'][0]['date']}", f"level: {level}",
              f'load_warning: "{warning}"' if warning else "load_warning: none"]
    if "ride" in (profile.get("tiers") or {}) and profile.get("ftp"):
        fields.append(f"ftp: {profile['ftp']}")
    # A typed line starting with # would read as a heading, and so as a part of the Record.
    reasoning = re.sub(r"^(?=#)", r"\\", "\n".join(plan["reasoning"].strip().splitlines()), flags=re.M)
    return "\n".join(["---", *fields, "---", "", f"# {week} · {level.capitalize()}", "", "## Plan", "",
                      plan_table(plan["days"]), "", "## Reasoning", "",
                      *([reasoning, ""] if reasoning else []), "## Adjustments", "", "## Review", ""])


def next_lines(state, bank):
    """The Next block's lines for a state (docs/week-records.md, "Next"); none without Ladders."""
    parts = []
    for sport, here in state.items():
        steps = [ladder_steps(bank, ladder)[here["steps"][ladder]]
                 for ladder in sorted(here["steps"], key=lambda l: (LADDERS[sport] + (l,)).index(l))]
        parts += [f"{sport}: {steps[0]}", *steps[1:], f"{sport} → {here['rotating'].replace('run-', '', 1)}"]
    return ["Ladders: " + " · ".join(parts)] if parts else []


def filled_review(text, review, bank):
    text = edit_plan(text, {day: [None] * 5 + [done] for day, done in review["done"].items()})
    lines = ["\n  ".join(l.strip() for l in line.splitlines() if l.strip()) for line in review["lines"]]
    text = add_lines(text, "Review", [f"- {l}" for l in lines if l], before=("Next",))
    return put_section(text, "Next", [f"- {l}" for l in next_lines(review["state"], bank)])


# editing a Record's text, leaving the rest as it was
def newline(text):
    return "\r\n" if "\r\n" in text else "\n"


def edit_plan(text, cells):
    """`cells` maps a day to its row's six cells, None for one to leave alone."""
    table = re.search(r"## Plan\r?\n(.*?)(\r?\n## |\Z)", text, re.S)  # as icu.parse_week finds it
    lines = table.group(1).split("\n")
    for n in [n for n, l in enumerate(lines) if l.startswith("|")][2:]:
        row = lines[n].rstrip("\r")
        parts = row.split("|")
        for i, value in enumerate(cells.get(parts[1].strip()) or [], start=1):
            if value is None or parts[i].strip() == value:
                continue
            parts[i] = f" {value} ".ljust(len(parts[i]))
            if i == len(parts) - 1:  # a row may end without its last |
                parts[i] = parts[i].rstrip()
        lines[n] = "|".join(parts) + lines[n][len(row):]
    return text[:table.start(1)] + "\n".join(lines) + text[table.end(1):]


def find_section(text, name):
    """Where a `## <name>` section's heading starts, its body starts and its body ends."""
    head = re.search(rf"^## {name}[ \t]*\r?(\n|\Z)", text, re.M)
    if not head:
        return None
    after = re.compile(r"^## ", re.M).search(text, head.end())
    return head.start(), head.end(), after.start() if after else len(text)


def put_section(text, name, lines, before=()):
    """Make `lines` the body of a section. One that's missing goes ahead of the first of
    `before` there is, or at the end."""
    nl = newline(text)
    found = find_section(text, name)
    if found:
        head, rest = text[:found[1]], text[found[2]:]
        head += "" if head.endswith("\n") else nl
    else:
        at = next((s[0] for s in (find_section(text, b) for b in before) if s), len(text))
        head, rest = text[:at], text[at:]
        head += "" if head.endswith("\n") else nl
        head += "" if re.search(r"\n\r?\n\Z", head) else nl
        head += f"## {name}{nl}"
    body = nl + nl.join(lines).replace("\r\n", "\n").replace("\n", nl) + nl if lines else ""
    return head + body + (nl + rest if rest else "")


def add_lines(text, name, lines, before=()):
    """Add list items at the end of a section. What it has stays as it is, byte for byte."""
    found, nl = find_section(text, name), newline(text)
    if found and not lines:
        return text
    if not found or not text[found[1]:found[2]].strip():
        return put_section(text, name, lines, before)
    body = text[found[1]:found[2]].rstrip()
    last = re.compile(r"[^\r\n]*").match(text, found[1] + len(body)).end()
    # After anything but a list, a blank line starts a new one.
    in_list = re.match(r"\s|[-*+] |\d+[.)] ", body.splitlines()[-1])
    lines = [l.replace("\r\n", "\n").replace("\n", nl) for l in lines]
    return text[:last] + ("" if in_list else nl) + "".join(nl + l for l in lines) + text[last:]


# checking, writing and committing
def read_version(path, version):
    """A Record's text with its line endings, if it's still the version that was opened."""
    data = path.read_bytes() if path.exists() else None
    if data is None or hashlib.sha256(data).hexdigest() != version:
        raise RecordChanged(path)
    return data.decode("utf-8")


def check_rows(path, days):
    """The Record at `path` must read back as `days`; its frontmatter and days."""
    fm, read = icu.parse_week(path)
    for got, want in zip(read, days):
        if plan_row(got) != plan_row(want):
            raise icu.PlanError(f"{want['day']}: the row wouldn't read back the same")
    return fm, read


def check_plan(path, days, bank, profile, closed=()):
    """PlanProblems if the Record has errors, but for those starting with one of `closed`."""
    _events, errors, _warnings = icu.check_week(*check_rows(path, days), bank, profile)
    errors = [e for e in errors if not e.startswith(tuple(closed))]
    if errors:
        raise icu.PlanProblems(errors)


def check_review(old, path, review, profile, bank):
    days = [dict(d, done=review["done"].get(d["day"], d["done"])) for d in icu.parse_week(old)[1]]
    for d in days:
        if d["day"] in review["done"]:
            try:
                read_done(d["done"])
            except StateError as e:
                raise StateError(f"{d['day']}: {e}") from None
    check_rows(path, days)
    record = read_record(path)
    if record["next"] != next_lines(review["state"], bank):
        raise icu.PlanError(f"{record['week']}: the Next block wouldn't read back the same")
    read_next(record, profile, bank)  # StateError if the next Check-in couldn't carry on


def write_all(writes):
    """Write (path, version, text, check) to temporary files, check each, then replace, so a
    crash can't leave half a Record. A `version` of None is a new file."""
    staged = []
    try:
        for path, _version, text, check in writes:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_name(f".{path.name}.tmp")
            staged.append(temp)
            with open(temp, "wb") as f:
                f.write(text.encode("utf-8"))
                f.flush()
                os.fsync(f.fileno())
            if path.exists():
                shutil.copymode(path, temp)
            check(temp)
        for path, version, _text, _check in writes:
            if file_version(path) != version:
                raise RecordChanged(path) if version else RecordExists(path)
        for temp, (path, *_rest) in zip(staged, writes):
            os.replace(temp, os.path.realpath(path))
    finally:
        for temp in staged:
            temp.unlink(missing_ok=True)


NO_HISTORY = ("no-repo", "no-git")  # reasons that aren't a problem: git is optional (README.md)


def saved(paths, message):
    """What a save returns: {paths, note, reason}. Without a commit, `reason` is a code for why:
    one of NO_HISTORY, or "failed"."""
    reason, why = commit(paths, message)
    return dict(paths=paths, reason=reason, note=f"Saved, but not added to the history: {why}." if reason else None)


def commit(paths, message):
    """Commit just these files in the athlete folder's own repo. Returns why it couldn't, as
    (reason, words), or (None, None)."""
    folder = icu.athlete_dir()
    # Look before running git: on a Mac without it, the command opens an installer.
    if not (folder / ".git").exists():
        return "no-repo", f"{folder} isn't a git repo"
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CEILING_DIRECTORIES=os.path.realpath(folder.parent))

    def git(*args):
        r = subprocess.run(["git", "-C", str(folder), *args], env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT)
        if r.returncode:
            said = (r.stderr.strip() or r.stdout.strip() or f"git {args[0]} failed").splitlines()
            raise OSError(said[0])
        return r.stdout
    try:
        files = [os.path.relpath(p, folder) for p in paths]
        git("add", "--", *files)
        if git("status", "--porcelain", "--", *files):
            git("commit", "--quiet", "--only", "-m", message, "--", *files)
    except FileNotFoundError:
        return "no-git", "git isn't installed"
    except subprocess.TimeoutExpired:
        return "failed", "git took too long"
    except OSError as e:
        return "failed", str(e)
    return None, None


# ── command line ─────────────────────────────────────────────────────────
USAGE = """Usage:
  planner.py draft --level light|normal|push [--unavailable Tue,Wed] [--start YYYY-MM-DD]
                   [--after-illness]

Prints a drafted week, and writes nothing. It reads profile.md, weeks/ and bank/ in athlete/,
or in $ATHLETE_DIR when that is set. --start is a Monday: the coming one if left out.
--after-illness makes the first training day an easy one."""


def draft_text(plan, bank):
    """A draft as text to read."""
    def names(ids):
        return ", ".join(bank[i]["name"] for i in ids)
    out = [f"{plan['week']} · {plan['level'].capitalize()}", ""]
    for d in plan["days"]:
        session = d["session"] + (f" @{d['place']}" if d["place"] else "")
        what = names(d["workouts"]) or ("" if d["gap"] else "Rest")
        minutes = [bank[i].get("duration_min") for i in d["workouts"]]
        if len(minutes) == 1 and minutes[0] and "min" not in what and "′" not in what:
            what += f" ({minutes[0]}′)"
        out.append(f"{d['day']} {d['date']:%m-%d}  {session:<15} {what}".rstrip())
        if d["addon"]:
            out.append(f"{'':<27}+ Add-on: {names(d['addon'])}")
        if d["gap"]:
            out.append(f"{'':<27}GAP: {d['gap']}")
        out.append(f"{'':<27}{d['reason']}")
    for title, lines in (("Not covered this week", plan["gaps"]), ("Warnings", plan["warnings"])):
        if lines:
            out += ["", f"{title}:"] + [f"  {l}" for l in lines]
    if plan["notes"]:
        out += ["", "Your profile's Notes, which the draft can't follow:", plan["notes"]]
    return "\n".join(out)


def cmd_draft(level, unavailable="", start=None, after_illness=False):
    profile, bank, records = load_profile(), icu.load_bank(), load_records()
    try:
        start = dt.date.fromisoformat(start) if start else target_week(records)
    except ValueError:
        raise icu.PlanError(f"--start {start!r} is not a YYYY-MM-DD date") from None
    if start.weekday():
        raise icu.PlanError(f"--start {start} is not a Monday")
    records = [r for r in records if r["start"] < start]
    state = read_state(records, profile, bank)
    away = [d.strip() for d in unavailable.split(",") if d.strip()]
    plan = draft(profile, bank, state, records, level, away, start, after_illness)
    print(draft_text(plan, {**bank, **icu.other_workouts(profile)}))


def main(argv):
    args = [a for a in argv[2:] if a != "--after-illness"]
    options = dict(zip(args[::2], args[1::2]))
    if argv[1:2] != ["draft"] or len(args) % 2 or "--level" not in options \
            or set(options) - {"--level", "--unavailable", "--start"}:
        sys.exit(USAGE)
    try:
        cmd_draft(**{k[2:]: v for k, v in options.items()}, after_illness="--after-illness" in argv)
    except icu.ProfileError as e:
        sys.exit(f"Athlete Profile problem: {e}")
    except icu.BankError as e:
        sys.exit(f"Workout Bank problem: {e}")
    except icu.PlanError as e:
        sys.exit(f"Can't draft the week: {e}")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # as icu.py does, for a Windows pipe
        stream.reconfigure(encoding="utf-8")
    main(sys.argv)
