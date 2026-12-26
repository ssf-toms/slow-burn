#!/usr/bin/env python3
"""The planning rules in code, for solo planning (ADR 0006). No web or network code.

The prose defines the rules: bank/README.md ("picking rule N"), docs/planning-rules.md
and docs/week-records.md. Change a rule there and here in the same commit.

  read_record(path)                      a Week Record as data
  read_state(records, profile, bank)     the state after the last Record, from its Next block
  read_done(text)                        a Done cell as data
  next_state(record, state, bank)        the state after a reviewed week
  load_warnings(records, fitness, profile)
  open_record(path)                      a Week Record with the version a save needs
  save_checkin(plan, bank, profile, review)
  save_adjustment(path, version, days, changes, reason, bank, profile)

The state maps each Primary sport with Ladders to:
  steps     {ladder: current step}
  cycle     the Ladders its rotating Quality slot goes through: two when the sport has both
            Quality slots (the second slot is always Sweet Spot or Tempo), three when it has one
  rotating  the Ladder the rotating slot uses next
  failed    {ladder: failed attempts in a row on the current step}, zeros left out
Ladder names are the Bank's `ladder` values (sweet-spot, run-tempo, ...).
"""
import datetime as dt
import hashlib
import os
import re
import shutil
import subprocess
import threading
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


# ── writing Records ──────────────────────────────────────────────────────
# Both saves check everything, reading each file back, before they replace anything. They
# return {paths, note}: the files written, and why they weren't committed, or None.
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
    day left out keeps its value; lines, the Review's; and state, from next_state."""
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


def save_adjustment(path, version, days, changes, reason, bank, profile):
    """Change the rows of a Record's Plan that differ from `days`, log `changes`, and commit.

    `days` is the whole week as it is now. `changes` are (date, text), one for each line under
    Adjustments. `reason` is the few words for the commit."""
    path = Path(path)
    with SAVING:
        text = read_version(path, version)
        week, old = icu.parse_week(path)[0]["week"], icu.parse_week(path)[1]
        cells = {new["day"]: plan_cells(new) for was, new in zip(old, days) if plan_row(was) != plan_row(new)}
        text = append_adjustments(edit_plan(text, cells), [
            f"- {dt.date.fromisoformat(str(date)):%m-%d}: {' '.join(what.split())}" for date, what in changes])
        write_all([(path, version, text, lambda new: check_plan(new, days, bank, profile))])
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
    text = put_section(text, "Review", [f"- {l}" for l in lines if l], before=("Next",))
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


def append_adjustments(text, lines):
    found = find_section(text, "Adjustments")
    if not lines:
        return text
    if not found or not text[found[1]:found[2]].strip():
        return put_section(text, "Adjustments", lines, before=("Review", "Next"))
    last = re.compile(r"[^\r\n]*").match(text, found[1] + len(text[found[1]:found[2]].rstrip())).end()
    return text[:last] + "".join(newline(text) + l for l in lines) + text[last:]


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


def check_plan(path, days, bank, profile):
    _events, errors, _warnings = icu.check_week(*check_rows(path, days), bank, profile)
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


def saved(paths, message):
    note = commit(paths, message)
    return dict(paths=paths, note=f"Saved, but not added to the history: {note}." if note else None)


def commit(paths, message):
    """Commit just these files in the athlete folder's own repo. Why it couldn't, or None."""
    folder = icu.athlete_dir()
    # Look before running git: on a Mac without it, the command opens an installer.
    if not (folder / ".git").exists():
        return f"{folder} isn't a git repo"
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
        return "git isn't installed"
    except subprocess.TimeoutExpired:
        return "git took too long"
    except OSError as e:
        return str(e)
    return None
