#!/usr/bin/env python3
"""intervals.icu client for slow-burn.

Usage:
  icu.py push-week athlete/weeks/2026-W44.md [--from YYYY-MM-DD] [--dry-run] [--allow-warnings]
  icu.py check-bank              run the mechanical checks on every Core and Personal Bank file
  icu.py clear-week 2026-W44
  icu.py events  YYYY-MM-DD YYYY-MM-DD
  icu.py rides   YYYY-MM-DD YYYY-MM-DD
  icu.py fitness YYYY-MM-DD YYYY-MM-DD
  icu.py whoami                  name and ID the API key belongs to, checked against .env
  icu.py test-ride YYYY-MM-DD    push a short Setup test ride; prints its event ID
  icu.py delete-event EVENT_ID

Week Record format: docs/week-records.md. Workout Bank: bank/README.md, plus the
athlete's Personal Workouts and Exercises in athlete/bank/ (or $ATHLETE_DIR/bank/).
push-week checks the plan against the Athlete Profile (docs/athlete-profile.md),
read from athlete/profile.md, or $ATHLETE_DIR/profile.md when that is set. It refuses
plan problems, and prints warnings about the week as a whole without stopping. With
--allow-warnings, for when the athlete has said yes to them, it refuses only errors. Solo
planning calls the same steps as functions (check_week, prepare_push, send_push, rides,
fitness): they return data, raise PlanError or ApiError, and can let plan warnings through.
Credentials: INTERVALS_ATHLETE_ID in .env; the API key in .intervals-key at the repo
root (gitignored), or INTERVALS_API_KEY in the environment, which wins. The key is
never read from .env. Setting both up: docs/intervals-icu.md.
"""
import base64
import datetime as dt
import http.client
import inspect
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = ROOT / ".intervals-key"  # the API key; only the user edits it
API = "https://intervals.icu/api/v1"
API_TIMEOUT = 30  # seconds
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SESSION_KINDS = {"Recovery", "Quality", "Endurance", "Test", "Strength", "Other"}
OTHER = "other:"                # Workout cell prefix for the profile's `other` activities
SMART_TRAINER = "smart-trainer"  # equipment tag
EXTENSION_MIN = (10, 15)         # allowed Extension minutes, Push Quality rides only
EXTENSION_PCT = 68               # Endurance (Zone 2) %FTP for Extension minutes
ROUNDS = {"light": 2, "normal": 3, "push": 4}  # composed strength, by Week Level
MOBILITY = "mobility"            # the mobility Exercise pattern, and the mobility sport
MOBILITY_ROUNDS = 2              # a composed mobility block, at every Level
STRENGTH_BLOCK = (3, 8)          # Exercises in a Workout cell's composed strength block
MOBILITY_BLOCK = (6, 8)          # Exercises in a composed Mobility Session
MOBILITY_TOP_UP = (2, 3)         # mobility Exercises after a whole mobility Workout
ADD_ON_BLOCK = (2, 4)            # Exercises in an Add-on
PACES = ("easy_run_pace", "threshold_run_pace")  # profile fields run Workouts write as {field}
# Bank frontmatter: the fields and values the mechanical checks know (bank/README.md).
WORKOUT_FIELDS = ("id", "name", "kind", "sport", "duration_min", "equipment", "delivery")
EXERCISE_FIELDS = ("id", "name", "pattern", "equipment")
KINDS = {"quality", "endurance", "mobility", "recovery", "test"}
SPORTS = {"ride", "run", "swim", "walk", "strength", "mobility"}
DELIVERIES = {"workout", "note"}
PATTERNS = {"squat", "hinge", "push", "pull", "carry", "core", "mobility"}
AREAS = ("hips", "thoracic spine", "ankles", "hamstrings", "shoulders")  # mobility Exercises
EQUIPMENT_TAGS = {"bodyweight", "bands", "band-anchor", "kettlebell", "dumbbells", "barbell",
                  "bench", "cable", "pull-up-bar", "machines", "smart-trainer", "pool", "hr-strap"}


class PlanError(Exception):
    pass


class ProfileError(PlanError):
    pass


class BankError(PlanError):
    pass


class PlanProblems(PlanError):
    """The plan is refused. `problems` are sentences, PlanWarnings among them if those count."""
    def __init__(self, problems):
        super().__init__("\n  ".join(problems))
        self.problems = problems


class PlanWarning(str):
    """A plan problem the person may decide to accept, in solo or guided planning. Any other
    problem is an error: the row can't become a calendar entry as written."""


class ApiError(Exception):
    """intervals.icu can't be reached or refused. The message never holds the API key."""


# ── config and HTTP ──────────────────────────────────────────────────────
def load_env():
    env, path = {}, ROOT / ".env"
    if not path.exists():  # dry runs and tests need no credentials
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'\"")
    return env


ENV = load_env()
ATHLETE = ENV.get("INTERVALS_ATHLETE_ID")


def api_key():
    """INTERVALS_API_KEY from the environment (never .env), else .intervals-key."""
    key = os.environ.get("INTERVALS_API_KEY")
    if key:
        return key
    key = KEY_FILE.read_text(encoding="utf-8").strip() if KEY_FILE.exists() else ""
    if key:
        return key
    raise ApiError("No intervals.icu API key. Paste it into .intervals-key at the repo root "
                   "(see docs/intervals-icu.md), or set INTERVALS_API_KEY.")


def call(method, path, body=None, athlete_id=None, /, **query):
    """`path` is under /athlete/<id>; athlete_id "0" means whoever owns the key.
    The first four are positional-only, so every keyword is a query param."""
    url = f"{API}/athlete/{athlete_id or ATHLETE}{path}"
    if query:
        url += "?" + "&".join(f"{k}={v}" for k, v in query.items())
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    key = api_key()
    token = base64.b64encode(f"API_KEY:{key}".encode()).decode()

    def safe(text):
        return str(text).replace(token, "***").replace(key, "***")
    req.add_header("Authorization", f"Basic {token}")
    req.add_header("User-Agent", "slow-burn/0.1")  # Cloudflare rejects urllib's default
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=API_TIMEOUT) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise ApiError("intervals.icu rejected the API key: check .intervals-key") from None
        said = safe(e.read().decode("utf-8", "replace"))[:300]
        raise ApiError(f"{method} {path} failed: HTTP {e.code} {said}") from None
    except (OSError, http.client.HTTPException) as e:
        raise ApiError(f"can't reach intervals.icu: {safe(getattr(e, 'reason', e))}") from None
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        raise ApiError(f"{method} {path}: can't read the reply from intervals.icu") from None


# ── Markdown parsing ─────────────────────────────────────────────────────
def split_top(s):
    """Split on commas outside quotes, brackets and braces."""
    parts, depth, quoted, cur = [], 0, False, ""
    for ch in s:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch in "[{":
            depth += 1
        elif not quoted and ch in "]}":
            depth -= 1
        if ch == "," and depth == 0 and not quoted:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def parse_value(v):
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        return [parse_value(x) for x in split_top(v[1:-1])]
    if v.startswith("{") and v.endswith("}"):
        return {k.strip(): parse_value(x) for k, _, x in
                (item.partition(":") for item in split_top(v[1:-1]))}
    if len(v) >= 2 and v[0] == v[-1] == '"':
        return v[1:-1].replace('\\"', '"')
    return v


def parse_block(lines, i=0, indent=0):
    """The YAML subset in docs/athlete-profile.md: maps nested by indentation,
    `- item` lists, and inline [..] / {..} values. Scalars stay strings."""
    out = {}
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        depth = len(line) - len(line.lstrip(" "))
        if depth < indent:
            break
        key, _, v = line.strip().partition(":")
        key = key.strip()
        i += 1
        if v.strip():
            out[key] = parse_value(v)
            continue
        nxt = next((l for l in lines[i:] if l.strip()), "")
        child = len(nxt) - len(nxt.lstrip(" "))
        if child <= depth:
            out[key] = ""
        elif nxt.lstrip().startswith("- "):
            items = []
            while i < len(lines) and lines[i].lstrip().startswith("- "):
                items.append(parse_value(lines[i].lstrip()[2:]))
                i += 1
            out[key] = items
        else:
            out[key], i = parse_block(lines, i, child)
    return out, i


def split_frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        raise PlanError("missing frontmatter")
    return parse_block(m.group(1).splitlines())[0], m.group(2)


def athlete_dir():
    return Path(os.environ.get("ATHLETE_DIR") or ROOT / "athlete")


def load_profile():
    path = athlete_dir() / "profile.md"
    if not path.exists():
        raise ProfileError(f"no Athlete Profile at {path}: run /setup")
    return split_frontmatter(path.read_text(encoding="utf-8"))[0]


def places(profile):
    """The profile's Places in order, each a set of Equipment tags. The first is the default."""
    if "places" not in profile:
        if "equipment" in profile:
            raise ProfileError("`equipment` is now `places`: write it as `places:` with "
                               "`home: [..]` under it (docs/athlete-profile.md)")
        raise ProfileError("no `places` in the Athlete Profile: run /setup")
    out = {name: set(tags or []) for name, tags in (profile["places"] or {}).items()}
    if not out:
        raise ProfileError("`places` needs at least one Place")
    return out


def day_place(d, profile):
    """A Plan row's Place name and Equipment: its `@<place>`, else the default Place."""
    known = places(profile)
    name = d.get("place") or next(iter(known))
    if name not in known:
        raise PlanError(f"{d['day']}: unknown Place '@{name}' (profile places: {', '.join(known)})")
    return name, known[name]


def load_exercise(fm, body):
    """An Exercise (bank/exercises/, ADR 0004): pushed only inside a composed note."""
    cue = re.sub(r"\n?Progress:.*", "", body.strip(), flags=re.S).strip()
    sport = MOBILITY if fm["pattern"] == MOBILITY else "strength"
    return {**fm, "kind": "exercise", "sport": sport, "delivery": "note",
            "cue": " ".join(cue.split()), "prose": body.strip()}


def bank_files(bank_dir, personal_dir):
    """Every Bank file with its origin: the Core Bank, then the athlete's Personal part."""
    for origin, d in (("core", bank_dir), ("personal", personal_dir)):
        for p in sorted(Path(d).rglob("*.md")):
            if p.name != "README.md":
                yield origin, p


def origin_label(origin):
    return "Core" if origin == "core" else "Personal"


def size_problem(name, n, bounds):
    """"<name> needs lo–hi Exercises, has n", or None when n is within `bounds`."""
    lo, hi = bounds
    return None if lo <= n <= hi else f"{name} needs {lo}–{hi} Exercises, has {n}"


def placeholder(pace):
    return "{" + pace + "}"


def file_problems(fm, body, exercise, core=False):
    """The mechanical checks on one Bank file's frontmatter (ADR 0005)."""
    if not exercise and "pattern" in fm:
        return ["has a pattern, so it's an Exercise: Exercises go in exercises/"]
    required = EXERCISE_FIELDS if exercise else WORKOUT_FIELDS
    problems = [f"missing {f}" for f in required if f not in fm]
    if exercise and ("reps" in fm) == ("hold" in fm):
        problems.append("needs exactly one of reps or hold")
    if "area" in fm and fm.get("pattern") != MOBILITY:
        problems.append("only a mobility Exercise has an area")
    elif core and exercise and fm.get("pattern") == MOBILITY and "area" not in fm:
        problems.append("missing area")
    for field, known in (("kind", KINDS), ("sport", SPORTS), ("delivery", DELIVERIES),
                         ("pattern", PATTERNS), ("area", AREAS)):
        if field in fm and fm[field] not in known:
            problems.append(f"unknown {field} {fm[field]!r} (known: {', '.join(sorted(known))})")
    tags = fm.get("equipment")
    if "equipment" in fm and not isinstance(tags, list):
        problems.append("equipment must be a list of tags, [] for none")
    elif tags:
        problems += [f"unknown equipment tag {t!r}" for t in tags if t not in EQUIPMENT_TAGS]
    if fm.get("delivery") == "workout" and "```intervals\n" not in body:
        problems.append("delivery: workout needs an ```intervals block")
    if fm.get("kind") == "quality":
        problems += [f"a quality Workout needs {f}" for f in ("ladder", "step") if f not in fm]
    return problems


def load_bank(bank_dir=None, personal_dir=None):
    """Workouts and Exercises, Core and Personal (ADR 0005), keyed by ID in one namespace.

    Every file must pass the mechanical checks: any failure is fatal, naming the file."""
    bank, where, problems = {}, {}, []
    bank_dir = bank_dir or ROOT / "bank"
    personal_dir = personal_dir or athlete_dir() / "bank"
    for origin, p in bank_files(bank_dir, personal_dir):
        here = f"{origin_label(origin)} {p}"
        try:
            fm, body = split_frontmatter(p.read_text(encoding="utf-8"))
        except PlanError as e:
            problems.append(f"{here}: {e}")
            continue
        exercise = p.parent.name == "exercises"
        found = file_problems(fm, body, exercise, origin == "core")
        if "id" in fm and fm["id"] != p.stem:
            found.append(f"id {fm['id']} doesn't match the file name {p.name}")
        problems += [f"{here}: {x}" for x in found]
        if found:
            continue
        if fm["id"] in bank:
            problems.append(f"duplicate Bank ID {fm['id']}: {where[fm['id']]} and {here}")
            continue
        where[fm["id"]] = here
        if exercise:
            bank[fm["id"]] = {**load_exercise(fm, body), "origin": origin}
            continue
        block = re.search(r"```intervals\n(.*?)\n```", body, re.S)
        prose = re.sub(r"```intervals\n.*?\n```", "", body, flags=re.S)
        prose = re.sub(r"^# .*\n", "", prose.strip())
        prose = re.sub(r"\n?Alternative: swap this for .*", "", prose).strip()
        bank[fm["id"]] = {**fm, "workout_text": block.group(1) if block else None,
                          "prose": prose, "origin": origin}
    for wid, w in bank.items():
        problems += [f"{where[wid]}: alternative {a} is not in the Bank"
                     for a in alternatives_of(w) if a not in bank]
    if problems:
        raise BankError("\n  ".join(problems))
    return bank


def parse_week(path):
    fm, body = split_frontmatter(Path(path).read_text(encoding="utf-8"))
    start = dt.date.fromisoformat(fm["start"])
    if start.weekday() != 0:
        raise PlanError(f"start {start} is not a Monday")
    iso = start.isocalendar()
    if fm["week"] != f"{iso[0]}-W{iso[1]:02d}":
        raise PlanError(f"week {fm['week']} doesn't match start {start}")
    plan = re.search(r"## Plan\n(.*?)(\n## |\Z)", body, re.S)
    if not plan:
        raise PlanError("no ## Plan section")
    rows = [l for l in plan.group(1).splitlines() if l.startswith("|")][2:]
    days = []
    for line in rows:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 6:
            raise PlanError(f"expected 6 columns: {line}")
        day, date_s, session, workouts, addon, done = cells
        session, _, place = session.partition("@")
        session, place = session.strip(), place.strip() or None
        date = start + dt.timedelta(days=DAYS.index(day))
        if date_s and date_s != date.strftime("%m-%d"):
            raise PlanError(f"{day}: Date {date_s} should be {date:%m-%d}")
        ids, extend = [], None
        for token in (w.strip() for w in workouts.split(",") if w.strip()):
            m = re.fullmatch(r"(\S+?)\s*\+(\d+)", token)
            if m:
                if extend is not None:
                    raise PlanError(f"{day}: more than one Extension")
                token, extend = m.group(1), (m.group(1), int(m.group(2)))
            ids.append(token)
        days.append(dict(day=day, date=date, session=session, place=place, workouts=ids,
                         addon=split_top(addon), extend=extend, done=done))
    if [d["day"] for d in days] != DAYS:
        raise PlanError("Plan must list Mon..Sun once each, in order")
    return fm, days


# ── building events ──────────────────────────────────────────────────────
def week_id(date):
    y, w, _ = date.isocalendar()
    return f"{y}-W{w:02d}"


def ext(week, suffix):
    return f"tp-{week}-{suffix}"


def other_workouts(profile):
    """The profile's `other` activities as note Workouts, keyed `other:<id>`."""
    others = profile.get("other") or []
    if not isinstance(others, list) or not all(
            isinstance(o, dict) and {"id", "name", "minutes"} <= set(o) for o in others):
        raise ProfileError("each `other` activity needs an id, name and minutes, like "
                           "`- {id: pilates, name: Pilates, minutes: 45, counts_as: training}`")
    return {OTHER + o["id"]: dict(id=OTHER + o["id"], name=o["name"], sport="other",
                                  delivery="note", equipment=[],
                                  prose=f"{o['name']}, {o['minutes']} min.")
            for o in others}


def needed_equipment(w):
    # A smart trainer only decides whether a structured ride is indoor or outdoor.
    return [t for t in w.get("equipment") or []
            if not (t == SMART_TRAINER and w["delivery"] == "workout")]


def avoided(profile, bank):
    """The Exercises the athlete can't or won't do (`avoid`, docs/athlete-profile.md). An ID that
    isn't an Exercise is an error: a slip there would plan the very Exercise they ruled out."""
    ids = profile.get("avoid") or []
    if not isinstance(ids, list):
        raise ProfileError("`avoid` must be a list of Exercise IDs, like [bear-crawl]")
    unknown = [i for i in ids if not is_exercise(bank.get(i, {}))]
    if unknown:
        raise ProfileError(f"`avoid` lists {', '.join(unknown)}: not an Exercise in the Bank")
    return set(ids)


def accepted_gaps(bank, profile, field="pattern"):
    """The patterns, or mobility `area`s, with no Exercise left at any Place because of `avoid`."""
    avoid = avoided(profile, bank)
    equipment = places(profile).values() if avoid else ()
    fits = [w for w in bank.values() if is_exercise(w) and field in w
            and any(set(needed_equipment(w)) <= tags for tags in equipment)]
    return {w[field] for w in fits} - {w[field] for w in fits if w["id"] not in avoid}


def alternatives_of(w):
    """A Workout's `alternative`, one ID or a list in order of preference."""
    alt = w.get("alternative") or []
    return [alt] if isinstance(alt, str) else alt


def first_alternative(w, bank, profile):
    """The Alternative to offer for a Workout (picking rule 4, bank/README.md): the first on its
    list that the profile can use, or None. It's a swap on the day, so it may be at any one of the
    Places."""
    if profile.get("alternatives") != "on":
        return None
    tiered, equipment = profile.get("tiers") or {}, places(profile).values()
    found = (bank.get(a) for a in alternatives_of(w))
    return next((a for a in found if a and a["sport"] in tiered
                 and any(set(needed_equipment(a)) <= tags for tags in equipment)), None)


def note_event(name, description, date, external_id):
    when = f"{date}T00:00:00"
    return dict(category="NOTE", name=name, description=description,
                start_date_local=when, end_date_local=when, external_id=external_id)


def row_ids(d):
    return d["workouts"] + d["addon"]


def is_exercise(w):
    return w.get("kind") == "exercise"


def is_mobility(w):
    return is_exercise(w) and w.get("pattern") == MOBILITY


class Block(list):
    """A run of consecutive Exercises in a cell, all strength or all mobility (ADR 0004)."""
    @property
    def mobility(self):
        return is_mobility(self[0])


def grouped(ids, bank):
    """A cell's Workouts in order, with each run of consecutive Exercises as one Block.
    Mobility and strength Exercises never share a Block."""
    out = []
    for w in (bank[i] for i in ids):
        if not is_exercise(w):
            out.append(w)
        elif out and isinstance(out[-1], Block) and out[-1].mobility == is_mobility(w):
            out[-1].append(w)
        else:
            out.append(Block([w]))
    return out


def all_mobility(exercises):
    return all(map(is_mobility, exercises))


def rounds_of(exercises, level):
    """A composed block's rounds: strength by the Level, mobility the same at every Level."""
    return MOBILITY_ROUNDS if all_mobility(exercises) else ROUNDS.get(level, ROUNDS["normal"])


def composed_note(exercises, level, title=None):
    """One composed block as a note Workout (ADR 0004)."""
    rounds = rounds_of(exercises, level)
    if all_mobility(exercises):
        title = title or "Mobility"
        how = "moving slowly from one to the next, breathing into each hold"
    else:
        title = title or "Strength"
        how = "resting 60–90 s between rounds"
    lines = [f"- {e['name']} × {e.get('reps') or e.get('hold')}: {e['cue']}" for e in exercises]
    return dict(id="+".join(e["id"] for e in exercises), name=f"{title} ({rounds} rounds)",
                sport=exercises[0]["sport"], delivery="note", equipment=[],
                prose=f"{rounds} rounds, {how}.\n\n" + "\n".join(lines))


def composed(ids, bank, level):
    """A cell's Workouts, with each Block of Exercises composed into one note."""
    return [composed_note(g, level) if isinstance(g, Block) else g for g in grouped(ids, bank)]


def addon_not_exercises(d, bank):
    """The Add-on cell's IDs that aren't Exercises: it holds Exercises only."""
    return [i for i in d["addon"] if not is_exercise(bank[i])]


def has_strength_addon(d, bank):
    """Whether a row's Add-on has a strength Exercise. IDs the Bank lacks don't count."""
    return any(i in bank and is_exercise(bank[i]) and not is_mobility(bank[i]) for i in d["addon"])


def is_training(session, strength_addon):
    """Whether a day is a training day, not a Recovery Day (GLOSSARY.md): its Session isn't
    Recovery, or a strength Add-on follows it. A mobility Add-on changes nothing."""
    return session not in ("Recovery", "") or strength_addon


def training_day(d, bank):
    """`is_training` for a Plan row."""
    return is_training(d["session"], has_strength_addon(d, bank))


def pairing_problem(session, workouts, pairings):
    # A mobility Workout and a mobility block are one Mobility Session, not a pairing.
    sports = [w["sport"] for w in workouts]
    sports = [s for i, s in enumerate(sports) if s != MOBILITY or MOBILITY not in sports[:i]]
    if session == "Test" or len(sports) < 2:
        return None  # a Test row is the test note plus its spin, not a pairing
    if session == "Quality":
        return "nothing can be paired with a Quality Session"
    if "other" in sports:
        return "other activities can't be paired"
    if not any(set(p.split("+")) == set(sports) for p in pairings):
        return (f"{' + '.join(sports)} is not an allowed pairing "
                f"(profile pairings: {', '.join(pairings) or 'none'})")
    return None


def plan_problems(d, bank, level, profile, place):
    """What's wrong with one Plan row at `place`, its (name, Equipment) from day_place:
    PlanWarnings, and errors as plain strings.
    `bank` includes the profile's other activities."""
    place, equipment = place
    problems = []
    if d["session"] not in SESSION_KINDS:
        problems.append(f"unknown Session '{d['session']}'")
    ids = row_ids(d)
    unknown_other = [w for w in ids if w.startswith(OTHER) and w not in bank]
    for w in unknown_other:
        problems.append(f"{w} is not in the profile's other activities")
    missing = [w for w in ids if w not in bank and w not in unknown_other]
    if missing:
        problems.append(f"not in Bank: {', '.join(missing)}")
    if missing or unknown_other:
        return problems
    for w in (bank[i] for i in d["workouts"]):
        if w.get("levels") and level not in w["levels"]:
            problems.append(PlanWarning(f"{w['id']} is for {'/'.join(w['levels'])} weeks only"))
    for w in [bank[i] for i in ids]:
        lacking = [t for t in needed_equipment(w) if t not in equipment]
        if lacking:
            problems.append(PlanWarning(f"{w['id']} needs {', '.join(lacking)} (not at {place})"))
        for pace in PACES:
            if placeholder(pace) in w["prose"] and not profile.get(pace):
                problems.append(PlanWarning(f"{w['id']} needs {pace} in the profile"))
    problems += [PlanWarning(f"{i} is on the profile's avoid list")
                 for i in dict.fromkeys(ids) if i in avoided(profile, bank)]
    problems += composition_problems(d, bank)
    workouts = composed(d["workouts"], bank, level)
    pairing = pairing_problem(d["session"], workouts, profile.get("pairings") or [])
    if pairing:
        problems.append(PlanWarning(pairing))
    if sum(w["delivery"] == "workout" for w in workouts) > 1:
        problems.append("more than one ride Workout")
    if d.get("extend"):
        problems += extension_problems(d, bank, level)
    return problems


def composition_problems(d, bank):
    """Composed strength: block sizes, no repeats, Exercise-only Add-ons (ADR 0004)."""
    problems = []
    groups = grouped(d["workouts"], bank)
    blocks = [g for g in groups if isinstance(g, Block)]
    if len(blocks) != len({b.mobility for b in blocks}):
        problems.append(PlanWarning("a Workout cell has one block of consecutive Exercises, "
                                    "or one of strength and one of mobility"))
    routine = any(not isinstance(g, Block) and g["sport"] == MOBILITY for g in groups)
    for b in blocks:
        if not b.mobility:
            sized = size_problem("a Strength block", len(b), STRENGTH_BLOCK)
        elif routine:  # a whole routine plus a few Exercises: one Mobility Session
            sized = size_problem("a Mobility block after a mobility Workout", len(b), MOBILITY_TOP_UP)
        else:
            sized = size_problem("a Mobility block", len(b), MOBILITY_BLOCK)
        problems += [PlanWarning(sized)] if sized else []
    not_exercises = addon_not_exercises(d, bank)
    if not_exercises:
        problems.append(f"the Add-on holds Exercises only, not {', '.join(not_exercises)}")
    elif d["addon"]:
        sized = size_problem("an Add-on", len(d["addon"]), ADD_ON_BLOCK)
        problems += [PlanWarning(sized)] if sized else []
        problems += addon_problems(d, bank)
    exercise_ids = [i for i in row_ids(d) if is_exercise(bank[i])]
    for i in dict.fromkeys(i for i in exercise_ids if exercise_ids.count(i) > 1):
        problems.append(PlanWarning(f"{i} is in the row twice"))
    return problems


def addon_problems(d, bank):
    """What an Add-on may follow ("One Session a day", docs/planning-rules.md)."""
    problems = []
    if d["session"] == "Quality" and has_strength_addon(d, bank):
        problems.append(PlanWarning("a strength Add-on after a Quality Session"))
    if d["session"] == "Recovery" and not d["workouts"]:
        problems.append(PlanWarning("an Add-on on a full rest day: rest is the whole day"))
    if len({is_mobility(bank[i]) for i in d["addon"]}) > 1:
        problems.append(PlanWarning("an Add-on is all strength or all mobility, not both"))
    return problems


def extension_problems(d, bank, level):
    wid, minutes = d["extend"]
    lo, hi = EXTENSION_MIN
    problems = []
    if level != "push":
        problems.append(PlanWarning(f"{wid} +{minutes}: Extensions are for Push weeks only"))
    ride = bank[wid]["delivery"] == "workout"
    if d["session"] != "Quality" or not ride:
        problem = f"{wid} +{minutes}: only a Quality ride can have an Extension"
        # Anything but a ride has no steps to add the minutes to: the push would drop them.
        problems.append(PlanWarning(problem) if ride else problem)
    if not lo <= minutes <= hi:
        problems.append(PlanWarning(f"{wid} +{minutes}: an Extension is {lo}–{hi} min"))
    return problems


def extended(workout_text, minutes):
    """Insert `minutes` at Endurance before the Cooldown section."""
    block = f"Extension\n- {minutes}m {EXTENSION_PCT}%\n\n"
    if "\nCooldown" not in workout_text:
        return workout_text.rstrip() + "\n\n" + block.rstrip()
    return workout_text.replace("\nCooldown", "\n" + block + "Cooldown", 1)


# ── whole-week checks: warnings, never refusals ──────────────────────────
LADDER_SPORTS = ("ride", "run")  # the sports with Ladders
FEWER_DAYS = {"light": 2, "normal": 1, "push": 0}  # generation rule 1: below days_per_week
QUALITY_MAX = {"light": 1, "normal": 2, "push": 2}  # generation rule 2, docs/planning-rules.md
STRENGTH_PATTERNS = ("squat", "hinge", "push", "pull", "carry", "core")
# Endurance lengths by Level (picking rule 4, bank/README.md): minutes, but metres for swims.
LENGTHS = {"ride": {"light": (50, 60), "normal": (60, 75), "push": (60, 75)},
           "run": {"light": (35, 45), "normal": (45, 60), "push": (45, 70)},
           "swim": {"light": (1500, 2000), "normal": (1800, 2500), "push": (1800, 2500)}}
LONG_RIDE = 75  # minutes: at most one in a Normal week, at least one in a Push week
LONG_RUN = 60   # a Push week's one long run is longer than this, the most a Normal run is


def workout_length(w):
    """An Endurance Workout's length as LENGTHS counts it, or None if its file doesn't say.
    A swim's metres are only in its name ("Easy swim 1500 m")."""
    if w["sport"] == "swim":
        m = re.search(r"\b(\d{4}) m\b", w["name"])
    else:
        m = re.fullmatch(r"(\d+)", str(w["duration_min"]))
    return int(m.group(1)) if m else None


def training_days(profile, level):
    """How many training days a week of this Level has (generation rule 1, docs/planning-rules.md),
    or None if the profile doesn't say."""
    days = str((profile.get("availability") or {}).get("days_per_week") or "")
    return int(days) - FEWER_DAYS[level] if re.fullmatch(r"[0-9]+", days) else None


def training_day_warnings(days, bank, level, profile):
    """Generation rule 1: at least one Recovery Day, and no more training days than the Level has."""
    out, training = [], sum(training_day(d, bank) for d in days)
    # A day with no Session is an unplanned day in a partial week, which may have been a Recovery Day.
    if training == len(days):
        out.append("no Recovery Day: every week has at least one")
    most = training_days(profile, level)
    if most is not None and training > most:
        out.append(f"{training} training days: a {level.capitalize()} week has {most} for this profile")
    return out


def quality_warnings(days, level, profile):
    quality = [d["session"] == "Quality" for d in days]
    # Generation rule 4 and the Adjustment rules (docs/planning-rules.md).
    out = [f"Quality Sessions on consecutive days: {a['day']} and {b['day']}"
           for a, b, both in zip(days, days[1:], map(all, zip(quality, quality[1:]))) if both]
    # Generation rule 2: slots by Level, and only for Primary sports that have Ladders.
    n, most = sum(quality), QUALITY_MAX[level]
    count = f"{n} Quality Session{'' if n == 1 else 's'}"
    if n and not any((profile.get("tiers") or {}).get(s) == "primary" for s in LADDER_SPORTS):
        out.append(f"{count}: this profile has none, because neither ride nor run is Primary")
    elif n > most:
        out.append(f"{count}: a {level.capitalize()} week has at most {most}")
    return out


def endurance_warnings(days, bank, level):
    planned = [(d["day"], bank[i]) for d in days for i in d["workouts"]
               if i in bank and bank[i]["kind"] == "endurance"]
    out, on = [], {}
    for day, w in planned:
        on.setdefault(w["id"], []).append(day)
    # Picking rule 5 (bank/README.md): never the same Endurance Workout twice in a week.
    out += [f"{wid} is planned more than once: {', '.join(at)}" for wid, at in on.items() if len(at) > 1]
    # Picking rule 4: each Level's range.
    lengths = {"ride": [], "run": [], "swim": []}
    for day, w in planned:
        sport, length = w["sport"], workout_length(w)
        if sport not in LENGTHS or length is None:
            continue
        lengths[sport].append(length)
        lo, hi = LENGTHS[sport][level]
        unit = " m" if sport == "swim" else "′"
        if not lo <= length <= hi:
            out.append(f"{day}: {w['id']} is {length}{unit}: "
                       f"{level.capitalize()} {sport}s are {lo}–{hi}{unit}")
    # Picking rule 4: how many long ones. Which day is the long day isn't in the profile's fields.
    long_rides = sum(n >= LONG_RIDE for n in lengths["ride"])
    long_runs = sum(n > LONG_RUN for n in lengths["run"])
    if level == "normal" and long_rides > 1:
        out.append(f"{long_rides} rides of {LONG_RIDE}′: a Normal week has at most one")
    if level == "push" and lengths["ride"] and not long_rides:
        out.append(f"no {LONG_RIDE}′ ride: a Push week has at least one")
    if level == "push" and lengths["run"] and long_runs != 1:
        out.append(f"{long_runs or 'no'} long run{'s' if long_runs > 1 else ''} (over {LONG_RUN}′): "
                   "a Push week has one")
    return out


def strength_warnings(days, bank, profile):
    """Picking rule 6 (bank/README.md), Balance: all the week's strength together covers every
    pattern the profile's `avoid` leaves, except in a week whose only strength is an Add-on or two."""
    def strength(ids):
        return [bank[i] for i in ids if i in bank and bank[i]["sport"] == "strength"]
    sessions = [strength(d["workouts"]) for d in days]
    addons = [a for a in (strength(d["addon"]) for d in days) if a]
    planned = [w for group in sessions + addons for w in group]
    if not planned or (not any(sessions) and len(addons) <= 2):
        return []
    if not all(is_exercise(w) for w in planned):
        return []  # a whole strength Workout has no patterns to check
    covered = {w["pattern"] for w in planned} | accepted_gaps(bank, profile)
    missed = [p for p in STRENGTH_PATTERNS if p not in covered]
    return [f"the week's strength misses {', '.join(missed)}"] if missed else []


def week_warnings(days, bank, level, profile):
    """Checks on the whole week, as sentences. They only warn: `push-week` still goes ahead."""
    level = level if level in QUALITY_MAX else "normal"  # as ROUNDS does
    return (quality_warnings(days, level, profile) + endurance_warnings(days, bank, level)
            + strength_warnings(days, bank, profile) + training_day_warnings(days, bank, level, profile))


def build_events(fm, days, bank, profile):
    """The week's calendar entries, and its plan problems in Plan order: PlanWarnings, and
    errors as plain strings."""
    week, level = fm["week"], fm["level"]
    bank = {**bank, **other_workouts(profile)}
    places(profile)  # a mistake here or in `avoid` is reported whatever the week holds
    avoided(profile, bank)

    def description(w):
        out = w["prose"]
        for pace in PACES:
            out = out.replace(placeholder(pace), profile.get(pace) or placeholder(pace))
        dose = (w.get("dose") or {}).get(level)
        return out + (f"\n\nToday: {dose}" if dose else "")

    def alternative_line(w):
        alt = first_alternative(w, bank, profile)
        return f"\n\nAlternative: {alt['name']}. {description(alt)}" if alt else ""

    def combined(workouts):
        return (" + ".join(w["name"] for w in workouts),
                "\n\n".join(description(w) + alternative_line(w) for w in workouts))

    events, problems = [], []
    if sum(1 for d in days if d.get("extend")) > 1:
        problems.append(PlanWarning("at most one Extension a week"))
    for d in days:
        if not d["session"] and not d["workouts"] and not d["addon"]:
            continue  # unplanned day in a partial week
        try:
            place = day_place(d, profile)
        except PlanError as e:  # an unknown @place
            problems.append(str(e))
            continue
        equipment = place[1]
        problems += [type(p)(f"{d['day']}: {p}") for p in plan_problems(d, bank, level, profile, place)]
        if any(w not in bank for w in row_ids(d)):
            continue
        workouts = composed(d["workouts"], bank, level)
        rides = [w for w in workouts if w["delivery"] == "workout"]
        notes = [w for w in workouts if w["delivery"] != "workout"]
        if rides and notes:  # e.g. Test row: MyWhoosh test note + pushed spin
            events.append(note_event(*combined(notes), d["date"], ext(week, f"{d['day']}-note")))
        if rides:
            ride = rides[0]
            name, text = ride["name"], ride["workout_text"]
            desc = description(ride)
            if d.get("extend") and d["extend"][0] == ride["id"]:
                minutes = d["extend"][1]
                name += f" +{minutes}′"
                text = extended(text, minutes)
                desc += f"\n\nToday: +{minutes} min at Endurance ({EXTENSION_PCT}%) before the cooldown."
            desc += alternative_line(ride)
            desc += "\n\n" + text
            events.append(dict(category="WORKOUT", type="Ride", name=name,
                               indoor=SMART_TRAINER in equipment, description=desc, start_date_local=f"{d['date']}T00:00:00",
                               external_id=ext(week, d["day"])))
        elif workouts:
            events.append(note_event(*combined(workouts), d["date"], ext(week, d["day"])))
        if d["addon"] and not addon_not_exercises(d, bank):
            addon = composed_note([bank[i] for i in d["addon"]], level, "Add-on")
            events.append(note_event(addon["name"], description(addon), d["date"],
                                     ext(week, f"{d['day']}-addon")))
    sunday = days[-1]["date"]
    monday = sunday + dt.timedelta(days=1)
    events.append(note_event("Check-in: plan next week",
                             "Sunday Check-in: review this week, pick next week's Level.",
                             sunday, ext(week, "checkin")))
    events.append(note_event("Check-in needed",
                             "No Week Plan yet for this week. Time for a Check-in.",
                             monday, ext(week_id(monday), "checkin-needed")))
    return events, problems


def errors_and_warnings(problems):
    """What plan_problems or build_events found, as (errors, PlanWarnings)."""
    return ([p for p in problems if not isinstance(p, PlanWarning)],
            [p for p in problems if isinstance(p, PlanWarning)])


def check_week(fm, days, bank, profile):
    """Every check on a week, as (events, errors, warnings). With errors it can't be saved or
    pushed. The warnings are its plan warnings, then those about the week as a whole."""
    events, problems = build_events(fm, days, bank, profile)
    errors, warnings = errors_and_warnings(problems)
    return events, errors, warnings + week_warnings(days, bank, fm["level"], profile)


def all_ext_ids(week, monday):
    """Every external_id push-week may own for a week, with its date."""
    ids = {}
    for i, d in enumerate(DAYS):
        date = monday + dt.timedelta(days=i)
        for suffix in (d, f"{d}-addon", f"{d}-note"):
            ids[ext(week, suffix)] = date
    ids[ext(week, "checkin")] = monday + dt.timedelta(days=6)
    return ids


# ── intervals.icu as data ────────────────────────────────────────────────
def prepare_push(path, from_date=None, allow_warnings=False, today=None):
    """What pushing a Week Record would do, without the network: {week, events, stale, warnings}.
    `stale` are the external IDs to delete. `from_date` leaves earlier days alone.

    PlanProblems if the plan has any. Solo planning and `push-week --allow-warnings` pass
    allow_warnings=True once the person has accepted the warnings, and then only errors are
    refused; with `today`, not those on a day before it, which nobody can change any more: that
    day is left out."""
    fm, days = parse_week(path)
    bank, profile = load_bank(), load_profile()
    if not allow_warnings:
        _, problems = build_events(fm, days, bank, profile)
        if problems:
            raise PlanProblems(problems)
    events, errors, warnings = check_week(fm, days, bank, profile)
    if today:
        over = tuple(f"{d['day']}: " for d in days if d["date"] < today)
        errors = [e for e in errors if not e.startswith(over)] if over else errors
    if errors:
        raise PlanProblems(errors)
    week = fm["week"]
    # The reminder for next week is only for a week that has no Record yet.
    monday = days[0]["date"] + dt.timedelta(days=7)
    planned = Path(path).with_name(f"{week_id(monday)}.md").exists()
    needed = ext(week_id(monday), "checkin-needed")
    events = [e for e in events if not (planned and e["external_id"] == needed)]
    cutoff = dt.date.fromisoformat(str(from_date)) if from_date else None
    if cutoff:
        events = [e for e in events if dt.date.fromisoformat(e["start_date_local"][:10]) >= cutoff]
    keep = {e["external_id"] for e in events}
    stale = [x for x, date in all_ext_ids(week, days[0]["date"]).items()
             if x not in keep and (cutoff is None or date >= cutoff)]
    stale += [ext(week, "checkin-needed")] + [needed] * planned
    return dict(week=week, events=events, stale=stale, warnings=warnings)


def send_push(push):
    """Send what prepare_push returned: {pushed: how many events, push_errors: sentences}."""
    call("PUT", "/events/bulk-delete", [{"external_id": x} for x in push["stale"]])
    res = call("POST", "/events/bulk", push["events"], upsert="true") or []
    return dict(pushed=len(res), push_errors=[f"{e.get('name')}: {e['push_errors']}"
                                              for e in res if e.get("push_errors")])


def rides(oldest, newest):
    """intervals.icu activities between two dates, oldest first."""
    return sorted(call("GET", "/activities", oldest=oldest, newest=newest) or [],
                  key=lambda a: a["start_date_local"])


def fitness(oldest, newest):
    """intervals.icu wellness rows between two dates: {id: date, ctl, atl, rampRate, ...}."""
    return call("GET", "/wellness", oldest=oldest, newest=newest) or []


# ── commands ─────────────────────────────────────────────────────────────
def refusal(problems):
    """Why push-week refused: the errors, then the warnings --allow-warnings would let through."""
    errors, warnings = errors_and_warnings(problems)
    groups = (("Plan problems:", errors),
              ("Plan warnings (fix them, or add --allow-warnings once the athlete has said yes to them):",
               warnings))
    return "\n".join("\n  ".join([title, *found]) for title, found in groups if found)


def cmd_push_week(path, from_date=None, dry_run=False, allow_warnings=False):
    try:
        push = prepare_push(path, from_date, allow_warnings)
    except PlanProblems as e:
        sys.exit(refusal(e.problems))
    events, stale = push["events"], push["stale"]
    if push["warnings"]:
        print("Week warnings (they don't stop the push):\n  " + "\n  ".join(push["warnings"]))
    for e in events:
        print(f"  {e['start_date_local'][:10]}  {e['category']:<7} {e['name']}")
    if dry_run:
        print(f"dry run: {len(events)} to upsert, up to {len(stale)} stale IDs to delete")
        return
    sent = send_push(push)
    print(f"pushed {sent['pushed']} events for {push['week']}")
    if sent["push_errors"]:
        print("push errors:\n  " + "\n  ".join(sent["push_errors"]))


def cmd_check_bank():
    bank = load_bank()
    mine = sorted(i for i, w in bank.items() if w["origin"] == "personal")
    print(f"Workout Bank OK: {len(bank) - len(mine)} Core, {len(mine)} Personal"
          + (f" ({', '.join(mine)})" if mine else ""))


def cmd_clear_week(week):
    y, w = week.split("-W")
    monday = dt.date.fromisocalendar(int(y), int(w), 1)
    ids = list(all_ext_ids(week, monday))
    ids.append(ext(week_id(monday + dt.timedelta(days=7)), "checkin-needed"))
    call("PUT", "/events/bulk-delete", [{"external_id": x} for x in ids])
    print(f"cleared {week}")


def cmd_events(oldest, newest):
    for e in call("GET", "/events", oldest=oldest, newest=newest):
        print(f"{e['start_date_local'][:10]}  {e['category']:<7} {e.get('external_id') or '-':<26} "
              f"{e['name']}" + (f"  [push errors: {e['push_errors']}]" if e.get("push_errors") else ""))


def cmd_rides(oldest, newest):
    acts = rides(oldest, newest)
    for a in acts:
        mins = round((a.get("moving_time") or 0) / 60)
        print(f"{a['start_date_local'][:10]}  {a.get('type', ''):<12} {mins:>3} min  "
              f"load {a.get('icu_training_load') or '-':>4}  IF {a.get('icu_intensity') or '-'}  "
              f"HR {a.get('average_heartrate') or '-'}  compliance {a.get('compliance') or '-'}  "
              f"{a.get('name', '')}")
    if not acts:
        print("no activities")


def cmd_fitness(oldest, newest):
    for w in fitness(oldest, newest):
        ctl, atl = w.get("ctl"), w.get("atl")
        form = round(ctl - atl, 1) if ctl is not None and atl is not None else "-"
        print(f"{w['id']}  fitness {ctl if ctl is not None else '-':>5}  fatigue {atl if atl is not None else '-':>5}  "
              f"form {form:>5}  ramp {w.get('rampRate', '-')}")


def cmd_whoami():
    if not ATHLETE:
        sys.exit("INTERVALS_ATHLETE_ID isn't set in .env")
    me = call("GET", "", None, "0")
    print(f"authenticated as {me.get('name') or '?'} ({me['id']})")
    if me["id"] != ATHLETE:
        sys.exit(f"API says your athlete ID is {me['id']}, not {ATHLETE} as in .env")


TEST_RIDE = "- 10m 55%\n\n3x\n- 2m 75%\n- 2m 55%\n\n- 5m 50%"


def cmd_test_ride(date):
    when = f"{dt.date.fromisoformat(date)}T00:00:00"
    ev = call("POST", "/events", dict(category="WORKOUT", type="Ride", name="Setup test (delete me)",
                                      start_date_local=when, description=TEST_RIDE))
    print(ev["id"])


def cmd_delete_event(event_id):
    call("DELETE", f"/events/{event_id}")
    print(f"deleted event {event_id}")


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    cmd, args = argv[1], argv[2:]
    flags = {a for a in args if a in ("--dry-run", "--allow-warnings")}
    from_date = None
    if "--from" in args:
        from_date = args[args.index("--from") + 1]
        args = [a for i, a in enumerate(args) if a != "--from" and (i == 0 or args[i - 1] != "--from")]
    args = [a for a in args if a not in flags]
    commands = {
        "push-week": lambda path: cmd_push_week(path, from_date, "--dry-run" in flags,
                                                "--allow-warnings" in flags),
        "check-bank": cmd_check_bank,
        "clear-week": cmd_clear_week,
        "events": cmd_events,
        "rides": cmd_rides,
        "fitness": cmd_fitness,
        "whoami": cmd_whoami,
        "test-ride": cmd_test_ride,
        "delete-event": cmd_delete_event,
    }
    if cmd not in commands:
        sys.exit(__doc__)
    try:
        inspect.signature(commands[cmd]).bind(*args)
    except TypeError:
        sys.exit(__doc__)
    try:
        commands[cmd](*args)
    except ApiError as e:
        sys.exit(str(e))
    except ProfileError as e:
        sys.exit(f"Athlete Profile problem: {e}")
    except BankError as e:
        sys.exit(f"Workout Bank problem: {e}")
    except PlanError as e:
        sys.exit(f"Week Record problem: {e}")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # a Windows pipe defaults to cp1252: ′ → × break it
        stream.reconfigure(encoding="utf-8")
    main(sys.argv)
