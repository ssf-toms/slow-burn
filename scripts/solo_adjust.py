"""What the solo page's Adjustment asks the server (solo.py): changing the rest of the current
week. Like solo_checkin.py, each answer comes from the request and the files alone.

Every request but /api/adjust/open holds the week as the page has it now:
  week, version  the Record, as /api/adjust/open gave it
  days           the seven rows, from the `row` of each day
  ill            [day, ...]: the days that became rest because the person was ill
  reasons        {day: text}, only for saving: why, for each of the `changes`

Only today and later days without a Done value can change. That's checked here for every
request, and again by planner.save_adjustment before it writes.
"""
import re

import icu
import planner
import solo_week
from solo_checkin import part
from solo_week import DAY_NAMES, listed

MARK_WORDS = {"done": "Done", "partly": "Partly done", "missed": "Missed", "swapped": "Swapped"}
ILL_LINE = re.compile(r"^- (\d\d-\d\d): .* → rest \(ill\b", re.M)  # as `log` writes it
OVER = "That week is over, so its plan stays as it was."


class Adjustment:
    """The current week's Record, and the week as the page has it now."""
    def __init__(self, body, today):
        self.today, self.week = today, icu.week_id(today)
        if body.get("week") != self.week:
            raise planner.DayPassed(OVER)
        path = planner.record_path(self.week)
        if not path.exists():
            raise planner.RecordChanged(path)
        self.record = planner.open_record(path)
        if body.get("version") != self.record["version"]:
            raise planner.RecordChanged(path)
        self.profile = planner.load_profile()
        self.bank = solo_week.bank_for(self.profile)
        self.steps = solo_week.steps_before(self.record["start"], self.profile, self.bank)
        self.level, self.old = self.record["level"], self.record["days"]
        self.plan = dict(week=self.week, start=self.record["start"], level=self.level, days=self.rows(body.get("days")))
        said = part(body, "ill", list)
        if not all(d in icu.DAYS for d in said):
            raise icu.PlanError("The page sent an answer that can't be read. Reload it.")
        self.said_ill = {d["day"] for d in self.plan["days"] if d["day"] in said and rests(d)}

    def rows(self, rows):
        """The page's rows. DayPassed when one differs that can't change any more."""
        # An ID the Bank has lost since doesn't stop the page: the week then has an error to show.
        known = {**self.bank, **{i: None for d in self.old for i in icu.row_ids(d) if i not in self.bank}}
        # Nor does a Place the profile has lost.
        days = solo_week.read_rows(rows, self.record["start"], known, self.profile, {d["place"] for d in self.old if d["place"]})
        for i, (was, new) in enumerate(zip(self.old, days)):
            new["done"] = was["done"]  # the page isn't asked for it
            if not self.can_change(was):
                if planner.plan_row(was) != planner.plan_row(new):
                    raise planner.DayPassed(f"{DAY_NAMES[was['day']]} can't be changed any more.")
                days[i] = was
        return days

    def at_known_place(self, d):
        """The day at the default Place, when the profile has lost its own."""
        return d if d["place"] in (None, *icu.places(self.profile)) else dict(d, place=None)

    def can_change(self, d):
        return planner.can_change(d, self.today)

    def day(self, body):
        """The day a request asks about, if it can still change."""
        if body.get("day") not in icu.DAYS:
            raise icu.PlanError("The page asked about a day that can't be read. Reload it.")
        d = self.plan["days"][icu.DAYS.index(body["day"])]
        if not self.can_change(d):
            raise planner.DayPassed(f"{DAY_NAMES[d['day']]} can't be changed any more.")
        return d

    # ── what changed ──
    def changes(self):
        """What's different from the saved plan, in day order, as {day, days, text, log}: `text`
        in plain words, `log` for the Record. Two days that changed places are one change."""
        pairs = [(was, new) for was, new in zip(self.old, self.plan["days"]) if content(was) != content(new)]
        out, seen = [], set()
        for n, (was, new) in enumerate(pairs):
            day = new["day"]
            if day in seen:
                continue
            other = next(((w, x) for w, x in pairs[n + 1:] if content(w) == content(new) and content(x) == content(was)
                          and not {day, x["day"]} & self.said_ill), None)
            if other:
                to = other[1]
                seen.add(to["day"])
                out.append(dict(day=day, days=[day, to["day"]],
                                text=f"{DAY_NAMES[day]} and {DAY_NAMES[to['day']]} change places",
                                log=f"{day} and {to['day']} change places: {row_text(new)} on {day}, "
                                    f"{row_text(to)} on {to['day']}"))
                continue
            origin = next((w["day"] for w, _ in pairs if w is not was and w["workouts"] and content(w) == content(new)), None)
            title = solo_week.day_title
            edited = exercise_changes(was, new, self.bank)
            if edited:  # the same Session, with other Exercises or another Add-on
                text, log = edited
                out.append(dict(day=day, days=[day], text=f"{DAY_NAMES[day]}: {title(new, self.bank)}, {text}",
                                log=f"{session_text(new, self.bank)}, {log}"))
                continue
            out.append(dict(day=day, days=[day], text=f"{DAY_NAMES[day]}: {title(was, self.bank)} becomes {title(new, self.bank)}"
                                 + addon_words(was, new, self.bank),
                            log=f"{row_text(was)} → {row_text(new)}{addon_text(was, new)}"
                                + (f", moved from {origin}" if origin else "")))
        return out

    def log(self, reasons):
        """The lines for the Record's Adjustments, as planner.save_adjustment takes them."""
        out = []
        for c in self.changes():
            why = ", ".join(filter(None, ["ill" if c["day"] in self.said_ill else "", reasons.get(c["day"])]))
            out.append((self.plan["days"][icu.DAYS.index(c["day"])]["date"], c["log"] + (f" ({why})" if why else "")))
        return out

    # ── what to say about it ──
    def ill(self):
        """The full rest days that were for being ill: said now, or when an earlier change was saved."""
        text = self.record["path"].read_text(encoding="utf-8")
        at = planner.find_section(text, "Adjustments")
        logged = set(ILL_LINE.findall(text[at[1]:at[2]])) if at else set()
        return self.said_ill | {d["day"] for d in self.plan["days"] if rests(d) and f"{d['date']:%m-%d}" in logged}

    def own_warnings(self, plan):
        """The Adjustment rules the week checks don't cover (docs/planning-rules.md), and a Ladder
        step above the athlete's own."""
        out, ill = planner.step_warnings(plan["days"], self.steps, self.bank), [icu.DAYS.index(d) for d in self.ill()]
        if ill:
            back = dict(plan, days=plan["days"][max(ill) + 1:])
            out += [w for w in solo_week.own_warnings(back, self.bank, ill=True)
                    if self.can_change(plan["days"][icu.DAYS.index(w.partition(":")[0])])]
        fixed = (self.profile.get("availability") or {}).get("fixed") or {}
        for was in self.old:
            if was["session"] != "Other" or was["day"] not in fixed:
                continue
            out += [f"{d['day']}: {solo_week.day_title(was, self.bank)} is always on {was['day']} in your profile, "
                    "so it may not be there on another day." for d in plan["days"]
                    if d["day"] != was["day"] and d["session"] == "Other" and d["workouts"] == was["workouts"]
                    and self.old[icu.DAYS.index(d["day"])]["workouts"] != was["workouts"]]
        return out

    def new_warnings(self, rows):
        """The own_warnings that changing these rows would add."""
        now = self.own_warnings(self.plan)
        return [w for w in self.own_warnings(solo_week.with_rows(self.plan, rows)) if w not in now]

    def compared(self):
        """{lighter, harder}: a sentence when the changes leave the week lighter or harder than its
        Level, or None. A week that's harder in one way and lighter in another is called harder."""
        kinds = [cell["kind"] for cell in planner.template_cells(self.profile, self.level).values()]
        usual = kinds.count("Quality"), len(kinds) - kinds.count("Recovery")
        old, now = (counts(days, self.bank) for days in (self.old, self.plan["days"]))
        name = self.level.capitalize()

        def parts(changed):
            return listed(f"{n} {word}{'' if n == 1 else 's'} instead of {most or 'none'}" for n, was, most, word in
                          zip(now, old, usual, ("hard Session", "training day")) if changed(n, was) and changed(n, most))
        more, less = parts(int.__gt__), parts(int.__lt__)
        return dict(
            harder=f"This makes it harder than a usual {name} week: {more}. That's your choice to make. "
                   f"It stays in your records as a {name} week." if more else None,
            lighter=f"This makes it lighter than a usual {name} week: {less}. That's fine, and there's no need to "
                    f"catch up. It stays in your records as a {name} week." if less and not more else None)

    def alternative(self, d):
        """The row with a day's Alternative in place of its Session, or None. It may be at
        another Place: it's a swap on the day (picking rule 4)."""
        d, found = self.at_known_place(d), solo_week.alternative_of(d, self.bank, self.profile)
        if not found:
            return None
        place = next(p for p in planner.places_first(d["place"], self.profile)
                     if set(icu.needed_equipment(found)) <= icu.day_place(dict(d, place=p), self.profile)[1])
        row = dict(d, workouts=[found["id"]], extend=None, place=place, gap=None,
                   reason=f"You chose the Alternative to {solo_week.day_title(d, self.bank)}.")
        return dict(title=found["name"], row=solo_week.row_out(row))

    def view(self):
        out = solo_week.week_view(self.plan, self.bank, self.profile)
        ill = self.ill()
        for shown, was, d in zip(out["days"], self.old, self.plan["days"]):
            can = self.can_change(d)
            rest = dict(d, session="Recovery", workouts=[], addon=[], extend=None, place=None, gap=None,
                        reason="You made this a rest day.")
            shown.update(open=can, today=d["date"] == self.today,
                         rest=solo_week.row_out(rest) if can and not rests(d) else None,
                         swapTo=self.alternative(d) if can else None,
                         askIll=can and rests(d) and not rests(was), ill=d["day"] in ill)
            if can:
                shown["edits"] = solo_week.edits(d, self.bank, self.profile)
            if d["done"]:
                shown["summary"] = ". ".join(filter(None, [shown["summary"], done_words(d["done"])]))
        own = [dict(text=solo_week.words(w, self.bank), days=solo_week.problem_days(w), error=False)
               for w in self.own_warnings(self.plan)]
        can = {d["day"] for d in out["days"] if d["open"]}
        # A warning about a day that has passed is no use any more, and an error there stops nothing.
        warnings = [w for w in out["warnings"] + own if not w["days"] or can & set(w["days"])]
        return dict(out, version=self.record["version"], warnings=warnings, empty=[d for d in out["empty"] if d in can],
                    changes=[{k: c[k] for k in ("day", "days", "text")} for c in self.changes()], **self.compared())


def rests(d):
    return d["session"] == "Recovery" and not d["workouts"]


def content(d):
    """What a day holds, whichever day it is."""
    return {k: v for k, v in planner.plan_row(d).items() if k not in ("day", "date", "done")}


def counts(days, bank):
    """(Quality Sessions, training days). A day still waiting for a Workout is neither."""
    training = [d["session"] for d in days if (d["workouts"] or d["addon"]) and icu.training_day(d, bank)]
    return training.count("Quality"), len(training)


def row_text(d):
    """A row's Session for the log, by its Workout IDs: "swim-steady-2500 @gym", "rest"."""
    if not d["workouts"]:
        return "rest" if rests(d) else "nothing"
    return planner.plan_cells(d)[3] + (f" @{d['place']}" if d["place"] else "")


def session_text(d, bank):
    """row_text, with what a composed Session is instead of all its Exercises."""
    whole = [i for i in d["workouts"] if not icu.is_exercise(bank.get(i, {}))]
    if len(whole) == len(d["workouts"]):
        return row_text(d)
    kinds = [("Mobility" if g.mobility else "Strength") for g in solo_week.day_groups(d, bank) if isinstance(g, icu.Block)]
    return ", ".join(whole + kinds) + (f" @{d['place']}" if d["place"] else "")


def exercise_changes(was, new, bank):
    """How a day differs when it's still the same Session, as (plain words, the same for the log),
    or None when it's another one: "with Push-up instead of Bench press, without the Add-on"."""
    def whole(d):
        return d["session"], d["place"], d["extend"] or None, [i for i in d["workouts"] if not icu.is_exercise(bank.get(i, {}))]
    if whole(was) != whole(new) or was["workouts"] != new["workouts"] and not set(was["workouts"]) & set(new["workouts"]):
        return None

    def name(i):
        return bank[i]["name"] if i in bank else i
    text, log = [], []
    for field in ("workouts", "addon"):
        out, into = ([i for i in a[field] if i not in b[field]] for a, b in ((was, new), (new, was)))
        if field == "addon" and bool(was["addon"]) != bool(new["addon"]):
            text.append(addon_words(was, new, bank).removeprefix(", "))
            log.append(addon_text(was, new).removeprefix(", "))
        elif out or into:
            for said, called in ((text, name), (log, str)):
                said.append(" ".join(filter(None, [
                    f"with {listed(map(called, into))}" if into else "",
                    f"{'instead of' if into else 'without'} {listed(map(called, out))}" if out else ""])))
        elif was[field] != new[field]:
            text.append("in another order")
            log.append("in another order")
    return ", ".join(text), ", ".join(log)


def addon_text(was, new):
    if was["addon"] == new["addon"] or rests(new) and not rests(was):
        return ""
    return f", with the Add-on {', '.join(new['addon'])}" if new["addon"] else ", without the Add-on"


def addon_words(was, new, bank):
    """addon_text in plain words."""
    if not addon_text(was, new) or not new["addon"]:
        return addon_text(was, new)
    return f", with a {solo_week.addon_kind(solo_week.addon_exercises(new, bank)).lower()} Add-on"


def done_words(text):
    try:
        return MARK_WORDS[planner.read_done(text)["mark"]]
    except planner.StateError:
        return text


# ── the answers ──────────────────────────────────────────────────────────
def opened(week, today):
    """The current week as it's saved."""
    got = planner.open_record(planner.record_path(week))
    return Adjustment(dict(week=week, version=got["version"], days=[solo_week.row_out(d) for d in got["days"]]), today)


def open_week(body, today):
    """The current week, or {week: None} when it has no plan."""
    week = icu.week_id(today)
    return opened(week, today).view() if planner.record_path(week).exists() else dict(week=None)


def week(body, today):
    """The week after a change the page made with a row it was given."""
    return Adjustment(body, today).view()


def around(a, was, replacing=False):
    """What planner's options need for a day: (the day, the plan, state, records). The day is at a
    Place the profile still has, and when its Session is being replaced, without Workouts the
    Bank has lost. An edit keeps those: it isn't about them, and `edited` puts the Place back."""
    old = a.at_known_place(was)
    records = [r for r in planner.load_records() if r["start"] < a.record["start"]]
    if replacing:
        old = dict(old, workouts=[i for i in old["workouts"] if i in a.bank])
    plan = dict(a.plan, days=[old if d["day"] == old["day"] else d for d in a.plan["days"]])
    return old, plan, solo_week.state_before(records, a.profile, a.bank), records


def edited(options, was):
    """Options that change only an Add-on or an Exercise, at the day's own Place, lost or not."""
    return [dict(o, row=dict(o["row"], place=was["place"])) for o in options]


def swaps(body, today):
    """What could replace a day's Session, or one Exercise in it, best fit first, as at the Check-in."""
    a, exercise = Adjustment(body, today), solo_week.exercise_of(body)
    was = a.day(body)
    old, plan, state, records = around(a, was, replacing=exercise is None)
    options = planner.swaps(plan, old["day"], a.profile, icu.load_bank(), state, records, exercise)
    about = a.bank, a.profile, a.level, a.new_warnings
    if exercise is not None:
        return dict(options=solo_week.exercise_swaps(edited(options, was), old, exercise, *about, last_days(records)))
    return dict(options=same_elsewhere(a, was) + solo_week.swap_options(options, old, *about))


def last_days(records):
    return records[-1]["days"] if records else []


def addons(body, today):
    """The Add-ons a day could have, as at the Check-in."""
    a = Adjustment(body, today)
    was = a.day(body)
    old, plan, state, records = around(a, was)
    options = planner.addons(plan, old["day"], a.profile, icu.load_bank(), state, records)
    return dict(options=solo_week.addon_options(edited(options, was), a.bank, a.level, a.new_warnings))


def exercises(body, today):
    """The Exercises that could join one block of a day, as at the Check-in."""
    a, block = Adjustment(body, today), solo_week.block_of(body)
    was = a.day(body)
    old, plan, state, records = around(a, was)
    options = planner.additions(plan, old["day"], *block, a.profile, icu.load_bank(), state, records)
    return dict(options=solo_week.exercise_options(edited(options, was), a.bank, a.new_warnings, last_days(records)))


def kinds(body, today):
    """Anything the day could hold, by kind, as at the Check-in."""
    a = Adjustment(body, today)
    was = a.day(body)
    old, plan, state, records = around(a, was, replacing=True)
    found = planner.choices(plan, old["day"], a.profile, icu.load_bank(), state, records)
    return dict(options=solo_week.kind_options(found, was, old, a.bank, a.profile, a.level, a.new_warnings))


def same_elsewhere(a, d):
    """The day as it is, at each Place that has what it needs, when its own has gone."""
    if a.at_known_place(d) is d or not d["workouts"] or any(i not in a.bank for i in icu.row_ids(d)):
        return []
    needs, places = {t for i in icu.row_ids(d) for t in icu.needed_equipment(a.bank[i])}, icu.places(a.profile)
    view = solo_week.day_view(d, a.bank, a.profile, a.level)
    out = []
    for name in (p for p in places if needs <= places[p]):
        row = dict(d, place=None if name == next(iter(places)) else name)
        out.append(dict(title=view["title"], summary=view["summary"], note=f"The same, at {name}", warnings=[],
                        row=solo_week.row_out(row)))
    return out


def moves(body, today):
    """Where a day's Session could go, each with what changes places with it."""
    a = Adjustment(body, today)
    day, can = a.day(body)["day"], [d["day"] for d in a.plan["days"] if a.can_change(d)]
    return dict(options=solo_week.move_options(a.plan, day, can, a.bank, a.profile, a.new_warnings))


def save(body, today):
    """Write the changes. Returns the saved week, why it isn't in the history if that failed
    (`note`), and `from`, the first changed day: where sending it to intervals.icu starts."""
    a = Adjustment(body, today)
    changes = a.changes()
    if not changes:
        raise icu.PlanError("Nothing has changed yet.")
    reasons = {}
    for day, text in part(body, "reasons", dict).items():
        if day not in icu.DAYS or not isinstance(text, str) or len(text) > 500:
            raise icu.PlanError("The page sent a reason that can't be read. Reload it.")
        reasons[day] = " ".join(text.split())
    why = dict.fromkeys(reasons.get(c["day"]) or ("ill" if c["day"] in a.said_ill else "") for c in changes)
    done = planner.save_adjustment(
        a.record["path"], a.record["version"], a.plan["days"], a.log(reasons),
        "; ".join(filter(None, why)) or f"changed {listed([d for d in icu.DAYS if any(d in c['days'] for c in changes)])}",
        icu.load_bank(), a.profile, today)
    first = a.plan["days"][icu.DAYS.index(changes[0]["day"])]["date"]
    return dict(opened(a.week, today).view(), note=solo_week.save_note(done),
                **{"from": str(first)})


ROUTES = {"/api/adjust/open": open_week, "/api/adjust/week": week, "/api/adjust/swaps": swaps,
          "/api/adjust/kinds": kinds, "/api/adjust/moves": moves,
          "/api/adjust/addons": addons, "/api/adjust/exercises": exercises, "/api/adjust/save": save}
