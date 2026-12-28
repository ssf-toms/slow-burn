"""A week as the solo page shows it: names, instructions and warnings in plain words, and the
rows the page sends back. No web code, and no rules of its own: those are in planner.py and icu.py.

  day_view(d, bank, profile, level)      one day of a Plan, ready to show or print
  week_view(plan, bank, profile, ...)    all seven, and what to think about
  problems(plan, bank, profile, ...)     the week's errors and warnings, each with its days
  state_before(...), steps_before(...)   the Ladder steps a saved week was planned from
  swap_options(...), move_options(...)   what a day could change to, for the page's lists
  kind_options(...)                      anything a day could hold, for "Choose something else"
  addon_options(...), exercise_options(...), exercise_swaps(...)
                                         an Add-on or single Exercises to put in a day
  edits(d, bank, profile)                what can come out of a day, or be added
  read_rows(rows, start, bank, ...)      the page's rows as planner.py has them, checked
  words(text, bank)                      a sentence from planner.py or icu.py in plain words

`plan` is a dict with start, level and days, like planner.draft gives. `bank` includes the
profile's `other` activities: bank_for(profile).
"""
import datetime as dt
import re

import icu
import planner

DAY_NAMES = dict(zip(icu.DAYS, ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")))
PATTERNS = {"squat": ("squat", "bending the knees, like sitting down and standing up"),
            "hinge": ("hip hinge", "bending at the hips with a flat back"),
            "push": ("push", "pressing something away"),
            "pull": ("pull", "drawing something towards you"),
            "carry": ("carry", "walking or crawling under load"),
            "core": ("core", "keeping your middle steady"),
            "mobility": ("mobility", "slow and gentle")}
EQUIPMENT = {"bodyweight": "just your body", "bands": "bands", "band-anchor": "somewhere to anchor a band",
       "kettlebell": "a kettlebell", "dumbbells": "dumbbells", "barbell": "a barbell", "bench": "a bench",
       "cable": "a cable station", "pull-up-bar": "a pull-up bar", "machines": "weight machines",
       "smart-trainer": "a smart trainer", "pool": "a pool", "hr-strap": "a heart rate strap"}
PACE_NAMES = {"easy_run_pace": "easy run pace", "threshold_run_pace": "threshold run pace"}
PACE_BY_FEEL = {"easy_run_pace": "easy enough to hold a conversation",
                "threshold_run_pace": "a pace you could race for about an hour"}
NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven")
ROW_FIELDS = planner.ROW_FIELDS + ("activities", "alternative", "gap", "reason")
ID = re.compile(r"[A-Za-z0-9][\w:.-]*")


def bank_for(profile):
    others = {i: dict(w, kind="other") for i, w in icu.other_workouts(profile).items()}
    return {**icu.load_bank(), **others}


def listed(items):
    """"a, b and c"."""
    items = list(items)
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}" if items else ""


def sentence(text):
    return text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")


def date_text(date):
    return f"{date.day} {date:%B}"


def dates_text(start):
    """"Monday 2 to Sunday 8 November"."""
    end = start + dt.timedelta(days=6)
    first = str(start.day) if start.month == end.month else date_text(start)
    return f"Monday {first} to Sunday {date_text(end)}"


# ── plain words ──────────────────────────────────────────────────────────
def equipment_text(tags):
    """"kettlebell, bench" as "a kettlebell and a bench"."""
    return listed(EQUIPMENT.get(t.strip(), t.strip()) for t in tags.split(","))


def full_days(text):
    return re.sub(rf"\b({'|'.join(icu.DAYS)})\b", lambda m: DAY_NAMES[m[1]], text)


def words(text, bank):
    """A warning, gap or reason from planner.py or icu.py, in plain words. What has no wording
    of its own here still gets names instead of IDs."""
    day, rest = re.fullmatch(rf"(?:({'|'.join(icu.DAYS)}): )?(.*)", text, re.S).groups()

    def name(i):
        return bank[i]["name"] if i in bank else i
    for pattern, say in WORDING:
        m = re.fullmatch(pattern, rest)
        if m:
            rest = say(name, *m.groups())
            break
    else:
        rest = re.sub(r"[a-z0-9]+(?:-[a-z0-9]+)+", lambda m: name(m[0]) if m[0] in bank else EQUIPMENT.get(m[0], m[0]), rest)
        for field, called in PACE_NAMES.items():
            rest = rest.replace(field, f"your {called} in the profile")
        rest = re.sub(r"\b([Tt])he Bank\b", r"\1he Workout Bank", rest)
    rest = re.sub(r"(\d)′", r"\1 min", rest)
    return full_days(f"{day}: {rest}" if day else rest)


def _patterns_missed(_name, patterns):
    return "This week's strength has no " + listed(
        "{} exercise ({})".format(*PATTERNS[p]) if p in PATTERNS else p for p in patterns.split(", ")) + "."


BLOCK_NAMES = {"Strength block": "A strength Session", "Mobility block": "A mobility Session", "Add-on": "An Add-on",
               "Mobility block after a mobility Workout": "The mobility after a whole routine"}
# Each warning of icu.plan_problems and icu.week_warnings that would read badly as it is.
WORDING = [(re.compile(pattern, re.S), say) for pattern, say in (
    (r"Quality Sessions on consecutive days: (\w+) and (\w+)", lambda name, a, b:
        f"{a} and {b} are hard days in a row. An easier day between them lets your legs recover."),
    (r"(\d+) Quality Sessions?: a (\w+) week has at most (\d+)", lambda name, n, level, most:
        f"That makes {n} hard days. A {level} week has {NUMBERS[int(most)]} at most."),
    (r"(\d+) Quality Sessions?: this profile has none.*", lambda name, n:
        "Hard Sessions are only for a ride or run that's Primary in your profile."),
    (r"no Recovery Day.*", lambda name: "There's no Recovery Day left this week. Keep at least one."),
    (r"the week's strength misses (.+)", _patterns_missed),
    (r"(\S+) is planned more than once: (.+)", lambda name, i, days:
        f"{listed(days.split(', '))} have the same Workout, {name(i)}. A different one keeps it varied."),
    (r"(\S+) is (\d+)( m|′): (\w+) (\w+)s are (\S+?)( m|′)", lambda name, i, n, unit, level, sport, span, _:
        f"{name(i)} is {n}{unit}. A {sport} in a {level} week is {span}{unit}."),
    (r"(\S+) needs (easy_run_pace|threshold_run_pace) in the profile", lambda name, i, pace:
        f"{name(i)} goes by your {PACE_NAMES[pace]}, which isn't in your profile yet. Go by feel instead: "
        f"{PACE_BY_FEEL[pace]}."),
    (r"(\S+) needs (.+) \(not at (.+)\)", lambda name, i, tags, place:
        f"{name(i)} needs {equipment_text(tags)}, which your profile doesn't list at {place}."),
    (r"(\S+) is for (.+) weeks only", lambda name, i, levels:
        f"{name(i)} is meant for {' or '.join(l.capitalize() for l in levels.split('/'))} weeks only."),
    (r"(\S+) is on the profile's avoid list", lambda name, i: f"{name(i)} is on your list of exercises to avoid."),
    (r"(\S+) is in the row twice", lambda name, i: f"{name(i)} is in there twice."),
    (r"(.+) is not an allowed pairing .*", lambda name, sports:
        f"Your profile doesn't put {listed(sports.split(' + '))} together on one day."),
    (r"not in Bank: (.+)", lambda name, ids: listed(f"“{i}”" for i in ids.split(", "))
        + (" aren't" if "," in ids else " isn't") + " in the Workout Bank any more."),
    (r"unknown Place '@(.+)' \(profile places: .*\)", lambda name, place:
        f"This is planned at “{place}”, which isn't one of the places in your profile any more."),
    (r"(\d+) training days: a (\w+) week has (\d+) .*", lambda name, n, level, most:
        f"That makes {n} training days. A {level} week has {most} for you."),
    (r"(\S+) is (\d) steps? above yours", lambda name, i, n:
        f"{name(i)} is {NUMBERS[int(n)]} step{'' if n == '1' else 's'} above yours, so it may be too hard for now."),
    (r"a strength Add-on after a Quality Session", lambda name:
        "Strength exercises after a hard Session make a hard day harder."),
    (r"an? (.+) needs (\d+)–(\d+) Exercises, has (\d+)", lambda name, what, lo, hi, n:
        f"{BLOCK_NAMES.get(what, what)} usually has {lo} to {hi} exercises. This one has {n}."),
    (r"an Add-on on a full rest day.*", lambda name: "A rest day has nothing after it."),
    (r"an Add-on is all strength or all mobility.*", lambda name: "An Add-on is either strength or mobility, not both."),
    (r"no (\S+) (?:Workout|Exercise) fits.*?: they need (.+)", lambda name, sport, needs:
        f"Every {sport} Slow Burn has needs something you don't have: " + listed(
            f"your {PACE_NAMES[n]} in the profile" if n in PACE_NAMES else EQUIPMENT.get(n, n)
            for n in needs.split(", ")) + "."),
)]


# ── one day ──────────────────────────────────────────────────────────────
def reps(w):
    """"3 × 8 min", the hard part of a Quality Workout, or "" if its name doesn't say."""
    m = re.search(r": (\d+)×(\S+ min)", w["name"])
    return f"{m[1]} × {m[2]}" if m else ""


def minutes(w):
    m = re.match(r"\d+", str(w.get("duration_min", "")))
    return int(m[0]) if m else 0


def round_minutes(exercises, rounds, each=1.2):
    """About how long a composed block takes, to 5 minutes. Exercises have reps or a hold, not a
    length: `each` is the minutes for one with the change to the next. Then there's a rest."""
    return max(5, 5 * round(rounds * (each * exercises + 1.25) / 5))


def block_minutes(exercises, level):
    return round_minutes(len(exercises), icu.rounds_of(exercises, level), 1.5 if icu.all_mobility(exercises) else 1.2)


def addon_exercises(d, bank):
    return [bank[i] for i in d["addon"] if i in bank and icu.is_exercise(bank[i])]


def addon_kind(exercises):
    return "Mobility" if icu.all_mobility(exercises) else "Strength"


def group_title(g):
    if isinstance(g, icu.Block):
        return "Mobility" if g.mobility else "Strength"
    if g["kind"] == "quality" and g.get("ladder") in planner.LADDER_NAMES:
        return f"{planner.LADDER_NAMES[g['ladder']]} {g['sport']}"
    head, _, rest = g["name"].partition(": ")
    if g["kind"] == "endurance" and g["sport"] == "ride" and head.startswith("Endurance "):
        return "Endurance ride" + (f", {rest}" if rest else "")
    return head if g["kind"] == "test" else g["name"]


def day_groups(d, bank):
    """The day's Workouts and composed blocks. An ID the Bank no longer has is left out."""
    return icu.grouped([i for i in d["workouts"] if i in bank], bank)


def day_title(d, bank):
    if not d["workouts"]:
        return "Rest" if d["session"] == "Recovery" else "Nothing planned"
    if d["session"] == "Test":
        groups = day_groups(d, bank)
        return (group_title(groups[0]) if groups else ", ".join(d["workouts"])) + (
            ", then an easy spin" if planner.TEST_SPIN in d["workouts"] else "")
    # Two whole mobility Workouts, or one and a few Exercises, are one Mobility Session.
    titles = list(dict.fromkeys(map(group_title, day_groups(d, bank))))
    if "Mobility" in titles[1:]:
        titles.remove("Mobility")
    return ", then ".join([t if n == 0 else t.lower() if t in ("Mobility", "Strength") else t
                           for n, t in enumerate(titles)]) or ", ".join(d["workouts"])


def day_look(d, bank):
    """What colour the day gets."""
    if not d["workouts"]:
        return "rest" if d["session"] == "Recovery" else "gap"
    if d["session"] in ("Quality", "Test", "Endurance", "Strength", "Other"):
        return d["session"].lower()
    sports = {bank[i]["sport"] for i in d["workouts"] if i in bank}
    return "walk" if sports == {"walk"} else "other" if sports == {"other"} else "mobility"


def day_minutes(d, bank, level):
    """How long the day's Session takes, and its Add-on, both in minutes (0 for none)."""
    session = sum(block_minutes(g, level) if isinstance(g, icu.Block) else other_minutes(g)
                  for g in day_groups(d, bank))
    if d.get("extend"):
        session += d["extend"][1]
    exercises = addon_exercises(d, bank)
    return session, block_minutes(exercises, level) if exercises else 0


def other_minutes(w):
    m = re.search(r", (\d+) min\.$", w["prose"]) if w["sport"] == "other" else None
    return int(m[1]) if m else minutes(w)


def day_summary(d, bank, level):
    """The line under a day's title."""
    session, addon = day_minutes(d, bank, level)
    after = f"about {addon} min of {addon_kind(addon_exercises(d, bank)).lower()}" if addon else ""
    if not d["workouts"]:
        return after.capitalize() or ("A full day off" if d["session"] == "Recovery" else "")
    groups = day_groups(d, bank)
    blocks = [g for g in groups if isinstance(g, icu.Block)]
    parts = []
    hard = next((reps(g) for g in groups if not isinstance(g, icu.Block) and g["kind"] == "quality"), "")
    if hard:
        parts.append(f"{hard} hard, {session} min in all")
    elif blocks:
        parts += [f"{len(g)} {'gentle ' if g.mobility else ''}exercises, {icu.rounds_of(g, level)} rounds" for g in blocks]
        parts.append(f"about {session} min")
    elif session:
        parts.append(f"{session} min{', easy' if d['session'] == 'Endurance' else ''}")
    if after:
        parts.append(f"plus {after}")
    return ", ".join(parts)


def description(w, profile):
    """A Workout's text as paragraphs and lists, without its Markdown, and paces filled in."""
    text = w["prose"]
    for pace in icu.PACES:
        text = text.replace(icu.placeholder(pace), profile.get(pace) or PACE_BY_FEEL[pace])
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text))
    parts = []
    for line in text.splitlines():
        item = re.match(r"\s*(?:[-*]|\d+\.)\s+(.*)", line)
        heading = re.match(r"#+\s+(.*)", line)
        if item:
            if not parts or parts[-1]["type"] != "list":
                parts.append(dict(type="list", items=[]))
            parts[-1]["items"].append(item[1])
        elif heading or line.strip():
            if not parts or parts[-1]["type"] != "text" or heading or parts[-1].pop("end", None):
                parts.append(dict(type="text", text=heading[1] if heading else line.strip()))
            else:
                parts[-1]["text"] += " " + line.strip()
        elif parts and parts[-1]["type"] == "text":
            parts[-1]["end"] = True
    return [{k: v for k, v in p.items() if k != "end"} for p in parts]


def effort_words(pct):
    for most, said in ((55, "very easy"), (61, "easy"), (76, "steady, still easy"), (92, "comfortably hard"),
                       (100, "hard")):
        if pct <= most:
            return said
    return "very hard"


def ride_steps(text, profile):
    """A structured ride as its parts: {name, times, steps: [{minutes, length, percent, target,
    effort}]}. The target is in watts, or % of FTP when the profile has none."""
    ftp = re.fullmatch(r"\d+", str(profile.get("ftp") or ""))
    out = []
    for line in filter(None, map(str.strip, text.splitlines())):
        m = re.match(r"-\s*(?:(\d+)m)?(?:(\d+)s)?\s+(\d+)%", line)
        if m and (m[1] or m[2]):
            if not out:
                out.append(dict(name="Ride", times=1, steps=[]))
            mins, secs, pct = int(m[1] or 0), int(m[2] or 0), int(m[3])
            length = " ".join(filter(None, [f"{mins} min" if mins else "", f"{secs} sec" if secs else ""]))
            target = f"{round(int(ftp[0]) * pct / 100)} watts" if ftp else f"{pct}% of FTP"
            out[-1]["steps"].append(dict(minutes=mins + secs / 60, length=length, percent=pct, target=target,
                                         effort=effort_words(pct)))
            continue
        times = re.fullmatch(r"(\d+)x", line)
        if times:
            out.append(dict(name=f"Repeat {times[1]} times", times=int(times[1]), steps=[]))
        elif line.startswith("-"):  # a step written in a way this can't read: shown as it is
            out.append(dict(name=line.lstrip("- "), times=1, steps=[]))
        else:
            out.append(dict(name={"Warmup": "Warm up", "Cooldown": "Cool down"}.get(line, line), times=1, steps=[]))
    return out


def amount(e):
    """"8/side" as "8 times each side", "30 s" as "30 sec"."""
    text = str(e.get("reps") or e.get("hold"))
    side = "/side" in text
    text = text.replace("/side", "")
    if e.get("reps"):
        text = re.sub(r"^([\d–-]+)", r"\1 times", text)
    else:
        text = re.sub(r"\bs\b", "sec", text)
    return text + (" each side" if side else "")


def exercises_part(exercises, rounds, field, title=None):
    """`block` names it when the page asks what could be added to it."""
    return dict(type="exercises", title=title, field=field, rounds=rounds, mobility=icu.all_mobility(exercises),
                block=f"{field}-{icu.MOBILITY if icu.all_mobility(exercises) else 'strength'}",
                exercises=[dict(id=e["id"], name=e["name"], amount=amount(e), cue=e["cue"],
                            pattern=PATTERNS[e["pattern"]][0], about=PATTERNS[e["pattern"]][1]) for e in exercises])


def day_parts(d, bank, profile, level):
    """What to do on the day, in order: text, list, ride and exercises parts."""
    parts = []
    groups = day_groups(d, bank)
    for g in groups:
        if isinstance(g, icu.Block):
            parts.append(exercises_part(g, icu.rounds_of(g, level), "workouts", group_title(g) if len(groups) > 1 else None))
            continue
        if len(groups) > 1:
            parts.append(dict(type="heading", text=g["name"]))
        parts += description(g, profile)
        dose = (g.get("dose") or {}).get(level)
        if dose:
            parts.append(dict(type="text", text=f"Today: {dose}"))
        if g.get("workout_text"):
            text = g["workout_text"]
            if d.get("extend") and d["extend"][0] == g["id"]:
                text = icu.extended(text, d["extend"][1])
            parts.append(dict(type="ride", groups=ride_steps(text, profile)))
    addon = addon_exercises(d, bank)
    if addon:
        parts.append(exercises_part(addon, icu.rounds_of(addon, level), "addon",
                                    ("Straight after: " if d["workouts"] else "") + f"{addon_kind(addon)} Add-on"))
    return parts


def alternative_of(d, bank, profile):
    """The Alternative to swap to on the day, or None."""
    w = bank.get(d["workouts"][0]) if len(d["workouts"]) == 1 else None
    return icu.first_alternative(w, bank, profile) if w and w["kind"] == "endurance" else None


def row_out(d):
    """A day of a Plan for the page to keep and send back."""
    return {**{f: d.get(f) for f in ROW_FIELDS}, "date": str(d["date"])}


def day_view(d, bank, profile, level):
    quality = next((bank[i] for i in d["workouts"] if i in bank and bank[i]["kind"] == "quality"), None)
    session, addon = day_minutes(d, bank, level)
    look, alternative = day_look(d, bank), alternative_of(d, bank, profile)
    return dict(day=d["day"], name=DAY_NAMES[d["day"]], date=str(d["date"]), dateText=f"{d['date'].day} {d['date']:%b}",
                session=d["session"], look=look, title="Nothing planned yet" if look == "gap" else day_title(d, bank),
                summary=day_summary(d, bank, level), minutes=session + addon, place=d["place"],
                reason=words(d.get("reason") or "", bank), gap=sentence(words(d["gap"], bank)) if d.get("gap") else None,
                ladder=dict(name=planner.LADDER_NAMES.get(quality["ladder"], quality["ladder"]), step=int(quality["step"]),
                            of=max(planner.ladder_steps(bank, quality["ladder"]))) if quality else None,
                alternative=alternative["name"] if alternative else None,
                parts=day_parts(d, bank, profile, level), row=row_out(d))


def save_note(saved):
    """What to tell the person about a save's history, or None. Having none is fine."""
    return None if saved["reason"] in planner.NO_HISTORY else saved["note"]


# ── the week ─────────────────────────────────────────────────────────────
def problem_days(text):
    """The days a warning is about: the ones it names."""
    return [d for d in icu.DAYS if re.search(rf"\b{d}\b", text)]


def state_before(records, profile, bank):
    """The state a saved week was planned from, by the `records` before it, without a sport whose
    steps they don't show: there's nothing to compare its hard Sessions with."""
    try:
        return planner.read_state(records, profile, bank)
    except planner.StepsUnclear as e:
        state = planner.read_state(records, profile, bank, dict.fromkeys(e.sports, "new"))
        return {s: here for s, here in state.items() if s not in e.sports}


def steps_before(start, profile, bank):
    """state_before for the week from `start`, only to warn by: {} when an earlier Record can't be
    read, because that shouldn't stop a week that's already saved."""
    try:
        return state_before([r for r in planner.load_records() if r["start"] < start], profile, bank)
    except icu.PlanError:
        return {}


def own_warnings(plan, bank, away=(), ill=False, state=None):
    """What only the page knows to warn about: a Session on an `away` day, a first training day
    that isn't easy when the athlete is just back from being ill (docs/planning-rules.md), and a
    Ladder step above the athlete's own in `state`, the one the week is planned from."""
    out = [f"{d['day']}: You said you can't train on {d['day']}, but it has something planned."
           for d in plan["days"] if d["day"] in away and (d["workouts"] or d["addon"])]
    first = planner.hard_day_back((d["day"], d["session"], {bank[i]["sport"] for i in d["workouts"] if i in bank},
                                   icu.has_strength_addon(d, bank))
                                  for d in plan["days"] if d["workouts"] or d["addon"]) if ill else None
    if first:
        out.append(f"{first}: This is your first training day after being ill, so an easy Session or "
                   "a walk would be better.")
    return out + planner.step_warnings(plan["days"], state or {}, bank)


def problems(plan, bank, profile, away=(), ill=False, state=None):
    """Everything to say about a week, as {text, days, error}. With an error it can't be saved."""
    fm = dict(week=icu.week_id(plan["start"]), level=plan["level"])
    _events, errors, warnings = icu.check_week(fm, plan["days"], bank, profile)
    said = [(t, True) for t in errors] + [(t, False) for t in warnings + own_warnings(plan, bank, away, ill, state)]
    return [dict(text=words(t, bank), days=problem_days(t), error=error) for t, error in dict(said).items()]


def empty_days(days):
    """The days that ask for a Session and have none."""
    return [d["day"] for d in days if d["session"] not in ("Recovery", "") and not d["workouts"]]


def week_view(plan, bank, profile, away=(), ill=False, state=None):
    return dict(week=icu.week_id(plan["start"]), start=str(plan["start"]), dates=dates_text(plan["start"]),
                level=plan["level"], levelName=plan["level"].capitalize(),
                days=[day_view(d, bank, profile, plan["level"]) for d in plan["days"]],
                warnings=problems(plan, bank, profile, away, ill, state), empty=empty_days(plan["days"]))


# ── changing it ──────────────────────────────────────────────────────────
# The lists to choose from, for the Check-in and the Adjustment. `new_warnings(rows)` gives the
# page's own warnings that putting `rows` in the week would add.
def swap_options(options, old, bank, profile, level, new_warnings, show=None):
    """planner.swaps' options for the day `old`, as the page shows them. `show(option)` gives an
    option's {title, summary, note} and its row; the default is for a whole Session."""
    def session(o):
        return swap_view(o["label"], o["row"], old, bank, profile, level), chosen_row(o["row"], old, bank)
    out = []
    for o in options:
        view, row = (show or session)(o)
        out.append(dict(view, row=row_out(row), warnings=said_warnings(o, bank, new_warnings)))
    # A test stays last (picking rule 7).
    return sorted(out, key=lambda o: (o["row"]["session"] == "Test", bool(o["warnings"])))


def chosen_row(row, old, bank):
    """An option's row, with a reason that says the athlete chose it."""
    instead = "You chose this for the empty day." if not old["workouts"] and old["session"] != "Recovery" \
        else f"You chose this instead of {day_title(old, bank)}."
    return dict(row, reason=f"{instead} {row['reason']}".strip())


def said_warnings(option, bank, new_warnings):
    # planner.choices and the page both warn about a step: say it once.
    return list(dict.fromkeys(words(w, bank) for w in option["warnings"] + new_warnings([option["row"]])))


def kind_options(kinds, was, old, bank, profile, level, new_warnings):
    """planner.choices' kinds for the day `old`, as the page's two drop-downs show them: each has
    `options`, those of one group together, and `start`, the one to begin on. `was` is the day as
    the page has it, to mark the option that changes nothing (`now`)."""
    out = []
    for kind, options in kinds.items():
        shown = [dict(kind_view(o, old, bank, profile, level), own=o["own"], now=same_day(o["row"], was),
                      row=row_out(chosen_row(o["row"], old, bank)), warnings=said_warnings(o, bank, new_warnings))
                 for o in options]
        groups = list(dict.fromkeys(o["group"] for o in shown))
        shown.sort(key=lambda o: groups.index(o["group"]))
        out.append(dict(id=kind, name=kind.capitalize(), options=shown,
                        start=next((n for n, o in enumerate(shown) if o["own"]), 0)))
    return out


def same_day(a, b):
    return all((a.get(f) or None) == (b.get(f) or None) for f in ("session", "place", "workouts", "addon", "extend"))


def kind_view(o, old, bank, profile, level):
    """One of planner.choices' options: its `label` in the drop-down and the `group` it's under,
    and under that its title, summary, what it is (`about`) and what else it changes (`note`)."""
    row = o["row"]
    view = day_view(row, bank, profile, level)
    title, label, group = view["title"], o["label"], None
    first = bank[row["workouts"][0]] if row["workouts"] else None
    extra = sum(icu.is_exercise(bank[i]) for i in row["workouts"])
    if extra:  # composed: its label lists every Exercise
        about = o["label"]
        more = "" if row["session"] == "Strength" or icu.is_exercise(first) else f", with {extra} more exercises"
        title = label = title + more
    else:
        about = next((p["text"] for p in description(first, profile) if p["type"] == "text"), "") if first else ""
    if row["session"] == "Quality":
        group, ladder = title, view["ladder"]
        label = f"Step {ladder['step']}{', your step' if o['own'] else ''}: {reps(first) or first['name']}"
        title = f"{title}, step {ladder['step']} of {ladder['of']}" + (", your step" if o["own"] else "")
    elif row["session"] == "Test":
        group = "Fitness tests"
    elif row["session"] == "Endurance":
        group = first["sport"].capitalize()
    place = f"Place: {row['place'] or next(iter(icu.places(profile)))}." if first and row["place"] != old["place"] else ""
    return dict(label=label, group=group, title=title, summary=view["summary"], about=about,
                note=" ".join(filter(None, [place, o["note"]])))


def edits(d, bank, profile):
    """What the page's buttons do to a day besides swapping and moving it: `without`, the row
    without each of its Exercises (None when it has to stay), `withoutAddon`, or None when there's
    none, `canAdd`, whether it can have an Add-on, and `canAddExercises`, whether the Exercises it
    has can be joined by another."""
    exercises = [i for i in icu.row_ids(d) if i in bank and icu.is_exercise(bank[i])]

    def out(row):
        return row_out(row) if row else None
    return dict(without={i: out(planner.without(d, bank, i)) for i in exercises}, withoutAddon=out(planner.without(d, bank)),
                canAdd=bool(planner.addon_kinds(d, profile)), canAddExercises=planner.takes_exercises(d))


def addon_options(options, bank, level, new_warnings):
    """planner.addons' options, as the page shows them."""
    out = []
    for o in options:
        exercises = [bank[i] for i in o["row"]["addon"]]
        out.append(dict(title=o["kind"].capitalize(), note="", row=row_out(o["row"]), warnings=said_warnings(o, bank, new_warnings),
                        summary=f"{', '.join(e['name'] for e in exercises)}, about {block_minutes(exercises, level)} min"))
    return out


def exercise_options(options, bank, new_warnings, last):
    """planner.additions' options, as the page shows them. `last` is the last week's days."""
    done, out = {i for d in last for i in icu.row_ids(d)}, []
    for o in options:
        e = bank[o["id"]]
        what = f"For the {e['area']}" if e.get("area") else PATTERNS[e["pattern"]][0].capitalize()
        lacking = f"This week has nothing for the {e['area']} yet." if e.get("area") else \
            f"This week has no {PATTERNS[e['pattern']][0]} exercise yet."
        out.append(dict(title=o["label"], summary=f"{what}. {amount(e)}", same=o["first"], row=row_out(o["row"]),
                        note=" ".join(filter(None, [lacking if o["lacking"] else "", last_week_note(o["id"], done)])),
                        warnings=said_warnings(o, bank, new_warnings)))
    return out


def exercise_swaps(options, old, exercise, bank, profile, level, new_warnings, last):
    """planner.swaps' options for one Exercise of the day `old`, as the page shows them."""
    done, was = {i for d in last for i in icu.row_ids(d)}, bank[exercise]

    def show(o):
        new = next(i for i in icu.row_ids(o["row"]) if i not in icu.row_ids(old))
        e = bank[new]
        same = e["pattern"] == was["pattern"] and e.get("area") == was.get("area")
        return dict(title=e["name"], summary=amount(e), same=same, note=last_week_note(new, done)), o["row"]
    return swap_options(options, old, bank, profile, level, new_warnings, show)


def last_week_note(exercise, done):
    return "You did this last week." if exercise in done else ""


def exercise_of(body):
    """The Exercise a swap is about, or None when it's about the whole Session."""
    exercise = body.get("exercise")
    if exercise is not None and not isinstance(exercise, str):
        raise icu.PlanError("The page asked about an Exercise that can't be read. Reload it.")
    return exercise


def block_of(body):
    """(field, kind) of the block of Exercises a request names, as `exercises_part` gave it."""
    m = re.fullmatch(r"(workouts|addon)-(strength|mobility)", str(body.get("block")))
    if not m:
        raise icu.PlanError("The page asked about exercises that can't be read. Reload it.")
    return m.groups()


def swap_view(label, row, old, bank, profile, level):
    view = day_view(row, bank, profile, level)
    composed = any(icu.is_exercise(bank[i]) for i in row["workouts"])
    note = label if composed else view["reason"]
    addon = addon_exercises(old, bank)
    if addon and not row["addon"]:
        note = f"{note}{'' if note.endswith('.') else '.'} Leaves out the {addon_kind(addon)} Add-on."
    title = view["title"] + (f" +{row['extend'][1]} min" if row["extend"] else "")
    return dict(title=title, summary=view["summary"], note=note)


def move_options(plan, day, targets, bank, profile, new_warnings):
    """Where a day's Session could go, of the days `targets`, each with what changes places with it."""
    out = []
    for there in (d for d in plan["days"] if d["day"] in targets and d["day"] != day):
        to, moved = there["day"], planner.move(plan, day, there["day"], profile, bank)
        now = day_title(there, bank) if there["workouts"] or there["session"] == "Recovery" else "The empty day"
        out.append(dict(day=to, title=DAY_NAMES[to], summary=f"{now} moves to {DAY_NAMES[day]}.",
                        warnings=[words(w, bank) for w in moved["warnings"] + new_warnings(moved["rows"])],
                        said=words(moved["note"], bank), rows=[row_out(r) for r in moved["rows"]]))
    return out


def with_rows(plan, rows):
    new = {r["day"]: r for r in rows}
    return dict(plan, days=[new.get(d["day"], d) for d in plan["days"]])


def read_rows(rows, start, bank, profile, gone=()):
    """The page's seven rows as planner.py's days. They end up in a file, so everything in them
    is checked: PlanError if they aren't what the page was given. `gone` are Places the saved week
    has that the profile may have lost since."""
    def bad():
        return icu.PlanError("The page sent a week that can't be read. Reload it.")

    def ids(value):
        if not isinstance(value, list) or len(value) > 20 or not all(isinstance(i, str) and ID.fullmatch(i) for i in value):
            raise bad()
        return list(value)

    def text(value):
        if value is not None and (not isinstance(value, str) or len(value) > 5000):
            raise bad()
        return " ".join(value.split()) if value else ""
    if not isinstance(rows, list) or len(rows) != 7 or not all(isinstance(r, dict) for r in rows):
        raise bad()
    days = []
    for i, (day, r) in enumerate(zip(icu.DAYS, rows)):
        extend, session, place = r.get("extend"), r.get("session"), r.get("place") or None
        workouts, addon = ids(r.get("workouts")), ids(r.get("addon"))
        if r.get("day") != day or session not in icu.SESSION_KINDS | {""} \
                or place is not None and place not in {*icu.places(profile), *gone}:
            raise bad()
        if extend is not None:
            if not isinstance(extend, list) or len(extend) != 2 or extend[0] not in workouts or type(extend[1]) is not int:
                raise bad()
            extend = tuple(extend)
        for unknown in (w for w in workouts + addon if w not in bank):
            raise icu.PlanError(f"{unknown} isn't in the Workout Bank.")
        days.append(dict(day=day, date=start + dt.timedelta(days=i), session=session, place=place, workouts=workouts,
                         addon=addon, extend=extend, done="", activities=ids(r.get("activities") or []),
                         alternative=None, gap=text(r.get("gap")) or None, reason=text(r.get("reason"))))
    return days
