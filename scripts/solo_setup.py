"""What the solo page's Setup asks the server (solo.py): making or changing the Athlete Profile
(docs/athlete-profile.md), and connecting intervals.icu (docs/intervals-icu.md).

The page keeps a form while the person fills it in, and sends all of it with each request:
  tiers {activity: tier}, other [{id, name, minutes, counts_as}], places [{name, tags}], avoid,
  experience, days, fixed {day: value}, pairings, alternatives, templates {level: {day: cell}},
  notes, and easy_run_pace, threshold_run_pace, ftp, lthr and max_hr as typed.
Each answer has a `view` of it: which questions to show, what can go on each day, and what's
wrong. Nothing is written until the save, which changes only what the form changed.
"""
import os
import re

import icu
import planner
import solo_profile
import solo_templates
from solo_checkin import FTP_RANGE, NO_HISTORY, part
from solo_profile import LEVELS
from solo_week import DAY_NAMES, EQUIPMENT, PATTERNS, listed

ENV_FILE = icu.ROOT / ".env"
GUIDE = icu.ROOT / "docs" / "intervals-icu.md"
TIERS = ("primary", "secondary", "occasional")
HEART_RANGE = (80, 230)
DAYS_A_WEEK = ("3", "4", "5", "6")
TYPED = ("easy_run_pace", "threshold_run_pace", "ftp", "lthr", "max_hr")
NAMES = {"experience": "experience", "avoid": "list of exercises to avoid", "easy_run_pace": "easy run pace",
         "threshold_run_pace": "threshold run pace", "pairings": "pairings", "alternatives": "Alternatives",
         "ftp": "FTP", "lthr": "threshold heart rate", "max_hr": "maximum heart rate"}
# The pairings there can be, in the order they're done.
PAIRINGS = (("mobility", "strength"), ("walk", "strength"), ("mobility", "walk"))
GAP = "- Bank gap, from the Setup page: "  # only lines that start like this are replaced

REST_DAY, WITH_MOBILITY = "Recovery: rest", "Strength: mobility, strength"
# The starters, from examples/. `tiers` and `cells` are what changes once the invented person's
# classes are gone, so that the templates still follow the generation rules.
STARTERS = {
    "walks": dict(file="profile-walks.md", name="Strength and mobility with walks",
                  text="This is for you if you're starting out, train at home with just your body, and like to walk."),
    "home": dict(file="profile-home.md", name="Mobility and strength at home",
                 text="This is for you if staying supple comes first, and you have dumbbells at home.",
                 tiers={"strength": "primary"},
                 cells={"light": {"Thu": WITH_MOBILITY, "Sat": "Recovery: mobility"},
                        "normal": {"Wed": WITH_MOBILITY, "Thu": "Recovery: walk"},
                        "push": {"Tue": WITH_MOBILITY, "Thu": WITH_MOBILITY, "Sun": REST_DAY}}),
    "gym": dict(file="profile-gym.md", name="Lifting, with some running",
                text="This is for you if strength comes first, you go to a gym once a week, and you run a little."),
    "riding": dict(file="profile-riding.md", name="Mostly riding",
                   text="This is for you if you ride a lot, on a smart trainer, with some strength and mobility beside it."),
    "triathlon": dict(file="profile.md", name="Riding, running and swimming",
                      text="This is for you if you ride and run most weeks, and swim now and then."),
}


# ── the form ─────────────────────────────────────────────────────────────
def asked(field, tiers):
    """The "Asked" column of the Fields table in docs/athlete-profile.md."""
    main = [a for a in tiers if tiers[a] == "primary"]
    return {"avoid": "strength" in tiers or "mobility" in tiers,
            "experience": "ride" in main or "run" in main,
            "easy_run_pace": "run" in tiers, "threshold_run_pace": "run" in main,
            "pairings": sum(a in tiers for a in ("mobility", "strength", "walk")) >= 2,
            "alternatives": sum(a in tiers for a in ("ride", "run", "swim")) >= 2,
            "ftp": "ride" in tiers, "lthr": "ride" in tiers, "max_hr": "ride" in tiers}[field]


def pairing(text):
    """The one of PAIRINGS a profile's value means, or None."""
    return next((p for p in PAIRINGS if set(p) == set(text.split("+"))), None)


def form_of(fields, templates, notes):
    """The form for a profile."""
    availability = fields.get("availability") or {}

    def known(value, values, spare):  # a value nobody can choose on the page shows as the nearest one
        return value if value in values else spare
    days = str(availability.get("days_per_week") or 4)
    return dict(
        tiers={a: t for a, t in (fields.get("tiers") or {}).items() if a in solo_templates.ACTIVITIES and t in TIERS},
        other=[dict({k: str(o.get(k, "")) for k in ("id", "name", "minutes")},
                    counts_as=known(o.get("counts_as"), ("training", "recovery"), "training"))
               for o in fields.get("other") or []],
        places=[dict(name=name, tags=[t for t in tags or [] if t in icu.EQUIPMENT_TAGS])
                for name, tags in (fields.get("places") or {}).items()],
        avoid=list(fields.get("avoid") or []), experience=known(fields.get("experience"), planner.STARTING_STEP, "new"),
        days=known(days, DAYS_A_WEEK, "6" if days.isdigit() and int(days) > 6 else "3"), fixed=dict(availability.get("fixed") or {}),
        pairings=[p for p in fields.get("pairings") or [] if pairing(p)],
        alternatives=known(fields.get("alternatives"), ("on", "off"), "off"),
        **{f: str(fields.get(f) or "") for f in TYPED},
        templates={level: dict(templates[level]) for level in LEVELS}, notes=own_notes(notes))


def starter_form(name, own):
    """The form with a starter in it. `own` is the existing profile's form, or None: what's about
    the person rather than their week stays theirs, and nothing of the invented person comes along."""
    s = STARTERS.get(name) if isinstance(name, str) else None
    if not s:
        raise icu.PlanError("There's no such starter. Reload the page.")
    read = planner.read_profile((icu.ROOT / "examples" / s["file"]).read_text(encoding="utf-8"))
    form = form_of(read, read["templates"], "")
    form["tiers"].update(s.get("tiers", {}))
    for level, days in s.get("cells", {}).items():
        form["templates"][level].update(days)
    mine = own or dict.fromkeys(TYPED, "")
    form.update({f: mine[f] for f in TYPED}, other=[], avoid=mine.get("avoid", []),
                experience=mine.get("experience", "new"), notes=mine.get("notes", ""),
                fixed={d: v for d, v in form["fixed"].items() if not v.startswith(icu.OTHER)})
    return form


def bad():
    return icu.PlanError("The page sent something that can't be read. Reload it.")


def text_of(value, most=200):
    """One line of text from the page."""
    if not isinstance(value, (str, type(None))) or len(value or "") > most:
        raise bad()
    return " ".join((value or "").split())


def slug(name, taken, spare):
    out = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or spare
    n = 1
    while (out if n == 1 else f"{out}-{n}") in taken:
        n += 1
    return out if n == 1 else f"{out}-{n}"


class Form:
    """What the page sent, checked: `form`, tidied up; `fields` as the profile would have them;
    and `errors`, {field, text, fatal}. A fatal one can't be saved. `old` is the profile's fields
    now, {} for a new one."""
    def __init__(self, sent, old, bank):
        self.old, self.bank, self.errors = old, bank, []
        self.form = f = {k: sent.get(k) for k in ("experience", "alternatives", "days", *TYPED)}
        f["tiers"] = {a: t for a, t in part(sent, "tiers", dict).items()}
        if not all(a in solo_templates.ACTIVITIES and t in TIERS for a, t in f["tiers"].items()) \
                or f["experience"] not in planner.STARTING_STEP or f["alternatives"] not in ("on", "off") \
                or f["days"] not in DAYS_A_WEEK:
            raise bad()
        if not f["tiers"]:
            self.error("tiers", "Choose at least one thing you want to do.")
        f["other"] = self.read_other(part(sent, "other", list))
        f["places"] = self.read_places(part(sent, "places", list))
        f["avoid"] = self.read_avoid(part(sent, "avoid", list))
        f["pairings"] = [p for p in part(sent, "pairings", list)]
        if not all(isinstance(p, str) and pairing(p) for p in f["pairings"]):
            raise bad()
        f["fixed"], had = part(sent, "fixed", dict), (old.get("availability") or {}).get("fixed") or {}
        if not all(d in icu.DAYS and isinstance(v, str) and (v == had.get(d) or re.fullmatch(solo_profile.PLAIN, v))
                   for d, v in f["fixed"].items()):
            raise bad()
        f["templates"] = self.read_templates(part(sent, "templates", dict))
        notes = sent.get("notes")
        if not isinstance(notes, str) or len(notes) > 50000:
            raise bad()
        f["notes"] = notes.replace("\r\n", "\n").replace("\r", "\n")
        for field in TYPED:
            f[field] = self.read_typed(field, text_of(f[field]))
        self.fields = self.merged()
        self.profile = dict(self.fields, templates=f["templates"])

    def error(self, field, text, fatal=True):
        self.errors.append(dict(field=field, text=text, fatal=fatal))

    def read_other(self, sent):
        out = []
        for o in sent:
            if not isinstance(o, dict) or o.get("counts_as") not in ("training", "recovery"):
                raise bad()
            name, minutes, i = text_of(o.get("name")).replace('"', "'"), text_of(o.get("minutes")), text_of(o.get("id"))
            taken = {x["id"] for x in out} | {text_of(x.get("id")) for x in sent if isinstance(x, dict) and x is not o}
            if not i:
                i = slug(name, taken, "activity") if name else ""
            elif i in {x["id"] for x in out} or not re.fullmatch(r"[A-Za-z0-9][\w.-]*", i):
                raise bad()
            if not name:
                self.error("other", "Give each activity of your own a name.")
            if not re.fullmatch(r"[0-9]{1,3}", minutes) or not int(minutes):
                self.error("other", f"Say how many minutes {name or 'it'} takes, as a number.")
            out.append(dict(id=i, name=name, minutes=minutes, counts_as=o["counts_as"]))
        return out

    def read_places(self, sent):
        out, known = [], self.old.get("places") or {}
        for p in sent:
            tags = p.get("tags") if isinstance(p, dict) else None
            if not isinstance(tags, list) or not all(isinstance(t, str) and t in icu.EQUIPMENT_TAGS for t in tags):
                raise bad()
            name = text_of(p.get("name"))
            name = name if name in known else slug(name, (), "place")
            if name in [x["name"] for x in out]:
                self.error("places", f"There are two places called {name}. Take one out.")
                continue
            out.append(dict(name=name, tags=list(dict.fromkeys(tags))))
        if not out:
            self.error("places", "Add at least one place where you train.")
        return out

    def read_avoid(self, sent):
        if not all(isinstance(i, str) and len(i) < 100 for i in sent):
            raise bad()
        for i in sent:
            if not icu.is_exercise(self.bank.get(i, {})):
                self.error("avoid", f"“{i}” is on your list of exercises to avoid, but there's no such exercise. Take it off the list.")
        return list(dict.fromkeys(sent))

    @staticmethod
    def read_templates(sent):
        out = {level: part(sent, level, dict) for level in LEVELS}
        for days in out.values():
            if list(days) != icu.DAYS or not all(isinstance(t, str) and len(t) < 200 and not re.search(r"[|\r\n]", t)
                                                 for t in days.values()):
                raise bad()
        return out

    def read_typed(self, field, value):
        """A number or pace, tidied. What the profile already has is fine as it is."""
        if not value or value == str(self.old.get(field) or ""):
            return value
        if field in icu.PACES:
            pace = r"([0-9]{1,2}:[0-5][0-9])"
            m = re.fullmatch(rf"{pace}(?:\s*[-–]\s*{pace})?\s*(?:/\s*km)?", value)
            if m and (field == "easy_run_pace" or not m[2]):
                return "–".join(filter(None, m.groups())) + "/km"
            example = "5:45 or 5:45–6:00" if field == "easy_run_pace" else "4:50"
            wrong = f"Write your {NAMES[field]} as minutes and seconds per km, like {example}, or leave it empty."
        else:
            lo, hi = FTP_RANGE if field == "ftp" else HEART_RANGE
            if re.fullmatch(r"[0-9]{2,3}", value) and lo <= int(value) <= hi:
                return value
            wrong = f"Your {NAMES[field]} should be a number between {lo} and {hi}, or empty."
        if asked(field, self.form["tiers"]):
            self.error(field, wrong)
        return value

    def merged(self):
        """The profile's fields with the form's answers in them. What the form can't show, such as
        an unknown field or Equipment tag, stays."""
        f, old = self.form, self.old
        others = {o.get("id"): o for o in old.get("other") or []}
        places = old.get("places") or {}
        tiers = {a: t for a, t in (old.get("tiers") or {}).items() if a not in solo_templates.ACTIVITIES or t not in TIERS}

        def tags(p):
            had = [t for t in places.get(p["name"]) or [] if t in p["tags"] or t not in icu.EQUIPMENT_TAGS]
            return had + [t for t in p["tags"] if t not in had]
        new = dict(
            old, tiers=in_order({**tiers, **f["tiers"]}, old.get("tiers")),
            other=[{**others.get(o["id"], {}), **o} for o in f["other"]],
            places={p["name"]: tags(p) for p in f["places"]},
            availability={**(old.get("availability") or {}), "days_per_week": f["days"],
                          "fixed": in_order(f["fixed"], (old.get("availability") or {}).get("fixed"))})
        for field in NAMES:
            if not asked(field, f["tiers"]):
                if asked(field, old.get("tiers") or {}):
                    new.pop(field, None)
                continue
            value = f[field]
            if field == "pairings":
                kept = [p for p in old.get(field) or [] if p in value or not pairing(p)]
                value = kept + [p for p in value if p not in kept]
            if value in ("", []) and (field != "pairings" or old and not old.get(field)):
                if old.get(field):
                    new.pop(field, None)
            elif not (value == "off" and old and field not in old):
                new[field] = value
        if not old:
            new["setup"] = {"sync_verified": "no", "strava_connected": "no"}
        return new

    # ── what the page shows ──
    def view(self):
        f, profile, bank = self.form, self.profile, self.bank
        shown = {field: asked(field, f["tiers"]) for field in NAMES}
        if not f["places"]:  # nothing can be said about the days without a place
            return dict(shown=shown, errors=self.errors, problems=[], removed=self.removed(), gaps=[], exercises=self.exercises(),
                        fixed=[], pairings=self.pairings(),
                        days={l: {d: [self.current(f["templates"][l][d])] for d in icu.DAYS} for l in LEVELS})
        fixed = solo_templates.fixed_options(profile, bank)
        for day, value in f["fixed"].items():
            if value not in [o["value"] for o in fixed]:
                said = solo_templates.fixed_label(value, profile)
                fixed.append(dict(value=value, label=f"{said[:1].upper()}{said[1:]} (doesn't fit any more)"))
                self.error("fixed", f"{DAY_NAMES[day]} is always {said}, which doesn't fit your other answers.", False)
        if shown["easy_run_pace"] and not f["easy_run_pace"]:
            self.error("easy_run_pace", "Slow Burn can't plan a run until it has your easy pace. A rough guess is fine.", False)
        if shown["threshold_run_pace"] and not f["threshold_run_pace"]:
            self.error("threshold_run_pace", "Until this is filled in, your hard runs are planned as easy ones.", False)
        days = {level: {day: self.day_options(level, day) for day in icu.DAYS} for level in LEVELS}
        return dict(shown=shown, errors=self.errors, problems=solo_templates.problems(profile, bank),
                    removed=self.removed(), gaps=solo_templates.gaps(profile, bank), exercises=self.exercises(), fixed=fixed,
                    pairings=self.pairings(), days=days)

    def current(self, text):
        return dict(value=text, label=solo_templates.text_label(text, self.profile), group=None)

    def day_options(self, level, day):
        """What can go on a day, with what's there now among it."""
        text = self.form["templates"][level][day]
        options = solo_templates.options(self.profile, self.bank, level, day)
        try:
            now = planner.parse_cell(text)
        except icu.ProfileError:
            now = None
        for o in options:
            if planner.parse_cell(o["value"]) == now:
                o["value"] = text  # the profile's own spelling of it
                return options
        return [self.current(text)] + options

    def pairings(self):
        """The pairings to ask about, each with the value the profile has for it."""
        out = []
        for p in (p for p in PAIRINGS if all(a in self.form["tiers"] for a in p)):
            value = next((v for v in self.form["pairings"] if pairing(v) == p), "+".join(p))
            names = ["gentle mobility work" if a == "mobility" else "a walk" if a == "walk" else a for a in p]
            out.append(dict(value=value, label=f"{names[0][:1].upper()}{names[0][1:]}, then {names[1]}"))
        return out

    def exercises(self):
        """The Exercises to choose from for `avoid`: those a Place has the Equipment for."""
        equipment = [set(p["tags"]) for p in self.form["places"]]
        wanted = {"mobility": "mobility" in self.form["tiers"]}
        groups = []
        for pattern, (name, what) in PATTERNS.items():
            exercises = [dict(id=w["id"], name=w["name"]) for w in self.bank.values() if icu.is_exercise(w)
                     and w["pattern"] == pattern and (w["id"] in self.form["avoid"] or wanted.get(
                         pattern, "strength" in self.form["tiers"]) and any(set(icu.needed_equipment(w)) <= tags for tags in equipment))]
            if exercises:
                groups.append(dict(name=name, text=what, exercises=exercises))
        unknown = [dict(id=i, name=i) for i in self.form["avoid"] if not icu.is_exercise(self.bank.get(i, {}))]
        return groups + ([dict(name="unknown", text="not in the Workout Bank", exercises=unknown)] if unknown else [])

    def removed(self):
        """What the save takes out because its question no longer applies, in words."""
        gone = [NAMES[f] for f in NAMES if self.old.get(f) and f not in self.fields and not asked(f, self.form["tiers"])]
        return f"Your {listed(gone)} will be taken out of your profile, because it no longer applies." if gone else ""

    def answer(self, **more):
        return dict(form=self.form, view=self.view(), **more)


def in_order(new, old):
    """`new` with the keys `old` has first, in their order: a file's lines stay where they are."""
    return {k: new[k] for k in [k for k in old or {} if k in new] + [k for k in new if k not in (old or {})]}


# ── Notes ────────────────────────────────────────────────────────────────
def own_notes(notes):
    """The Notes without the gaps this page wrote."""
    return "\n".join(l for l in notes.split("\n") if not l.startswith(GAP)).strip()


def notes_with(was, form, new_gaps, old_gaps):
    """The Notes to write, or None to leave them. Gaps are written when this save changes them, so
    another change never repeats the gaps a guided Setup already described."""
    had = [l[len(GAP):] for l in was["notes"].split("\n") if l.startswith(GAP)] if was else []
    write = new_gaps if not was or had or new_gaps != old_gaps else []
    typed = form["notes"].strip("\n").rstrip()
    if was and typed == own_notes(was["notes"]) and had == write:
        return None
    return "\n".join(([typed, ""] if typed and write else [typed] if typed else []) + [GAP + g for g in write])


# ── the answers ──────────────────────────────────────────────────────────
def existing():
    was = solo_profile.open_profile()
    return was, was["fields"] if was else {}


def setup(body, today):
    """The form for the profile there is, or for `starter`; without either, only the starters."""
    was, old = existing()
    form = form_of(old, was["templates"], was["notes"]) if was else None
    if body.get("starter") is not None:
        form = starter_form(body["starter"], form)
    out = dict(exists=bool(was), version=was["version"] if was else None, folder=str(icu.athlete_dir()),
               starters=[dict(id=i, name=s["name"], text=s["text"]) for i, s in STARTERS.items()],
               activities=[dict(id=a, name=n) for a, n in solo_templates.ACTIVITIES.items()],
               equipment=[dict(id=t, name=n[:1].upper() + n[1:]) for t, n in EQUIPMENT.items()])
    return Form(form, old, icu.load_bank()).answer(**out) if form else dict(out, form=None, view=None)


def check(body, today):
    return Form(part(body, "form", dict), existing()[1], icu.load_bank()).answer()


def save(body, today):
    """Write what the form changed. A starter over an existing profile needs `replace`."""
    was, old = existing()
    if body.get("version") != (was["version"] if was else None):
        raise solo_profile.ProfileChanged("Your profile was changed somewhere else after you opened it here. "
                                          "Nothing was saved.")
    if was and body.get("starter") is not None and body.get("replace") is not True:
        raise icu.PlanError("You already have a profile. Say that you want to replace it first.")
    bank = icu.load_bank()
    f = Form(part(body, "form", dict), old, bank)
    view = f.view()
    wrong = [e["text"] for e in view["errors"] if e["fatal"]]
    wrong += [f"{DAY_NAMES[p['day']]}, {p['level'].capitalize()}: {p['text']}" for p in view["problems"] if p["fatal"]]
    if wrong:
        raise icu.PlanError(" ".join(wrong))
    notes = notes_with(was, f.form, view["gaps"], solo_templates.gaps(dict(old), bank) if was else [])
    templates = f.form["templates"]
    if was:
        changed = {k: f.fields.get(k) for k in {**old, **f.fields} if not solo_profile.same(old.get(k), f.fields.get(k))
                   or (k in f.fields) != (k in old)}
        cells = {level: {d: t for d, t in days.items() if t != was["templates"][level][d]}
                 for level, days in templates.items()}
        text = solo_profile.edited(was["text"], changed, {l: c for l, c in cells.items() if c}, notes)
    else:
        text = solo_profile.new_text(f.fields, templates, notes or "")
    note = None
    if not was or text != was["text"]:
        note = solo_profile.save(body.get("version"), text, dict(f.fields, templates=templates))
    return dict(setup({}, today), note=None if NO_HISTORY.search(note or "") else note)


# ── intervals.icu ────────────────────────────────────────────────────────
ID_LINE = re.compile(rb"^([ \t]*INTERVALS_ATHLETE_ID[ \t]*=)[^\r\n]*", re.M)


def athlete_id(body, today):
    """Save the athlete ID in .env, changing only its line. Nothing else in there is read out."""
    new = body.get("id")
    new = new.strip() if isinstance(new, str) else ""
    if not re.fullmatch(r"i?[0-9]{1,12}", new):
        raise icu.PlanError("An athlete ID looks like i12345: an i and some numbers.")
    with planner.SAVING:
        data = ENV_FILE.read_bytes() if ENV_FILE.exists() else b""
        found = list(ID_LINE.finditer(data))
        if found:  # icu.py goes by the last one
            at = found[-1]
            text = data[:at.end(1)] + new.encode() + data[at.end():]
        else:
            text = data + (b"\n" if data and not data.endswith(b"\n") else b"") + b"INTERVALS_ATHLETE_ID=" + new.encode() + b"\n"
        write_private(ENV_FILE, text)
    icu.ATHLETE = new
    return dict(id=new)


def write_private(path, data):
    """Replace a file in one step. It's readable by its owner only, unless it already was by others."""
    path = path.resolve()
    temp = path.with_name(f"{path.name}.tmp")
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    temp.unlink(missing_ok=True)
    try:
        with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def key_file(body, today):
    """Make the empty file the person pastes their API key into. One that's there isn't touched."""
    try:
        os.close(os.open(icu.KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        pass
    return dict(path=str(icu.KEY_FILE))


def connection(body, today):
    """Who the API key belongs to, and whether that's the athlete ID in .env."""
    try:
        icu.api_key()
    except icu.ApiError:
        return dict(status="no-key")
    me = icu.call("GET", "", None, "0")
    status = "no-id" if not icu.ATHLETE else "ok" if me["id"] == icu.ATHLETE else "other-id"
    return dict(status=status, id=me["id"], name=me.get("name") or "")


def guide(body, today):
    """docs/intervals-icu.md for the page: {blocks: [{type, lines}]}, a line being a list of spans
    {text, bold, code, href}."""
    blocks = []
    for line in GUIDE.read_text(encoding="utf-8").splitlines():
        kind, text = next(((k, m[1]) for k, m in (
            (k, re.fullmatch(p, line)) for k, p in GUIDE_LINES) if m), (None, ""))
        if kind in ("steps", "list") and blocks and blocks[-1]["type"] == kind:
            blocks[-1]["lines"].append(spans(text))
        elif kind:
            blocks.append(dict(type=kind, lines=[spans(text)]))
    return dict(blocks=blocks, id=icu.ATHLETE or "", keyFile=str(icu.KEY_FILE), keyFileThere=icu.KEY_FILE.exists())


GUIDE_LINES = (("title", r"# (.+)"), ("heading", r"## (.+)"), ("steps", r"\d+\. (.+)"), ("list", r"- (.+)"), ("text", r"(.+)"))
SPAN = re.compile(r"\*\*(?P<bold>.+?)\*\*|`(?P<code>[^`]+)`|<(?P<url>https://[^>]+)>|\[(?P<text>[^\]]+)\]\((?P<href>https://[^)]+)\)")


def spans(text):
    out, at = [], 0
    for m in SPAN.finditer(text):
        out.append(dict(text=text[at:m.start()]))
        out.append(dict(text=m["bold"], bold=True) if m["bold"] else dict(text=m["code"], code=True) if m["code"]
                   else dict(text=m["url"] or m["text"], href=m["url"] or m["href"]))
        at = m.end()
    return [s for s in out + [dict(text=text[at:])] if s["text"]]


ROUTES = {"/api/setup": setup, "/api/setup/check": check, "/api/setup/save": save, "/api/setup/guide": guide,
          "/api/setup/athlete-id": athlete_id, "/api/setup/key-file": key_file, "/api/setup/connection": connection}
