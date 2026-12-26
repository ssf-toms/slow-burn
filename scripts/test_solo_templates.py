"""Tests for checking Week Templates against the generation rules (solo_templates.py). Run with:
python3 -m unittest discover -s scripts (on Windows: py -m unittest discover -s scripts)"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import planner  # noqa: E402
import solo_templates  # noqa: E402
from test_icu import example_profile  # noqa: E402

EXAMPLE_PROFILES = ("profile.md", "profile-home.md", "profile-gym.md", "profile-riding.md", "profile-walks.md")


class Templates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bank = icu.load_bank(personal_dir=Path("/nonexistent"))

    def profile(self, name="profile-riding.md", cells=None, **fields):
        p = copy.deepcopy(planner.read_profile(example_profile(name)))
        p.update(fields)
        for (level, day), text in (cells or {}).items():
            p["templates"][level][day] = text
        return p

    def said(self, *args, **kwargs):
        return [(p["level"], p["day"], p["text"]) for p in
                solo_templates.problems(self.profile(*args, **kwargs), self.bank)]

    def values(self, level, day, *args, **kwargs):
        return [o["value"] for o in solo_templates.options(self.profile(*args, **kwargs), self.bank, level, day)]


class Checking(Templates):
    def test_the_approved_examples_follow_the_rules(self):
        for name in EXAMPLE_PROFILES:
            with self.subTest(name):
                self.assertEqual(self.said(name), [])

    def test_fewer_days_a_week_gives_too_many_training_days(self):
        got = self.said(availability={"days_per_week": "5", "fixed": {}})
        self.assertEqual([g[:2] for g in got], [("light", None), ("normal", None), ("push", None)])
        self.assertIn("4 training days, and 3 would fit", got[0][2])

    def test_hard_days_in_a_row(self):
        got = self.said(cells={("push", "Wed"): "Quality: ride", ("push", "Thu"): "Endurance: ride (alt: run)"})
        self.assertIn("Tuesday and Wednesday are hard days in a row", " ".join(g[2] for g in got))

    def test_the_wrong_number_of_hard_days(self):
        got = self.said(cells={("normal", "Thu"): "Endurance: ride (alt: run)"})
        self.assertEqual([g[:2] for g in got], [("normal", None)])
        self.assertIn("1 hard day, and the usual number is 2", got[0][2])
        self.assertTrue(self.said(cells={("light", "Thu"): "Quality: ride", ("light", "Wed"): "Recovery: rest"}))

    def test_two_sports_share_the_hard_days(self):
        got = self.said("profile.md", cells={("normal", "Thu"): "Quality: ride", ("normal", "Tue"): "Quality: ride"})
        self.assertIn("one hard ride and one hard run", " ".join(g[2] for g in got))

    def test_a_tier_that_no_longer_matches(self):
        tiers = {"ride": "primary", "mobility": "primary", "strength": "secondary", "run": "secondary", "walk": "occasional"}
        self.assertEqual(self.said(tiers=tiers), [])  # an Alternative is enough
        tiers["run"] = "primary"
        self.assertIn("Running is on 0 days", " ".join(g[2] for g in self.said(tiers=tiers)))
        tiers["run"], tiers["strength"] = "occasional", "occasional"
        self.assertIn("Strength is on 2 days", " ".join(g[2] for g in self.said(tiers=tiers)))

    def test_an_activity_that_is_gone_names_its_days(self):
        got = self.said(tiers={"ride": "primary", "mobility": "primary", "strength": "secondary", "run": "occasional"})
        self.assertEqual([g[:2] for g in got], [("light", "Fri"), ("normal", "Sun"), ("push", "Sun")])
        self.assertIn("walk", got[0][2].lower())

    def test_a_fixed_day_the_template_does_not_follow(self):
        got = self.said("profile-gym.md", availability={"days_per_week": "5", "fixed": {"Tue": "strength @gym"}})
        self.assertEqual([g[:2] for g in got], [(l, "Tue") for l in ("light", "normal", "push")])

    def test_equipment_that_is_gone(self):
        got = self.said("profile.md", places={"home": ["bodyweight", "bands"], "gym": ["bodyweight"]})
        self.assertIn(("push", "Fri"), [g[:2] for g in got])

    def test_only_what_would_stop_a_check_in_is_an_error(self):
        def fatal(**cells):
            return [p["fatal"] for p in solo_templates.problems(
                self.profile(cells={("light", d): t for d, t in cells.items()}), self.bank) if p["day"]]
        self.assertEqual(fatal(Mon="Nonsense"), [True])
        self.assertEqual(fatal(Sun="Recovery: mobility @moon"), [True])
        self.assertEqual(fatal(Sun="Recovery: other:gone"), [False])


class Choosing(Templates):
    def test_every_option_offered_fits(self):
        for name in EXAMPLE_PROFILES:
            for level in icu.ROUNDS:
                for day in icu.DAYS:
                    for value in self.values(level, day, name):
                        with self.subTest(name=name, level=level, day=day, value=value):
                            got = solo_templates.problems(self.profile(name, {(level, day): value}), self.bank)
                            self.assertEqual([p["text"] for p in got if p["day"]], [])

    def test_what_the_examples_have_is_on_offer(self):
        for name in EXAMPLE_PROFILES:
            profile = self.profile(name)
            for level, days in profile["templates"].items():
                for day, text in days.items():
                    if " or rest" in text:
                        continue  # the page keeps a choice of its own next to what it offers
                    with self.subTest(name=name, level=level, day=day):
                        self.assertIn(text, self.values(level, day, name))

    def test_a_fixed_day_offers_only_itself(self):
        self.assertEqual(self.values("normal", "Wed", "profile-gym.md"), ["Strength: strength @gym"])

    def test_a_fixed_day_somewhere_else_can_still_be_chosen(self):
        fixed = {"days_per_week": "6", "fixed": {"Wed": "ride @gym"}}
        got = self.values("push", "Wed", "profile.md", availability=fixed)
        self.assertIn("Endurance: ride @gym", got)
        self.assertTrue(all(v.endswith("@gym") for v in got))

    def test_no_pool_means_no_swim(self):
        got = self.values("push", "Sat", "profile.md", places={"home": ["bodyweight"]})
        self.assertFalse([v for v in got if v.startswith("Endurance: swim")])

    def test_labels_are_in_plain_words(self):
        labels = {o["value"]: o["label"] for o in solo_templates.options(self.profile(), self.bank, "push", "Wed")}
        self.assertEqual(labels["Endurance: ride (alt: run) + Add-on"], "Easy ride (or a run), then a few strength exercises")
        self.assertEqual(labels["Strength: mobility, strength"], "Mobility, then strength")
        self.assertEqual(labels["Quality: ride"], "Hard ride")


class Gaps(Templates):
    def gaps(self, *args, **kwargs):
        return solo_templates.gaps(self.profile(*args, **kwargs), self.bank)

    def test_the_examples_have_none(self):
        for name in EXAMPLE_PROFILES:
            self.assertEqual(self.gaps(name), [], name)

    def test_a_pool_nobody_has(self):
        self.assertEqual(self.gaps("profile.md", places={"home": ["bodyweight"]}),
                         ["Swimming can't be planned: every swim needs a pool."])

    def test_moves_nothing_fits_and_moves_avoided(self):
        self.assertIn("carry", " ".join(self.gaps(places={"home": ["bands"]})))
        self.assertEqual(self.gaps(avoid=["bear-crawl"]), [])

    def test_a_primary_swim_has_no_hard_sessions(self):
        self.assertEqual(self.gaps("profile.md", tiers={"swim": "primary"}),
                         ["There are no hard swims yet, so swimming is always easy."])


if __name__ == "__main__":
    unittest.main()
