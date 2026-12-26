"""Writing the Athlete Profile (docs/athlete-profile.md) for the solo page's Setup.

  open_profile()                          the file's text, version, fields, templates and notes
  edited(text, fields, cells, notes)      the text with only those things changed
  new_text(fields, templates, notes)      a whole new profile
  save(version, text)                     check, write in one step, and commit

An edit changes the lines it's about and no others: comments, unknown fields, the reasoning under
the templates and any other section stay as they were. Reading is icu.py's and planner.py's.
"""
import re

import icu
import planner

# The fields in the order of docs/athlete-profile.md, for one that's added to a file.
ORDER = ("tiers", "other", "places", "avoid", "experience", "availability", "easy_run_pace",
         "threshold_run_pace", "pairings", "alternatives", "ftp", "lthr", "max_hr", "setup")
LEVELS = tuple(icu.ROUNDS)
PLAIN = re.compile(r"(other:)?[\w.+-]+( @\S+)?")  # a value that needs no quotes


class ProfileChanged(icu.PlanError):
    """The profile isn't the version that was opened, or there is one now."""


def profile_path():
    return icu.athlete_dir() / "profile.md"


def open_profile():
    """The profile as it is now, or None when there isn't one."""
    path = profile_path()
    if not path.exists():
        return None
    version = planner.file_version(path)  # first, so a change while reading is noticed at the save
    text = planner.read_version(path, version)
    read = planner.read_profile(text.replace("\r\n", "\n"))
    templates, notes = read.pop("templates"), read.pop("notes")
    return dict(text=text, version=version, fields=read, templates=templates, notes=notes)


# ── the frontmatter ──────────────────────────────────────────────────────
def scalar(value, quote=False):
    value = str(value)
    return value if PLAIN.fullmatch(value) and not quote else '"' + value.replace('"', '\\"') + '"'


def inline(value):
    """A value on one line: a scalar, a list, or an `other` activity."""
    if isinstance(value, list):
        return f"[{', '.join(map(inline, value))}]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {scalar(v, k == 'name') if isinstance(v, str) else inline(v)}"
                               for k, v in value.items()) + "}"
    return scalar(value)


def rendered(key, value, indent=0):
    """A field's lines, without line ends."""
    pad = " " * indent
    if value and isinstance(value, dict):
        return [f"{pad}{key}:"] + [l for k, v in value.items() for l in rendered(k, v, indent + 2)]
    if value and isinstance(value, list) and isinstance(value[0], dict):
        return [f"{pad}{key}:"] + [f"{pad}  - {inline(v)}" for v in value]
    return [f"{pad}{key}: {inline(value)}"]


def indent_of(line):
    return len(line) - len(line.lstrip(" "))


def segments(lines):
    """([(key, the comments and blank lines above it, its own lines)], what's left after the last)."""
    out, loose = [], []
    depth = next((indent_of(l) for l in lines if l.strip() and not l.lstrip().startswith("#")), 0)
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            loose.append(line)
        elif indent_of(line) <= depth:
            out.append((line.partition(":")[0].strip(), loose, [line]))
            loose = []
        else:
            out[-1][2].extend(loose + [line])
            loose = []
    return out, loose


def same(a, b):
    """Equal, and in the same order: the first Place is the default."""
    return a == b and (not isinstance(a, dict) or list(a) == list(b))


def edit_lines(lines, old, new, nl, depth=0):
    """The lines of one map with `old` in it, changed to hold `new`."""
    segs, tail = segments(lines)
    known = {key: (above, own) for key, above, own in segs}
    kept = [k for k in old if k in new]
    # The order in the file stays, unless the order itself was changed (the first Place is the default).
    order = [k for k in known] if kept == [k for k in new if k in old] else \
        [k for k in new if k in known] + [k for k in known if k not in new]
    for key in (k for k in new if k not in known):
        before = [k for k in order if k in ORDER and ORDER.index(k) < ORDER.index(key)] if key in ORDER and not depth else []
        order.insert(order.index(before[-1]) + 1 if before else len(order), key)
    out = []
    for key in order:
        above, own = known.get(key, ([], []))
        out += above
        if key not in new:
            continue
        if key in old and own and same(old[key], new[key]):
            out += own
        else:
            out += edit_field(key, own, old.get(key), new[key], nl, depth)
    return out + tail


def edit_field(key, own, old, new, nl, depth):
    if len(own) > 1 and old and new and isinstance(old, dict) and isinstance(new, dict):
        return own[:1] + edit_lines(own[1:], old, new, nl, indent_of(own[1]))
    if len(own) > 1 and old and new and isinstance(old, list) and isinstance(new, list):
        lines = {inline(item): line for item, line in zip(old, own[1:])}
        pad = " " * indent_of(own[1])
        return own[:1] + [lines.get(inline(item)) or f"{pad}- {inline(item)}{nl}" for item in new]
    return [l + nl for l in rendered(key, new, depth)]


# ── the whole file ───────────────────────────────────────────────────────
def edited(text, fields=None, cells=None, notes=None):
    """The profile's text with only these changed: `fields` {name: value, None to take it out},
    `cells` {level: {day: template cell}}, and `notes`, the whole Notes section."""
    nl = planner.newline(text)
    head = re.match(r"(---\r?\n)(.*?)(?=^---\r?\n)", text, re.S | re.M)
    if not head:
        raise icu.ProfileError("it doesn't start with a block between two lines of ---")
    lines = head[2].splitlines(keepends=True)
    old = icu.parse_block([l.rstrip("\r\n") for l in lines])[0]
    new = {**old, **(fields or {})}
    new = {k: v for k, v in new.items() if v is not None}
    text = head[1] + "".join(edit_lines(lines, old, new, nl)) + text[head.end():]
    if cells:
        text = edit_cells(text, cells)
    if notes is not None:
        # A line starting with ## would read as the start of another section.
        notes = re.sub(r"^(?=## )", r"\\", notes.strip(), flags=re.M)
        text = planner.put_section(text, "Notes", notes.splitlines())
    return text


def edit_cells(text, cells):
    _, start, end = planner.find_section(text, "Week Templates")
    lines = text[start:end].split("\n")
    table = [n for n, l in enumerate(lines) if l.startswith("|")]
    levels = [h.strip().lower() for h in lines[table[0]].split("|")]
    for n in table[2:]:
        parts = lines[n].split("|")
        for level, days in cells.items():
            value = days.get(parts[1].strip())
            at = levels.index(level)
            if value is not None and parts[at].strip() != value:
                parts[at] = f" {value} ".ljust(len(parts[at])) if parts[at].endswith("  ") else f" {value} "
        lines[n] = "|".join(parts)
    return text[:start] + "\n".join(lines) + text[end:]


def new_text(fields, templates, notes=""):
    fields = [l for k in sorted(fields, key=ORDER.index) for l in rendered(k, fields[k])]
    rows = ["| Day | Light | Normal | Push |", "|-----|-------|--------|------|"] + [
        f"| {day} | " + " | ".join(templates[level][day] for level in LEVELS) + " |" for day in icu.DAYS]
    text = "\n".join(["---", *fields, "---", "", "# Athlete Profile", "",
                      "Made on the Setup page. The format is in `docs/athlete-profile.md`.", "",
                      "## Week Templates", "", *rows, "", "## Notes", ""])
    return edited(text, notes=notes) if notes.strip() else text


def check(path, expect=None):
    """The Check-in must be able to read what's about to be saved, and read what was meant."""
    profile = planner.read_profile(path.read_text(encoding="utf-8"))
    if expect is not None and {k: v for k, v in profile.items() if k != "notes"} != expect:
        raise icu.PlanError("The profile wouldn't read back the same, so it isn't saved.")
    icu.places(profile)
    for level in LEVELS:
        planner.template_cells(profile, level)


def save(version, text, expect=None, message="Setup: profile"):
    """Write the profile, and commit it if the athlete folder is a git repo. `version` is
    open_profile's, or None for a new one. `expect` is what it should read back as: the fields,
    plus `templates`. Returns why it wasn't committed, or None."""
    path = profile_path()
    try:
        with planner.SAVING:
            planner.write_all([(path, version, text, lambda new: check(new, expect))])
            return planner.saved([path], message)["note"]
    except (planner.RecordChanged, planner.RecordExists):
        raise ProfileChanged("Your profile was changed somewhere else after you opened it here. "
                             "Nothing was saved.") from None
