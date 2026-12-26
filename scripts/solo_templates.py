"""Week Templates on the solo page's Setup: what can go on a day, and what doesn't fit the profile
any more. It follows the generation rules in docs/planning-rules.md, which it must agree with
(ADR 0006), and changes nothing: the person fixes a day by choosing something else for it.

  problems(profile, bank)               what doesn't fit, as {level, day, text, fatal}
  options(profile, bank, level, day)    what can go on a day, as {value, label, group}
  gaps(profile, bank)                   what the Bank can't serve at all, in plain words

`profile` is like planner.read_profile gives it, and `bank` like icu.load_bank does.
"""
import icu
import planner
from solo_week import DAY_NAMES, EQUIPMENT, PATTERNS, listed

LEVELS = tuple(icu.ROUNDS)
FEWER = {"light": 2, "normal": 1, "push": 0}  # generation rule 1: training days below days_per_week
SPORTS = ("ride", "run", "swim")
ACTIVITIES = {"ride": "Riding", "run": "Running", "swim": "Swimming", "strength": "Strength",
              "mobility": "Mobility work", "walk": "Walking"}
NOUNS = {"ride": "ride", "run": "run", "swim": "swim", "strength": "strength", "mobility": "mobility", "walk": "walk"}
GROUPS = {"Recovery": "Recovery Day", "Quality": "Hard", "Endurance": "Easy", "Strength": "Strength", "Other": "Your own"}


def tiers(profile):
    return profile.get("tiers") or {}


def others(profile):
    return {icu.OTHER + o["id"]: o for o in profile.get("other") or []}


def fixed_days(profile):
    return (profile.get("availability") or {}).get("fixed") or {}


def training_days(profile, level):
    return int(profile["availability"]["days_per_week"]) - FEWER[level]


# ── what the Bank can fill, by Place ─────────────────────────────────────
def usable(profile, bank, tags, sport, kind):
    avoid = set(profile.get("avoid") or [])
    return [w for w in bank.values() if w["sport"] == sport and w["kind"] == kind and w["id"] not in avoid
            and set(icu.needed_equipment(w)) <= tags]


def fillable(profile, bank, place, activity, kind):
    """Whether the Bank has something for an activity at a Place. A missing pace doesn't count:
    that's for the person to fill in, not a day to change."""
    tags = icu.places(profile)[place]
    if activity == planner.REST or activity.startswith(icu.OTHER):
        return True
    if activity == "strength":
        least = icu.ADD_ON_BLOCK if kind == "Add-on" else icu.STRENGTH_BLOCK
        return len(usable(profile, bank, tags, activity, "exercise")) >= least[0]
    if activity == icu.MOBILITY:
        return bool(usable(profile, bank, tags, activity, "mobility")) \
            or len(usable(profile, bank, tags, activity, "exercise")) >= icu.MOBILITY_BLOCK[0]
    return bool(usable(profile, bank, tags, activity, {"walk": "recovery"}.get(
        activity, "quality" if kind == "Quality" else "endurance")))


# ── cells ────────────────────────────────────────────────────────────────
def cell_text(kind, options, alt=None, addon=False, place=None):
    return (f"{kind}: " + " or ".join(", ".join(o) for o in options) + (f" (alt: {alt})" if alt else "")
            + (" + Add-on" if addon else "") + (f" @{place}" if place else ""))


def activity_label(a, profile):
    return others(profile).get(a, {}).get("name") or NOUNS.get(a, a.replace(icu.OTHER, ""))


def label(cell, profile):
    """A cell in plain words."""
    kind = cell["kind"]
    names = [", then ".join(activity_label(a, profile) for a in o) for o in cell["options"]]
    if kind in ("Quality", "Endurance"):
        names = [f"{'hard' if kind == 'Quality' else 'easy'} {n}" for n in names]
    out = " or ".join(names) + (f" (or a {NOUNS.get(cell['alt'], cell['alt'])})" if cell["alt"] else "") \
        + (", then a few strength exercises" if cell["addon"] else "") + (f", at {cell['place']}" if cell["place"] else "")
    return out[:1].upper() + out[1:]


def text_label(text, profile):
    try:
        return label(planner.parse_cell(text), profile)
    except icu.ProfileError:
        return text or "Nothing yet"


def follows(cell, value, default):
    """Whether a cell is what `availability.fixed` says of its day (generation rule 5)."""
    what, _, place = value.partition(" @")
    if what in ("rest", "recovery"):
        return cell["kind"] == "Recovery" and (what == "recovery" or cell["options"] == [[planner.REST]])
    return all(what in o for o in cell["options"]) and (cell["place"] or default) == (place.strip() or default)


def cell_problems(cell, profile, bank, day):
    """Why one cell doesn't fit the profile: sentences."""
    known, tiered, mine = icu.places(profile), tiers(profile), others(profile)
    default, kind, out = next(iter(known)), cell["kind"], []
    fixed = fixed_days(profile).get(day)
    if fixed and not follows(cell, fixed, default):
        out.append(f"you said {DAY_NAMES[day]} is always {fixed_label(fixed, profile)}")
    if cell["place"] and cell["place"] not in known:
        return out + [f"there's no {cell['place']} in your list of places"]
    for a in dict.fromkeys(a for o in cell["options"] for a in o):
        if a.startswith(icu.OTHER):
            wants = "recovery" if kind == "Recovery" else "training"
            if a not in mine:
                out.append(f"{activity_label(a, profile)} isn't in your own activities any more")
            elif mine[a].get("counts_as") != wants:
                out.append(f"{mine[a]['name']} counts as {mine[a].get('counts_as')} now")
        elif a != planner.REST and a not in tiered:
            out.append(f"{ACTIVITIES[a].lower()} isn't something you do any more")
        elif kind == "Quality" and a not in planner.ladder_sports(profile):
            out.append(f"hard {NOUNS[a]}s are only for a sport you do most")
        elif not fillable(profile, bank, cell["place"] or default, a, kind):
            out.append(f"no {NOUNS[a]} fits the equipment {at(cell['place'] or default)}")
    pairings = [set(p.split("+")) for p in profile.get("pairings") or []]
    for o in cell["options"]:
        if len(o) > 1 and set(o) not in pairings:
            out.append(f"you don't put {listed(activity_label(a, profile) for a in o)} on one day any more")
        if kind == "Strength" and "strength" not in o:
            out.append("a strength day needs strength in it")
    if cell["alt"] and cell["alt"] not in tiered:
        out.append(f"{ACTIVITIES.get(cell['alt'], cell['alt']).lower()} isn't something you do any more")
    if cell["addon"]:
        if kind != "Endurance":
            out.append("strength exercises can only follow an easy ride, run or swim")
        elif "strength" not in tiered:
            out.append("strength isn't something you do any more")
        elif not fillable(profile, bank, cell["place"] or default, "strength", "Add-on"):
            out.append(f"no strength exercises fit the equipment {at(cell['place'] or default)}")
    return out


def at(place):
    return "at " + place


# ── the rules ────────────────────────────────────────────────────────────
def problems(profile, bank):
    """What doesn't follow the generation rules. `day` is None for the week as a whole. `fatal`:
    the Check-in couldn't read it, so it can't be saved. The rest is the person's to decide."""
    out = []
    for level in LEVELS:
        cells = {}
        for day, text in profile["templates"][level].items():
            try:
                cells[day] = planner.parse_cell(text)
            except icu.ProfileError:
                out.append(dict(level=level, day=day, text=f"“{text}” can't be read. Choose something else." if text else "This day is empty. Choose something.", fatal=True))
                continue
            why = cell_problems(cells[day], profile, bank, day)
            if why:
                place = cells[day]["place"]
                out.append(dict(level=level, day=day, fatal=bool(place) and place not in icu.places(profile),
                                text=f"This doesn't match any more: {'; '.join(why)}."))
        out += [dict(level=level, day=None, text=t, fatal=False) for t in week_problems(cells, profile, level)]
    return out


def days_text(n):
    return f"{n} day{'' if n == 1 else 's'}"


def week_problems(cells, profile, level):
    name, out = level.capitalize(), []
    training = [d for d, c in cells.items() if c["kind"] != "Recovery"]
    want = training_days(profile, level)
    if len(training) != want:
        out.append(f"{name} has {len(training)} training day{'' if len(training) == 1 else 's'}, and {want} would fit "
                   "the days you can train.")
    return out + quality_problems(cells, profile, level) + tier_problems(cells, profile, level, want)


def quality_problems(cells, profile, level):
    """Generation rules 2 and 4."""
    name, out, ladders = level.capitalize(), [], planner.ladder_sports(profile)
    hard = [d for d, c in cells.items() if c["kind"] == "Quality"]
    most = icu.QUALITY_MAX[level] if ladders else 0
    count = f"{name} has {len(hard)} hard day{'' if len(hard) == 1 else 's'}"
    if len(hard) > most:
        out.append(f"{count}, and the most is {most}.")
    elif level != "light" and len(hard) < most:
        out.append(f"{count}, and the usual number is {most}.")
    elif level != "light" and len(ladders) == 2:
        # The sports a day could be: one each, in either order.
        sports = [{a for o in cells[d]["options"] for a in o} for d in hard]
        if not any(a in x and b in y for a, b in (ladders, ladders[::-1]) for x, y in [sports]):
            out.append(f"{name} works best with one hard {ladders[0]} and one hard {ladders[1]}.")
    for a, b in zip(icu.DAYS, icu.DAYS[1:]):
        if a in hard and b in hard:
            out.append(f"{DAY_NAMES[a]} and {DAY_NAMES[b]} are hard days in a row. "
                       "An easier day between them lets your legs recover.")
    return out


def tier_problems(cells, profile, level, training):
    """Generation rule 3. A day that offers a choice counts for the least and not for the most."""
    name, out, tiered = level.capitalize(), [], tiers(profile)
    main = [a for a, t in tiered.items() if t == "primary" and a in SPORTS + ("strength",)]
    room = min(2, training // len(main)) if main else 2
    for a, tier in tiered.items():
        if a not in ACTIVITIES:
            continue
        could = sum(any(a in o for o in c["options"]) or (a == "strength" and c["addon"]) for c in cells.values())
        does = sum(all(a in o for o in c["options"]) or (a == "strength" and c["addon"]) for c in cells.values())
        offered = any(c["alt"] == a for c in cells.values())
        if tier == "primary" and could < (room if a in main else 2):
            out.append(f"{ACTIVITIES[a]} is on {days_text(could)} in {name}. What you do most should be on at least "
                       f"{room if a in main else 2}.")
        elif tier == "secondary" and not could and not offered:
            out.append(f"{ACTIVITIES[a]} isn't anywhere in {name}. Once or twice a week would fit.")
        elif tier == "secondary" and does > 2 or tier == "occasional" and does > 1:
            out.append(f"{ACTIVITIES[a]} is on {days_text(does)} in {name}. For how much you want of it, "
                       f"{'2 is' if tier == 'secondary' else '1 is'} the most.")
    return out


# ── what can go on a day ─────────────────────────────────────────────────
def options(profile, bank, level, day):
    """The cells that fit the profile on this day, in the order the page lists them."""
    known, tiered = list(icu.places(profile)), tiers(profile)
    found, there = [], fixed_days(profile).get(day, "").partition(" @")[2]

    def add(kind, choices, sites=None, **more):
        for site in [there or known[0]] if sites is None else sites:
            found.append(dict(dict(kind=kind, options=choices, alt=None, addon=False,
                                   place=None if site == known[0] else site), **more))

    def sites(activity, kind):
        """Where it can be done. Only strength is worth a choice: the rest is the same anywhere."""
        fits = [p for p in known if fillable(profile, bank, p, activity, kind)]
        return fits if activity == "strength" or there else fits[:1]
    pairs = [p.split("+") for p in profile.get("pairings") or []]
    easy = [a for a in (icu.MOBILITY, "walk") if a in tiered]
    add("Recovery", [[planner.REST]])
    for a in easy:
        add("Recovery", [[a]], sites(a, "Recovery"))
    if len(easy) == 2:
        add("Recovery", [[easy[0]], [easy[1]]], sites(easy[0], "Recovery"))
    for p in pairs:
        if "strength" not in p:
            add("Recovery", [p], sites(p[0], "Recovery"))
    for i, o in others(profile).items():
        add("Recovery" if o.get("counts_as") == "recovery" else "Other", [[i]])
    ladders = planner.ladder_sports(profile)
    for s in ladders:
        add("Quality", [[s]], sites(s, "Quality"))
    if level == "light" and len(ladders) == 2:
        add("Quality", [[s] for s in ladders], sites(ladders[0], "Quality"))
    for s in (s for s in SPORTS if s in tiered):
        swaps = [a for a in SPORTS if a in tiered and a != s] if profile.get("alternatives") == "on" else []
        for alt in swaps + [None]:  # without one the Check-in picks the Alternative
            for addon in (False, True) if "strength" in tiered else (False,):
                add("Endurance", [[s]], sites(s, "Endurance"), alt=alt, addon=addon)
    if "strength" in tiered:
        add("Strength", [["strength"]], sites("strength", "Strength"))
        for p in pairs:
            if "strength" in p:
                add("Strength", [sorted(p, key="strength".__eq__)], sites("strength", "Strength"))
    # Two easy sports take turns on a day in a Light week (examples/profile.md).
    if level == "light" and {"ride", "run"} <= set(tiered):
        add("Endurance", [["run"], ["ride"]], sites("run", "Endurance"))
    return [dict(value=cell_text(**c), label=label(c, profile), group=GROUPS[c["kind"]])
            for c in found if not cell_problems(c, profile, bank, day)]


def fixed_label(value, profile):
    what, _, place = value.partition(" @")
    return {"rest": "rest", "recovery": "a Recovery Day"}.get(what, activity_label(what, profile)) + (f" at {place}" if place else "")


def fixed_options(profile, bank):
    """The values `availability.fixed` can have, with what they're called."""
    known = list(icu.places(profile))
    out = ["rest", "recovery"]
    for a in tiers(profile):
        kind = {"strength": "Strength", "walk": "Recovery", icu.MOBILITY: "Recovery"}.get(a, "Endurance")
        fits = [p for p in known if a in ACTIVITIES and fillable(profile, bank, p, a, kind)]
        out += [a if p == known[0] else f"{a} @{p}" for p in (fits if a == "strength" else fits[:1])]
    out += list(others(profile))
    names = [fixed_label(v, profile) for v in out]
    return [dict(value=v, label=n[:1].upper() + n[1:]) for v, n in zip(out, names)]


# ── what's missing from the Bank ─────────────────────────────────────────
def gaps(profile, bank):
    """What the Bank can't serve at any Place, one sentence each. A pattern or area that only
    `avoid` empties is accepted, and isn't one (docs/athlete-profile.md)."""
    places, tiered, out = icu.places(profile).values(), tiers(profile), []
    plain = {**profile, "avoid": []}

    def fits(sport, kind, avoid=False):
        return [w for tags in places for w in usable(profile if avoid else plain, bank, tags, sport, kind)]
    for s in (s for s in SPORTS if s in tiered):
        if not fits(s, "endurance"):
            needs = {t for w in bank.values() if w["sport"] == s and w["kind"] == "endurance" for t in icu.needed_equipment(w)}
            out.append(f"{ACTIVITIES[s]} can't be planned: every {s} needs {listed(EQUIPMENT[t] for t in sorted(needs))}.")
        elif tiered[s] == "primary" and s not in planner.LADDERS:
            out.append(f"There are no hard {s}s yet, so {ACTIVITIES[s].lower()} is always easy.")
    if "strength" in tiered:
        have = {w["pattern"] for w in fits("strength", "exercise")}
        out += ["No {} exercise fits your equipment ({}).".format(*PATTERNS[p]) for p in icu.STRENGTH_PATTERNS if p not in have]
    if icu.MOBILITY in tiered and not fits(icu.MOBILITY, "mobility"):
        have = {w.get("area") for w in fits(icu.MOBILITY, "exercise")}
        out += [f"No mobility exercise for the {a} fits your equipment." for a in icu.AREAS if a not in have]
    return out
