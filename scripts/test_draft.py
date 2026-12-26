"""Tests for the draft and swap sections of planner.py, and the mobility `area` field they use.
Run with: python3 -m unittest discover -s scripts (on Windows: py -m unittest discover -s scripts)

Every Record and profile here is invented, or comes from examples/."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import planner  # noqa: E402
from test_icu import INDOOR_PROFILE, athlete_dir, personal  # noqa: E402

MOVE = "---\nid: my-move\nname: My move\npattern: {}\nequipment: []\nreps: \"8\"\n{}---\n\nSlowly.\n"


class MobilityAreas(unittest.TestCase):
    def test_the_core_exercises_have_the_areas_of_the_index(self):
        athlete_dir(self, None)
        areas = {}
        for w in icu.load_bank().values():
            if icu.is_mobility(w):
                areas.setdefault(w["area"], set()).add(w["id"])
        self.assertEqual(set(areas), {"hips", "thoracic spine", "ankles", "hamstrings", "shoulders"})
        self.assertEqual(areas["thoracic spine"], {"cat-cow", "thread-the-needle", "open-book"})
        self.assertEqual(areas["hamstrings"], {"hamstring-fold", "band-hamstring-stretch"})
        self.assertEqual(len(areas["hips"]), 6)

    def load(self, pattern, area):
        personal(self, {"exercises/my-move.md": MOVE.format(pattern, area)}, INDOOR_PROFILE)
        return icu.load_bank()

    def test_a_personal_mobility_exercise_may_leave_it_out(self):
        self.assertNotIn("area", self.load("mobility", "")["my-move"])
        self.assertEqual(self.load("mobility", "area: hips\n")["my-move"]["area"], "hips")

    def test_an_unknown_or_misplaced_area_is_rejected(self):
        for pattern, area, why in (("mobility", "area: elbows\n", "unknown area 'elbows'"),
                                   ("squat", "area: hips\n", "only a mobility Exercise has an area")):
            with self.subTest(why=why), self.assertRaisesRegex(icu.BankError, why):
                self.load(pattern, area)

    def test_a_core_mobility_exercise_needs_one(self):
        athlete_dir(self, None)
        d = personal(self, {"exercises/my-move.md": MOVE.format("mobility", "")}, INDOOR_PROFILE)
        with self.assertRaisesRegex(icu.BankError, "missing area"):
            icu.load_bank(Path(d, "bank"), Path(d, "none"))


if __name__ == "__main__":
    unittest.main()
