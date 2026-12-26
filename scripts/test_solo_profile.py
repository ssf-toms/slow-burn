"""Tests for writing the Athlete Profile (solo_profile.py). Run with:
python3 -m unittest discover -s scripts (on Windows: py -m unittest discover -s scripts)"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import planner  # noqa: E402
import solo_profile  # noqa: E402
from test_icu import athlete_dir, example_profile  # noqa: E402

HAND_MADE = '''---
# mine, by hand
tiers:
  ride: primary   
  # the walk is for the dog
  walk: occasional
  strength: secondary
other:
  - {id: yoga, name: "Yoga, slow", minutes: 45, counts_as: recovery, teacher: Ada}
  - {id: judo, name: "Judo", minutes: 60, counts_as: training}
places:
  home: [bodyweight, trampoline]
  gym: [pool]
experience: some
availability:
  days_per_week: 5
  season: winter
  fixed:
    Mon: rest

favourite_colour: "green: dark"
ftp: 200
setup:
  sync_verified: yes
  strava_connected: yes
---

# Athlete Profile

Something of my own.

## Week Templates

Before the table.

| Day | Light | Normal | Push |
|-----|-------|--------|------|
| Mon | Recovery: rest | Recovery: rest | Recovery: rest |
| Tue | Quality: ride | Quality: ride | Quality: ride |
| Wed | Recovery: walk | Recovery: rest | Strength: strength |
| Thu | Recovery: rest | Quality: ride | Quality: ride |
| Fri | Recovery: rest | Recovery: walk | Recovery: walk |
| Sat | Endurance: ride | Endurance: ride | Endurance: ride |
| Sun | Strength: strength | Strength: strength | Strength: strength |

How the rules were applied:
- **Mine:** because I say so.

## Notes

- My knee.

## Something else

Kept.
'''


def changed_lines(old, new):
    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    return [l for l in a if l not in b], [l for l in b if l not in a]


class Editing(unittest.TestCase):
    def edit(self, text=HAND_MADE, **changes):
        return solo_profile.edited(text, **changes)

    def fields(self, text):
        return icu.split_frontmatter(text)[0]

    def test_no_change_gives_the_same_text(self):
        same = self.fields(HAND_MADE)
        self.assertEqual(self.edit(fields=same), HAND_MADE)
        self.assertEqual(self.edit(), HAND_MADE)

    def test_one_field_changes_one_line(self):
        self.assertEqual(changed_lines(HAND_MADE, self.edit(fields={"ftp": "210"})), (["ftp: 200\n"], ["ftp: 210\n"]))

    def test_a_change_inside_a_field_leaves_the_rest_of_it(self):
        old = self.fields(HAND_MADE)
        new = self.edit(fields={"tiers": {**old["tiers"], "strength": "primary"},
                                "availability": {**old["availability"], "fixed": {"Mon": "rest", "Tue": "strength @gym"}}})
        self.assertEqual(changed_lines(HAND_MADE, new),
                         (["  strength: secondary\n"], ["  strength: primary\n", "    Tue: strength @gym\n"]))

    def test_an_activity_changes_without_touching_the_others(self):
        yoga, judo = self.fields(HAND_MADE)["other"]
        new = self.edit(fields={"other": [yoga, {**judo, "minutes": "75"}]})
        self.assertEqual(changed_lines(HAND_MADE, new)[1],
                         ['  - {id: judo, name: "Judo", minutes: 75, counts_as: training}\n'])
        self.assertEqual(self.fields(self.edit(fields={"other": []}))["other"], [])

    def test_a_field_can_go_and_another_come_in_its_usual_place(self):
        new = self.edit(fields={"ftp": None, "easy_run_pace": "5:20–5:40/km"})
        self.assertEqual(changed_lines(HAND_MADE, new), (["ftp: 200\n"], ['easy_run_pace: "5:20–5:40/km"\n']))
        keys = list(self.fields(new))
        self.assertLess(keys.index("availability"), keys.index("easy_run_pace"))
        self.assertLess(keys.index("easy_run_pace"), keys.index("setup"))

    def test_a_removed_line_leaves_the_comment_above_it(self):
        new = self.edit(fields={"tiers": {"ride": "primary", "strength": "secondary"}})
        self.assertEqual(changed_lines(HAND_MADE, new), (["  walk: occasional\n"], []))

    def test_another_first_place_becomes_the_default(self):
        new = self.edit(fields={"places": {"gym": ["pool"], "home": ["bodyweight", "trampoline"]}})
        self.assertEqual(list(icu.places(self.fields(new))), ["gym", "home"])
        self.assertEqual(changed_lines(HAND_MADE, new), ([], []))

    def test_emptied_and_refilled_maps_read_back(self):
        empty = self.edit(fields={"availability": {"days_per_week": "5", "season": "winter", "fixed": {}}})
        self.assertEqual(self.fields(empty)["availability"]["fixed"], {})
        full = self.edit(empty, fields={"availability": {"days_per_week": "5", "season": "winter",
                                                         "fixed": {"Tue": "other:judo"}}})
        self.assertEqual(self.fields(full)["availability"]["fixed"], {"Tue": "other:judo"})

    def test_a_template_day_changes_one_cell(self):
        new = self.edit(cells={"normal": {"Wed": "Recovery: walk"}})
        self.assertEqual(changed_lines(HAND_MADE, new),
                         (["| Wed | Recovery: walk | Recovery: rest | Strength: strength |\n"],
                          ["| Wed | Recovery: walk | Recovery: walk | Strength: strength |\n"]))

    def test_new_notes_leave_the_other_sections(self):
        new = self.edit(notes="My knee is fine.\n## Not a section")
        self.assertEqual(planner.read_profile(new)["notes"], "My knee is fine.\n\\## Not a section")
        self.assertTrue(new.endswith("## Something else\n\nKept.\n"))
        self.assertEqual(new[:new.index("## Notes")], HAND_MADE[:HAND_MADE.index("## Notes")])

    def test_windows_line_endings_stay(self):
        text = HAND_MADE.replace("\n", "\r\n")
        new = self.edit(text, fields={"ftp": "210", "lthr": "160"}, cells={"push": {"Sun": "Recovery: rest"}}, notes="Hi")
        self.assertNotIn("\n", new.replace("\r\n", ""))
        self.assertEqual(self.fields(new.replace("\r\n", "\n"))["lthr"], "160")


class Saving(unittest.TestCase):
    def setUp(self):
        self.dir = athlete_dir(self, example_profile())
        self.path = self.dir / "profile.md"

    def test_it_saves_and_leaves_no_other_file(self):
        was = solo_profile.open_profile()
        solo_profile.save(was["version"], solo_profile.edited(was["text"], fields={"ftp": "240"}))
        self.assertEqual(icu.load_profile()["ftp"], "240")
        self.assertEqual([p.name for p in self.dir.iterdir()], ["profile.md"])

    def test_a_file_that_changed_meanwhile_is_left_alone(self):
        was = solo_profile.open_profile()
        self.path.write_text(HAND_MADE, encoding="utf-8")
        with self.assertRaises(solo_profile.ProfileChanged):
            solo_profile.save(was["version"], was["text"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), HAND_MADE)

    def test_a_new_profile_never_lands_on_one_that_exists(self):
        with self.assertRaises(solo_profile.ProfileChanged):
            solo_profile.save(None, HAND_MADE)
        self.assertEqual(self.path.read_text(encoding="utf-8"), example_profile())

    def test_a_crash_while_writing_leaves_the_old_file(self):
        was = solo_profile.open_profile()
        with mock.patch("os.replace", side_effect=OSError("no")), self.assertRaises(OSError):
            solo_profile.save(was["version"], HAND_MADE)
        self.assertEqual([p.read_text(encoding="utf-8") for p in self.dir.iterdir()], [example_profile()])

    def test_text_the_check_in_could_not_read_is_never_saved(self):
        was = solo_profile.open_profile()
        with self.assertRaises(icu.PlanError):
            solo_profile.save(was["version"], was["text"].replace("Recovery: rest |", "Nonsense |", 1))
        self.assertEqual(self.path.read_text(encoding="utf-8"), example_profile())

    def test_the_athlete_folder_is_made_when_missing(self):
        with mock.patch.dict("os.environ", {"ATHLETE_DIR": str(self.dir / "a" / "b")}):
            solo_profile.save(None, HAND_MADE)
            self.assertEqual(icu.load_profile()["ftp"], "200")


if __name__ == "__main__":
    unittest.main()
