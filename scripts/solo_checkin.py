"""What the solo page's Check-in asks the server (solo.py). Each answer comes from the request
and the files alone: the page keeps the week while it's being planned, and sends it along.

A request holds what the person has said so far. Each part can be left out until it's known:
  target    the ISO week being planned, as /api/start gave it
  last      {week, version} of the last Record, as /api/start gave it
  answers   screen 1: done {day: {mark, effort, cut, sport}}, feel, ftp, pace
  choices   screen 2: level, away [day, ...], ill, ladders ("keep" or "drop"), start {sport:
            experience}, where a sport's steps start when the Records don't say
  days      screen 3: the seven rows, from the `row` of each day
  found     what /api/rides found on intervals.icu, as it gave it: each tab keeps its own
"""
import datetime as dt
import re

import icu
import planner
import solo_week
from solo_week import DAY_NAMES, NUMBERS, listed

MARKS = ("done", "partly", "missed", "swapped")
SPORT_NOUNS = {"ride": "A ride", "run": "A run", "swim": "A swim"}
RIDE_DONE = 0.8  # of the planned minutes: a shorter ride is left for the person to judge
FTP_RANGE = (50, 600)
FITNESS = ("ctl", "atl", "rampRate")  # what the Load Warnings read of a day on intervals.icu
# Why a save wasn't committed, when that's how it should be: without git it only saves (spec decision 11).
NO_HISTORY = re.compile(r"(isn't a git repo|git isn't installed)\.$")


class Checkin:
    """The files, and what the person has said so far."""
    def __init__(self, body, today):
        self.today = today
        self.profile = planner.load_profile()
        self.bank = solo_week.bank_for(self.profile)
        every = planner.load_records()
        self.start = planner.target_week(every, today)
        self.week = icu.week_id(self.start)
        self.saved = any(r["start"] == self.start for r in every)
        self.records = [r for r in every if r["start"] < self.start]
        self.last = self.records[-1] if self.records else None
        target = body.get("target")
        if target not in (None, self.week):
            if any(r["week"] == target for r in every):  # on a Monday the week after is next by now
                raise planner.RecordExists(planner.record_path(target))
            raise icu.PlanError("A new week has begun since you opened this page. Reload it.")
        self.version = self.reviewed = None
        if self.last:
            path = planner.record_path(self.last["week"])
            self.version = planner.file_version(path)
            self.old_lines = review_lines(path)
            self.reviewed = bool(self.last["next"]) or bool(self.old_lines) and (
                not planner.ladder_sports(self.profile) or all(d["done"] or not d["workouts"] for d in self.last["days"]))
        said = body.get("last")
        if said is not None:
            self.version = part(body, "last", dict).get("version")
            if not self.last or said.get("week") != self.last["week"]:
                raise planner.RecordChanged(planner.record_path(self.last["week"] if self.last else self.week))
        self.read_answers(part(body, "answers", dict))
        self.read_choices(part(body, "choices", dict))
        self.rows = body.get("days")
        self.found = read_found(part(body, "found", dict), self.last)

    # ── what the person said ──
    def read_answers(self, answers):
        self.done, self.feel = {}, part(answers, "feel", str)
        rows = {d["day"]: d for d in self.last["days"]} if self.last else {}
        for day, a in part(answers, "done", dict).items():
            if day not in rows or not isinstance(a, dict):
                raise icu.PlanError("The page sent an answer that can't be read. Reload it.")
            mark, effort, cut, sport = (a.get(k) for k in ("mark", "effort", "cut", "sport"))
            if mark is None:
                continue
            quality = self.quality(rows[day])
            if mark not in self.marks(rows[day]) or effort is not None and not (type(effort) is int and 1 <= effort <= 10) \
                    or cut is not None and not (type(cut) is int and 0 <= cut <= 20) \
                    or sport is not None and sport not in planner.SWAP_SPORTS:
                raise icu.PlanError(f"{DAY_NAMES[day]}'s answer can't be read. Choose it again.")
            effort = effort if quality and mark == "done" else None
            self.done[day] = dict(mark=mark, effort=effort, sport=sport if mark == "swapped" else None,
                                  cut=cut if quality and (effort or mark == "partly") else None)
        self.ftp, self.pace = new_ftp(answers.get("ftp")), new_pace(answers.get("pace"))

    def read_choices(self, choices):
        self.level, self.away = choices.get("level"), part(choices, "away", list)
        self.ill, self.drop = choices.get("ill") is True, choices.get("ladders") == "drop"
        if self.level not in (None, *icu.ROUNDS) or not all(d in icu.DAYS for d in self.away):
            raise icu.PlanError("The page sent a choice that can't be read. Reload it.")
        self.start_at = part(choices, "start", dict)
        if not all(s in planner.LADDERS and e in planner.STARTING_STEP for s, e in self.start_at.items()):
            raise icu.PlanError("The page sent a choice that can't be read. Reload it.")

    # ── last week ──
    def quality(self, d):
        """The day's Quality Workout, whose effort the Ladders need, or None."""
        return next((self.bank[i] for i in d["workouts"] if self.bank.get(i, {}).get("kind") == "quality"), None)

    def marks(self, d):
        """The answers that make sense for a day. "swapped" is only for Endurance
        (docs/week-records.md, "Done"), and a day with nothing planned isn't asked about."""
        if not d["workouts"]:
            return ()
        return MARKS if d["session"] == "Endurance" and self.swap_to(d) else MARKS[:3]

    def swap_to(self, d):
        planned = {self.bank[i]["sport"] for i in d["workouts"] if i in self.bank}
        return [(s, SPORT_NOUNS[s]) for s in ("run", "ride", "swim") if s not in planned]

    def unanswered(self):
        out = []
        for d in self.last["days"]:
            a = self.done.get(d["day"])
            what = None
            if self.marks(d) and not a:
                what = "mark"
            elif a and a["mark"] == "done" and self.quality(d) and not a["effort"]:
                what = "effort"
            elif a and a["mark"] == "swapped" and not a["sport"]:
                what = "sport"
            if what:
                out.append(dict(day=d["day"], what=what))
        return out

    def counted(self):
        """Last week as the climbing rules can read it. An answer that was left out never moves a
        Ladder: no answer counts as missed, and done without an effort as a step to repeat."""
        days = []
        for d in self.last["days"]:
            a = dict(self.done.get(d["day"]) or dict(mark="missed", effort=None, cut=None, sport=None))
            if a["mark"] == "done" and self.quality(d) and not a["effort"]:
                a["effort"] = 8
            days.append(dict(d, done=planner.done_text(a) if d["workouts"] else ""))
        return dict(self.last, days=days)

    def before(self):
        """The state the last Next block gives: after last week when that's looked back at, else
        the one last week was planned from."""
        return planner.read_state(self.read_from(), self.profile, self.bank, self.start_at)

    def read_from(self):
        return self.records if self.reviewed else self.records[:-1]

    def profile_changes(self):
        """What a changed profile does to the Ladders: (sentences, the sports whose starting steps
        the person has to choose). A line that can't be read is left for the draft to name."""
        records, unclear = self.read_from(), []
        try:
            try:
                state = planner.read_state(records, self.profile, self.bank)
            except planner.StepsUnclear as e:
                unclear = e.sports
                state = planner.read_state(records, self.profile, self.bank, dict.fromkeys(unclear, "new"))
        except planner.StateError:
            return [], []
        return changed_words({s: here for s, here in state.items() if s not in unclear}), unclear

    def state(self):
        """The state to plan from, after last week's answers."""
        try:
            state = self.before()
        except planner.StepsUnclear as e:
            raise icu.PlanError(f"First choose where your hard {listed(f'{s}s' for s in e.sports)} should start.") from None
        if self.last and not self.reviewed:
            state = planner.next_state(self.counted(), state, self.bank)
        if self.drop and self.weeks_without():
            state = {s: dict(here, failed={}, steps={
                l: planner.moved(self.bank, l, step, -1) for l, step in here["steps"].items()})
                for s, here in state.items()}
        return state

    def weeks_without(self):
        """How many weeks went by without a plan since the last Record."""
        return (self.start - self.last["start"]).days // 7 - 1 if self.last else 0

    def tested(self):
        return sorted(planner.tested_sports(self.counted(), self.bank)) if self.last and not self.reviewed else []

    def with_done(self):
        """The past weeks, the last one with its answers, for planner's look back through them."""
        if not self.last or self.reviewed:
            return self.records
        return self.records[:-1] + [self.counted()]

    # ── the coming week ──
    def updated_profile(self):
        """The profile, with a new FTP or pace if the person gave one after a test."""
        new, tested = dict(self.profile), self.tested()
        if self.ftp and "ride" in tested:
            new["ftp"] = self.ftp
        if self.pace and "run" in tested:
            new["threshold_run_pace"] = self.pace
        return new

    def warnings(self):
        return planner.load_warnings(self.records, self.found and self.found["fitness"], self.profile)

    def recommended(self):
        """(Level, why). Light when a Load Warning triggers (docs/planning-rules.md)."""
        hit = [LOAD_WORDS[w["rule"]] for w in self.warnings() if w["status"] == planner.TRIGGERED]
        if hit:
            return "light", " ".join(hit) + (" Your body gets fitter while it rests, so an easier week now helps the "
                                             "work you've done sink in.")
        if self.ill:
            return "light", "You're just back from being ill, so an easier week lets you find your feet."
        if not self.last:
            return "normal", "It's your first week, and Normal is the usual one."
        return "normal", "Nothing says you need an easier week, and Normal is the usual one."

    def draft(self):
        if self.level is None:
            raise icu.PlanError("Choose a Level first.")
        return planner.draft(self.updated_profile(), icu.load_bank(), self.state(), self.with_done(),
                             self.level, self.away, self.start, self.ill)

    def plan(self):
        """The week as the page has it now."""
        if self.level is None:
            raise icu.PlanError("Choose a Level first.")
        return dict(week=self.week, start=self.start, level=self.level,
                    days=solo_week.read_rows(self.rows, self.start, self.bank, self.profile))

    def view(self, plan):
        return solo_week.week_view(plan, self.bank, self.updated_profile(), self.away, self.ill)


def changed_words(state):
    """What a changed profile did to each sport's Ladders, in plain words."""
    out = []
    for sport, here in state.items():
        turns = " and ".join(planner.LADDER_NAMES[l] for l in here["cycle"])
        said = {"new": f"Hard {sport}s are new in your plan, so they start at the step for the experience in your profile.",
                "rotation": f"You have another number of hard {sport}s a week now, so the first one takes turns between {turns}.",
                "chosen": f"Hard {sport}s start at the step you chose, because your earlier weeks don't say which one you were on."}
        out += [said[here["changed"]]] if here.get("changed") else []
    return out


LOAD_WORDS = {
    "2 push weeks": "Your last two planned weeks were both Push.",
    "3 normal+ weeks": "Your last three weeks were all Normal or Push.",
    "form <= -20": "Your rides have left you more tired than usual, by intervals.icu's numbers.",
    "ramp > 6": "Your riding has gone up quickly, by intervals.icu's numbers.",
}


def part(body, name, kind):
    """A part of the request, or an empty one when it's left out."""
    value = body.get(name)
    if value is None:
        return kind()
    if not isinstance(value, kind):
        raise icu.PlanError("The page sent something that can't be read. Reload it.")
    return value


def read_found(found, last):
    """What /api/rides found, sent back: None without it, or when it's about another week."""
    if not found or not last or found.get("week") != last["week"]:
        return None

    def number(value):
        return type(value) in (int, float)

    def date(value):
        try:
            return str(dt.date.fromisoformat(value)) == value
        except (TypeError, ValueError):
            return False
    rows = part(found, "fitness", list)
    if type(found.get("count")) is not int or type(found.get("minutes")) is not int or not all(
            isinstance(w, dict) and date(w.get("id"))
            and all(w.get(k) is None or number(w[k]) for k in FITNESS) for w in rows):
        raise icu.PlanError("The page sent something that can't be read. Reload it.")
    return dict(found, fitness=rows)


def new_ftp(value):
    text = str(value or "").strip()
    if not text:
        return None
    lo, hi = FTP_RANGE
    if not re.fullmatch(r"[0-9]{2,3}", text) or not lo <= int(text) <= hi:
        raise icu.PlanError(f"The new FTP should be a number of watts between {lo} and {hi}, or empty.")
    return text


def new_pace(value):
    text = str(value or "").strip()
    if not text:
        return None
    m = re.fullmatch(r"([0-9]{1,2}:[0-5][0-9])\s*(?:/\s*km)?", text)
    if not m:
        raise icu.PlanError("The new pace should be minutes and seconds per km, like 4:50, or empty.")
    return f"{m[1]}/km"


def review_lines(path):
    """The lines a Record's Review already has."""
    text = path.read_text(encoding="utf-8")
    at = planner.find_section(text, "Review")
    return [l.strip() for l in re.split(r"^[-*]\s+", text[at[1]:at[2]], flags=re.M) if l.strip()] if at else []


# ── the answers ──────────────────────────────────────────────────────────
def start(body, today):
    """Everything the page needs to open."""
    connected = is_connected()
    if not (icu.athlete_dir() / "profile.md").exists():
        return dict(problem="no-profile", folder=str(icu.athlete_dir()), connected=connected)
    c = Checkin({}, today)
    target = dict(week=c.week, start=str(c.start), dates=solo_week.dates_text(c.start), saved=c.saved)
    return dict(problem=None, target=target, last=last_week(c) if c.last else None, connected=connected,
                ladders=bool(planner.ladder_sports(c.profile)))


def last_week(c):
    end = c.last["start"] + dt.timedelta(days=6)
    days = []
    for d in c.last["days"]:
        try:
            before = planner.read_done(d["done"])
        except planner.StateError:  # the person says it again
            before = dict(mark=None)
        view = solo_week.day_view(d, c.bank, c.profile, c.last["level"])
        marks = c.marks(d)
        days.append(dict({k: view[k] for k in ("day", "name", "look", "title", "summary", "ladder")},
                         marks=list(marks), swapTo=c.swap_to(d) if "swapped" in marks else [],
                         quality=bool(c.quality(d)), toCome=d["date"] > c.today,
                         answer=before if before["mark"] in marks else None))
    return dict(week=c.last["week"], version=c.version, dates=solo_week.dates_text(c.last["start"]),
                level=c.last["level"], reviewed=c.reviewed, over=end <= c.today, weeksWithout=c.weeks_without(),
                days=days)


def is_connected():
    """Whether intervals.icu is set up. It says nothing about reaching it."""
    try:
        return bool(icu.ATHLETE and icu.api_key())
    except (icu.ApiError, OSError, ValueError):
        return False


def rides(body, today):
    """Last week's rides by day, and `found`: what the requests after this one need of them."""
    c = Checkin(body, today)
    if not is_connected() or "ride" not in (c.profile.get("tiers") or {}):
        return dict(connected=False)
    if not c.last:
        return dict(connected=True, days={})
    first = c.last["start"]
    try:
        done = [a for a in icu.rides(first, first + dt.timedelta(days=6)) if "Ride" in (a.get("type") or "")]
        fitness = icu.fitness(today - dt.timedelta(days=planner.HISTORY_DAYS + 7), today)
    except icu.ApiError as e:
        return dict(connected=True, error=str(e), days={})
    found = dict(week=c.last["week"], count=len(done), minutes=sum(map(ride_minutes, done)),
                 fitness=[{k: w.get(k) for k in ("id", *FITNESS)} for w in fitness])
    days = {}
    for d in c.last["days"]:
        planned = [c.bank[i] for i in d["workouts"] if c.bank.get(i, {}).get("sport") == "ride"]
        took = [ride_minutes(a) for a in done if a["start_date_local"][:10] == str(d["date"])]
        if took:
            text = f"{listed(f'{n} min' for n in took)} ride{'s' if len(took) > 1 else ''} found"
        elif planned and d["date"] <= today:
            text = "No ride found on this day"
        else:
            continue
        days[d["day"]] = dict(text=text, done=bool(planned and took) and sum(took) >= RIDE_DONE * sum(
            map(solo_week.minutes, planned)))
    return dict(connected=True, days=days, found=found)


def ride_minutes(activity):
    return round((activity.get("moving_time") or 0) / 60)


def review(body, today):
    """What screen 1's answers mean so far."""
    c = Checkin(body, today)
    if not c.last or c.reviewed:
        return dict(messages={}, unanswered=[], tested=[])
    return dict(messages=effort_messages(c), unanswered=c.unanswered(), tested=c.tested())


def effort_messages(c):
    """{day: what a Quality Session's answer does to its Ladder}, from planner's own state."""
    try:
        after, out = planner.next_state(c.counted(), c.before(), c.bank), {}
    except planner.StepsUnclear:  # chosen on the next screen
        return {}
    for d in c.last["days"]:
        w, a = c.quality(d), c.done.get(d["day"])
        if not w or not a or a["mark"] == "missed" or a["mark"] == "done" and not a["effort"]:
            continue
        if w["sport"] not in after:
            continue
        name = f"{planner.LADDER_NAMES[w['ladder']]} {w['sport']}"
        if c.last["level"] == "light":
            out[d["day"]] = "Noted. A Light week leaves your steps where they are."
            continue
        steps = planner.ladder_steps(c.bank, w["ladder"])
        step, new = int(w["step"]), after[w["sport"]]["steps"][w["ladder"]]
        size = solo_week.reps(c.bank[steps[new]]) if new in steps else ""
        result = planner.outcome(a)
        if new > step:
            text = f"Manageable. Your next {name} goes one step up, to {size}."
        elif new < step:
            text = f"Very hard again, so your next {name} goes one step down, to {size}."
        elif result == "climb":
            text = f"Manageable. You're on the top step, so your next {name} is the same."
        else:
            said = {"failed": "Very hard."}.get(result, "Fine." if a["mark"] == "partly" else "Tough, but you did it.")
            text = f"{said} Your next {name} stays at this step ({size})."
            if result == "failed" and planner.moved(c.bank, w["ladder"], step, -1) != step:
                text += " If the next one is this hard too, it drops a step."
        out[d["day"]] = text
    return out


def choices(body, today):
    """Screen 2: the three Levels, which one to recommend, and why."""
    c = Checkin(body, today)
    level, why = c.recommended()
    changed, unclear = c.profile_changes()
    return dict(changed=changed, unclear=unclear, recommended=level, why=why, loadWarning=any(w["status"] == planner.TRIGGERED for w in c.warnings()),
                levels=[dict(id=l, name=l.capitalize(), text=level_text(c, l)) for l in icu.ROUNDS],
                weeksWithout=c.weeks_without(), lastDates=solo_week.dates_text(c.last["start"]) if c.last else None,
                ladders=bool(planner.ladder_sports(c.profile)))


def level_text(c, level):
    kinds = [cell["kind"] for cell in planner.template_cells(c.profile, level).values()]
    easy, hard = kinds.count("Recovery"), kinds.count("Quality")
    out = [f"{len(kinds) - easy} training days and {easy} easier {'one' if easy == 1 else 'ones'}."]
    if planner.ladder_sports(c.profile):
        out.append(f"{NUMBERS[hard].capitalize()} hard Session{'' if hard == 1 else 's'}.")
    tiers = c.profile.get("tiers") or {}
    for sport in ("ride", "run"):
        if sport in tiers:
            lo, hi = icu.LENGTHS[sport][level]
            out.append(f"Easy {sport}s of {lo}–{hi} min.")
    if "strength" in tiers:
        out.append(f"{icu.ROUNDS[level]} rounds of strength.")
    return " ".join(out)


def draft(body, today):
    c = Checkin(body, today)
    plan = c.draft()
    return dict(c.view(plan), notes=plan["notes"], gaps=other_gaps(plan, c.bank))


def other_gaps(plan, bank):
    """What the Bank can't cover, but for the strength patterns: the week's warnings have those."""
    return [solo_week.sentence(solo_week.words(g.partition(": ")[2], bank)) for g in plan["gaps"]
            if g.partition(":")[0] not in icu.STRENGTH_PATTERNS]


def week(body, today):
    """The week after a change the page made with a row it was given."""
    c = Checkin(body, today)
    return c.view(c.plan())


def day_of(body, plan):
    if body.get("day") not in icu.DAYS:
        raise icu.PlanError("The page asked about a day that can't be read. Reload it.")
    return plan["days"][icu.DAYS.index(body["day"])]


def with_rows(plan, rows):
    new = {r["day"]: r for r in rows}
    return dict(plan, days=[new.get(d["day"], d) for d in plan["days"]])


def own_new(c, plan, rows):
    """The page's own warnings that changing these rows would add."""
    now = solo_week.own_warnings(plan, c.bank, c.away, c.ill)
    return [w for w in solo_week.own_warnings(with_rows(plan, rows), c.bank, c.away, c.ill) if w not in now]


def swaps(body, today):
    """What could replace a day's Session, or one Exercise in it, best fit first."""
    c = Checkin(body, today)
    plan, exercise = c.plan(), body.get("exercise")
    old = day_of(body, plan)
    if exercise is not None and not isinstance(exercise, str):
        raise icu.PlanError("The page asked about an Exercise that can't be read. Reload it.")
    profile = c.updated_profile()
    options = planner.swaps(plan, old["day"], profile, icu.load_bank(), c.state(), c.with_done(), exercise)
    out = []
    for o in options:
        warnings = [solo_week.words(w, c.bank) for w in o["warnings"] + own_new(c, plan, [o["row"]])]
        row = o["row"]
        if exercise is None:
            instead = "You chose this for the empty day." if not old["workouts"] and old["session"] != "Recovery" \
                else f"You chose this instead of {solo_week.day_title(old, c.bank)}."
            view = swap_view(c, o["label"], row, old, profile)
            row = dict(row, reason=f"{instead} {row['reason']}".strip())
        else:
            view = exercise_view(c, row, old, exercise)
        out.append(dict(view, warnings=warnings, row=solo_week.row_out(row), test=row["session"] == "Test"))
    out.sort(key=lambda o: (o["test"], bool(o["warnings"])))  # a test stays last (picking rule 7)
    if exercise is None:
        out = first_planned(c, plan, old, profile) + out
    return dict(options=[{k: v for k, v in o.items() if k != "test"} for o in out])


def swap_view(c, label, row, old, profile):
    view = solo_week.day_view(row, c.bank, profile, c.level)
    composed = any(icu.is_exercise(c.bank[i]) for i in row["workouts"])
    note = label if composed else view["reason"]
    if old["addon"] and not row["addon"]:
        note = f"{note}{'' if note.endswith('.') else '.'} Leaves out the Strength Add-on."
    title = view["title"] + (f" +{row['extend'][1]} min" if row["extend"] else "")
    return dict(title=title, summary=view["summary"], note=note)


def exercise_view(c, row, old, exercise):
    new = next(i for i in icu.row_ids(row) if i not in icu.row_ids(old))
    e, was = c.bank[new], c.bank[exercise]
    last = {i for d in c.last["days"] for i in icu.row_ids(d)} if c.last else set()
    same = e["pattern"] == was["pattern"] and e.get("area") == was.get("area")
    return dict(title=e["name"], summary=solo_week.amount(e), same=same,
                note="You did this last week." if new in last else "")


def first_planned(c, plan, old, profile):
    """The way back to what the draft had on this day, if that isn't in the week any more."""
    def what(d):
        return d["session"], d["workouts"], d["addon"], d["extend"]
    drafted = c.draft()["days"][icu.DAYS.index(old["day"])]
    if what(drafted) in map(what, plan["days"]):
        return []
    view = solo_week.day_view(drafted, c.bank, profile, c.level)
    now = {p["text"] for p in solo_week.problems(plan, c.bank, profile, c.away, c.ill)}
    then = solo_week.problems(with_rows(plan, [drafted]), c.bank, profile, c.away, c.ill)
    return [dict(title=view["title"], summary=view["summary"], note="What Slow Burn first planned.", test=False,
                 warnings=[p["text"] for p in then if p["text"] not in now], row=view["row"])]


def moves(body, today):
    """Where a day's Session could go, each with what changes places with it."""
    c = Checkin(body, today)
    plan = c.plan()
    day, out = day_of(body, plan)["day"], []
    for to in (d for d in icu.DAYS if d != day):
        moved = planner.move(plan, day, to, c.updated_profile(), icu.load_bank())
        there = plan["days"][icu.DAYS.index(to)]
        now = solo_week.day_title(there, c.bank) if not solo_week.empty_days([there]) else "The empty day"
        warnings = [solo_week.words(w, c.bank) for w in moved["warnings"] + own_new(c, plan, moved["rows"])]
        out.append(dict(day=to, title=DAY_NAMES[to], summary=f"{now} moves to {DAY_NAMES[day]}.", warnings=warnings,
                        said=solo_week.words(moved["note"], c.bank), rows=[solo_week.row_out(r) for r in moved["rows"]]))
    return dict(options=out)


# ── saving and sending ───────────────────────────────────────────────────
def save(body, today):
    """Write the week, and last week's Review, then any new number after a test."""
    c = Checkin(body, today)
    if c.last and not isinstance(c.version, str):
        raise planner.RecordChanged(planner.record_path(c.last["week"]))
    plan, profile = c.plan(), c.updated_profile()
    changed = {k: profile[k] for k in ("ftp", "threshold_run_pace") if profile.get(k) != c.profile.get(k)}
    hit = [w["rule"] for w in c.warnings() if w["status"] == planner.TRIGGERED]
    done = planner.save_checkin(
        dict(level=c.level, days=plan["days"], reasoning=reasoning(c, plan, changed),
             load_warning=f"{hit[0]}; {'accepted' if c.level == 'light' else 'overridden'}" if hit else None),
        icu.load_bank(), profile, last_review(c))
    notes = [None if NO_HISTORY.search(done["note"] or "") else done["note"]]
    if changed:
        note = save_numbers(changed)
        notes.append(None if NO_HISTORY.search(note or "") else note)
    return dict(saved_view(c.week), note=" ".join(filter(None, notes)) or None)


def last_review(c):
    """What planner.save_checkin writes into last week's Record, or None when it's all there."""
    if not c.last:
        return None
    out = dict(path=planner.record_path(c.last["week"]), version=c.version, state=c.state())
    # Steps this week starts from that the Next block doesn't have yet go in it.
    if c.reviewed and not (c.drop and c.weeks_without()) and not changed_words(out["state"]):
        return None
    dropped = [f"After {c.weeks_without()} week{'' if c.weeks_without() == 1 else 's'} without a plan, every "
               "Ladder drops one step"] if c.drop and c.weeks_without() and out["state"] else []
    if c.reviewed:  # only the Next block changes, and its free notes move up
        notes = [l for l in c.last["next"] if not re.match(r"Ladders:", l) and not planner.OLD_NEXT_LINES.match(l)]
        return dict(out, done={}, lines=c.old_lines + notes + dropped)
    done = {day: planner.done_text(a) for day, a in c.done.items()
            if a["mark"] != "swapped" or a["sport"]}
    done.update({d["day"]: "✓" for d in c.last["days"] if d["session"] == "Recovery" and not d["workouts"]
                 and not d["done"] and d["date"] <= c.today})
    feel = " ".join(c.feel.split())[:4000]
    return dict(out, done=done, lines=c.old_lines + [l for l in (
        rides_line(c), reported_line(c), ladders_line(c)) if l] + dropped + ([f"How it felt: {feel}"] if feel else []))


def rides_line(c):
    if "ride" not in (c.profile.get("tiers") or {}):
        return None
    if not c.found:
        return "Rides: reported by hand"
    n, total = c.found["count"], c.found["minutes"]
    return f"Rides (intervals.icu): {n} ride{'' if n == 1 else 's'}, {total // 60} h {total % 60:02d} min"


def reported_line(c):
    said = {"done": "done", "partly": "partly done", "missed": "missed"}
    out = []
    for d in c.last["days"]:
        a = c.done.get(d["day"])
        if a:
            swapped = f"swapped for a {a['sport']}" if a["sport"] else "swapped"
            out.append(f"{d['day']} {solo_week.day_title(d, c.bank)} {said.get(a['mark'], swapped)}")
    return f"Reported: {'; '.join(out)}" if out else None


def ladders_line(c):
    if c.last["level"] == "light" or not planner.ladder_sports(c.profile):
        return None
    out = []
    for d in c.last["days"]:
        w, a = c.quality(d), c.done.get(d["day"])
        if not w:
            continue
        if not a or a["mark"] == "missed":
            out.append(f"{w['id']} {'missed' if a else 'not reported'}")
        elif a["mark"] == "done" and not a["effort"]:
            out.append(f"{w['id']} done, effort not given → repeat")
        else:
            how = f"at {a['effort']}/10" if a["effort"] else "partly done"
            cut = f" ({a['cut']} cut)" if a["cut"] else ""
            result = planner.outcome(a)
            out.append(f"{w['id']} {how}{cut} → {'repeat, a failed attempt' if result == 'failed' else result}")
    return f"Ladders: {' · '.join(out)}" if out else None


def reasoning(c, plan, changed):
    """The Record's Reasoning: why this Level, the Load Warnings, and each day's reason."""
    recommended, why = c.recommended()
    name = c.level.capitalize()
    chose = f"{name}, as recommended." if c.level == recommended else f"{name}, chosen over the recommended {recommended.capitalize()}."
    out = [f"Planned on the solo page. {chose} {why}",
           "Load Warnings: " + "; ".join(f"{w['rule']}: {w['status']}" for w in c.warnings()) + "."]
    if c.weeks_without():
        n = c.weeks_without()
        out.append(f"{n} week{'' if n == 1 else 's'} without a plan before this one"
                   + (f": the Ladder steps {'drop by one' if c.drop else 'stay'}." if c.state() else "."))
    out += changed_words(c.state())
    if c.away:
        out.append(f"Unavailable: {listed(d for d in icu.DAYS if d in c.away)}.")
    if c.ill:
        out.append("Just back from being ill.")
    out += [f"{ {'ftp': 'FTP', 'threshold_run_pace': 'Threshold run pace'}[k]} is now {v}, after last week's test."
            for k, v in changed.items()]
    out += ["", *(f"- {d['day']}: {d['reason']}" for d in plan["days"] if d["reason"])]
    empty = [d for d in plan["days"] if d["day"] in solo_week.empty_days(plan["days"])]
    out += ["", *(f"Left empty: {d['day']} ({d['gap'] or 'nothing chosen'})." for d in empty)] if empty else []
    warnings = solo_week.problems(plan, c.bank, c.updated_profile(), c.away, c.ill)
    out += ["", "Kept with these warnings:", *(f"- {w['text']}" for w in warnings)] if warnings else []
    return "\n".join(out)


def save_numbers(changed):
    """Put new numbers in the profile. Returns why that didn't fully work, or None. The week is
    saved by then, so a problem here is only told."""
    path = icu.athlete_dir() / "profile.md"
    try:
        version = planner.file_version(path)
        text = old = planner.read_version(path, version)
        for field, value in changed.items():
            text = set_field(text, field, value)

        def check(temp):
            was, new = icu.split_frontmatter(old.replace("\r\n", "\n")), icu.split_frontmatter(temp.read_text(encoding="utf-8"))
            if new != ({**was[0], **changed}, was[1]):
                raise icu.PlanError("the profile wouldn't read back the same")
        with planner.SAVING:
            planner.write_all([(path, version, text, check)])
            said = {"ftp": "FTP", "threshold_run_pace": "threshold run pace"}
            return planner.saved([path], "Setup: " + ", ".join(f"{said[k]} {v}" for k, v in changed.items()))["note"]
    except (icu.PlanError, OSError) as e:
        return f"The week is saved, but the new number isn't in your profile: {e}."


def set_field(text, field, value):
    """The profile's text with one top-level field changed, or added at the end of its frontmatter."""
    value = f'"{value}"' if ":" in value else value
    head = re.match(r"---\r?\n.*?(?=^---)", text, re.S | re.M)
    if not head:
        raise icu.PlanError("the profile has no frontmatter")
    new, n = re.subn(rf"^{field}:[^\r\n]*", lambda m: f"{field}: {value}", head[0], flags=re.M)
    return (new if n else f"{head[0]}{field}: {value}{planner.newline(text)}") + text[head.end():]


def record(body):
    """The path of the saved week a request names."""
    name = body.get("week")
    if not isinstance(name, str) or not re.fullmatch(r"[0-9]{4}-W[0-9]{2}", name):
        raise icu.PlanError("The page asked for a week that can't be read. Reload it.")
    path = planner.record_path(name)
    if not path.exists():
        raise icu.PlanError(f"There's no saved plan for {name}.")
    return path


def saved_view(name):
    """A saved week, as the page shows a drafted one."""
    profile = planner.load_profile()
    got = planner.open_record(record(dict(week=name)))
    return dict(solo_week.week_view(got, solo_week.bank_for(profile), profile), version=got["version"])


def saved(body, today):
    return saved_view(record(body).stem)


def push(body, today):
    """Send a saved week to intervals.icu. With anything to warn about it asks first: {confirm:
    sentences}, and sends only when the request says `confirmed`. Days before today are left
    alone, and so are those before `from`, the first day an Adjustment changed."""
    path = record(body)
    if not is_connected():
        raise icu.PlanError("intervals.icu isn't connected.")
    view = saved_view(path.stem)
    asks = [f"{DAY_NAMES[d]} is still empty. Nothing will be sent for that day." for d in view["empty"]]
    asks += [w["text"] for w in view["warnings"]]
    if asks and body.get("confirmed") is not True:
        return dict(confirm=asks)
    try:
        first = max(today, dt.date.fromisoformat(body.get("from") or view["start"]))
    except (TypeError, ValueError):
        raise icu.PlanError("The page asked to send from a day that can't be read. Reload it.") from None
    start_day = dt.date.fromisoformat(view["start"])
    sent = icu.send_push(icu.prepare_push(path, first if first > start_day else None, allow_warnings=True, today=today))
    return dict(pushed=sent["pushed"], errors=sent["push_errors"])


ROUTES = {"/api/start": start, "/api/rides": rides, "/api/review": review, "/api/choices": choices,
          "/api/draft": draft, "/api/week": week, "/api/swaps": swaps, "/api/moves": moves,
          "/api/save": save, "/api/saved": saved, "/api/push": push}
