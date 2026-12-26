"""Tests for the draft and swap sections of planner.py, and the mobility `area` field they use.
Run with: python3 -m unittest discover -s scripts (on Windows: py -m unittest discover -s scripts)

Every Record and profile here is invented, or comes from examples/."""
import datetime as dt
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import planner  # noqa: E402
from test_icu import EXAMPLE_WEEK, INDOOR_PROFILE, PT_ROUTINE, athlete_dir, example_profile, personal  # noqa: E402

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


def rider(**changes):
    """A ride-only athlete with both Quality slots, an Add-on, strength and mobility."""
    cells = {"Mon": "Strength: mobility, strength", "Tue": "Quality: ride",
             "Wed": "Endurance: ride (alt: run) + Add-on", "Thu": "Quality: ride",
             "Fri": "Recovery: mobility", "Sat": "Endurance: ride (alt: run)",
             "Sun": "Recovery: mobility or walk"}
    light = {**cells, "Thu": "Recovery: mobility", "Fri": "Recovery: mobility or walk",
             "Sun": "Recovery: mobility"}
    push = {**cells, "Fri": "Endurance: ride (alt: run)"}
    return {"tiers": {"ride": "primary", "mobility": "primary", "strength": "secondary",
                      "run": "occasional", "walk": "occasional"},
            "places": {"home": ["bodyweight", "bands", "band-anchor", "kettlebell", "smart-trainer"]},
            "experience": "some", "easy_run_pace": "5:45/km", "alternatives": "on",
            "pairings": ["mobility+strength"], "availability": {"days_per_week": "6", "fixed": {}},
            "templates": {"light": light, "normal": cells, "push": push}, "notes": "", **changes}


def with_cells(profile, level="normal", **cells):
    templates = {**profile["templates"], level: {**profile["templates"][level], **cells}}
    return {**profile, "templates": templates}


class Drafting(unittest.TestCase):
    def setUp(self):
        athlete_dir(self, None)  # the Core Bank alone
        self.bank = icu.load_bank()

    def example(self, name):
        return planner.read_profile(example_profile(name))

    def draft(self, profile, level="normal", unavailable=(), records=(), start=dt.date(2026, 11, 2)):
        state = planner.read_state(list(records), profile, self.bank)
        return planner.draft(profile, self.bank, state, list(records), level, unavailable, start)

    def weeks(self, profile, *levels):
        """One draft after another, each a Record of the ones after it. The state doesn't move."""
        records, start = [], dt.date(2026, 11, 2)
        state = planner.read_state([], profile, self.bank)
        for level in levels:
            records.append(planner.draft(profile, self.bank, state, records, level, (), start))
            start += dt.timedelta(days=7)
        return records

    def problems(self, plan, profile):
        fm = {"week": plan["week"], "level": plan["level"]}
        return icu.build_events(fm, plan["days"], self.bank, profile)[1]

    def day(self, plan, day):
        return next(d for d in plan["days"] if d["day"] == day)

    def sport(self, plan, day):
        return self.bank[self.day(plan, day)["workouts"][0]]["sport"]


class Templates(unittest.TestCase):
    def test_a_cell_with_every_part(self):
        self.assertEqual(planner.parse_cell("Endurance: run or ride (alt: swim) + Add-on @gym"),
                         dict(kind="Endurance", options=[["run"], ["ride"]], alt="swim",
                              addon=True, place="gym"))
        self.assertEqual(planner.parse_cell("Strength: mobility, strength")["options"],
                         [["mobility", "strength"]])
        self.assertEqual(planner.parse_cell("Recovery: other:yin-yoga or rest")["options"],
                         [["other:yin-yoga"], ["rest"]])

    def test_an_unreadable_cell_names_its_day_and_level(self):
        profile = with_cells(rider(), Tue="Quality: swim")
        with self.assertRaisesRegex(icu.ProfileError, "Tue, normal.*Quality: swim"):
            planner.draft(profile, {}, {}, [], "normal")

    def test_the_profile_gives_its_templates_and_notes(self):
        p = planner.read_profile(example_profile())
        self.assertEqual(p["templates"]["light"]["Fri"], "Endurance: ride (alt: swim)")
        self.assertEqual(list(p["templates"]["push"]), icu.DAYS)
        self.assertIn("Rides are outdoors", p["notes"])

    def test_a_profile_without_templates_says_so(self):
        with self.assertRaisesRegex(icu.ProfileError, "Week Templates"):
            planner.read_profile("---\ntiers:\n  ride: primary\n---\n\n# Athlete Profile\n")


class ExampleDrafts(Drafting):
    def test_every_example_at_every_level_has_no_problems_warnings_or_gaps(self):
        for name in ("profile.md", "profile-home.md", "profile-gym.md"):
            profile = self.example(name)
            for level in ("light", "normal", "push"):
                for plan in self.weeks(profile, level, level, level):
                    with self.subTest(name=name, level=level, week=plan["week"]):
                        self.assertEqual(self.problems(plan, profile), [])
                        self.assertEqual(plan["warnings"], [])
                        self.assertEqual(plan["gaps"], [])
                        self.assertTrue(all(d["reason"] for d in plan["days"]))
                        self.assertFalse(any(d["session"] == "Test" for d in plan["days"]))

    def test_the_same_inputs_give_the_same_week(self):
        self.assertEqual(self.weeks(rider(), "normal", "push", "light"),
                         self.weeks(rider(), "normal", "push", "light"))

    def test_the_week_after_the_example_record(self):
        profile, last = self.example("profile.md"), planner.read_record(EXAMPLE_WEEK)
        plan = self.draft(profile, records=[last], start=None)
        self.assertEqual((plan["week"], plan["start"]), ("2026-W45", dt.date(2026, 11, 2)))
        self.assertEqual(self.day(plan, "Tue")["workouts"], ["vo2-2"])
        self.assertEqual(self.day(plan, "Thu")["workouts"], ["run-th-2"])
        # W44's Add-on was carry, hinge and pull, "so squat, push and core come next"
        self.assertEqual([self.bank[i]["pattern"] for i in self.day(plan, "Wed")["addon"]],
                         ["squat", "push", "core"])
        self.assertEqual(self.day(plan, "Sat")["place"], "gym")
        self.assertNotEqual(self.day(plan, "Sun")["workouts"], ["run-easy-strides"])


class Quality(Drafting):
    def test_two_slots_are_the_rotating_ladder_then_sweet_spot(self):
        plan = self.draft(rider())
        self.assertEqual([self.day(plan, d)["workouts"] for d in ("Tue", "Thu")], [["th-2"], ["ss-2"]])

    def test_light_is_sweet_spot_a_step_below(self):
        self.assertEqual(self.day(self.draft(rider(), "light"), "Tue")["workouts"], ["ss-1"])

    def test_light_on_the_bottom_step_is_endurance(self):
        tue = self.day(self.draft(rider(experience="new"), "light"), "Tue")
        self.assertEqual(tue["session"], "Endurance")
        self.assertIn("bottom", tue["reason"])

    def test_a_light_slot_alternates_between_sports_light_week_to_light_week(self):
        plans = self.weeks(self.example("profile.md"), "light", "normal", "light", "light")
        self.assertEqual([self.sport(p, "Tue") for p in plans], ["ride", "ride", "run", "ride"])
        # Wednesday is then the other sport, so both keep 2 days
        self.assertEqual([self.sport(plans[i], "Wed") for i in (0, 2, 3)], ["run", "ride", "run"])

    def test_no_threshold_pace_makes_a_run_slot_endurance(self):
        profile = self.example("profile.md")
        del profile["threshold_run_pace"]
        thu = self.day(self.draft(profile), "Thu")
        self.assertEqual((thu["session"], self.bank[thu["workouts"][0]]["kind"]), ("Endurance", "endurance"))
        self.assertIn("threshold", thu["reason"])

    def test_no_extension_is_drafted(self):
        self.assertFalse(any(d["extend"] for d in self.draft(rider(), "push")["days"]))


class EnduranceDrafts(Drafting):
    def test_push_puts_a_75_minute_ride_on_the_long_day(self):
        for plan in self.weeks(rider(), "push", "push", "push"):
            self.assertEqual(self.bank[self.day(plan, "Sat")["workouts"][0]]["duration_min"], "75")

    def test_normal_has_a_75_minute_ride_only_on_the_long_day_and_not_twice_running(self):
        plans = self.weeks(rider(), "normal", "normal")
        self.assertEqual(self.day(plans[0], "Sat")["workouts"], ["end-ride-75"])
        self.assertNotEqual(self.day(plans[1], "Sat")["workouts"], ["end-ride-75"])
        for plan in plans:
            self.assertEqual(self.bank[self.day(plan, "Wed")["workouts"][0]]["duration_min"], "60")

    def test_the_first_usable_alternative_matches_the_cell(self):
        plan = self.draft(self.example("profile.md"), "light")  # Fri: ride (alt: swim)
        self.assertTrue(self.day(plan, "Fri")["workouts"][0].startswith("end-ride-50"))

    def test_a_sport_with_no_workouts_is_a_gap(self):
        profile = {**self.example("profile.md"), "places": {"home": ["bodyweight"], "gym": ["bodyweight"]}}
        plan = self.draft(profile)
        sat = self.day(plan, "Sat")
        self.assertEqual((sat["session"], sat["workouts"], sat["activities"]), ("Endurance", [], ["swim"]))
        self.assertIn("pool", sat["gap"])
        no_swims = {i: w for i, w in self.bank.items() if w["sport"] != "swim"}
        self.bank = no_swims
        self.assertIn("no swim Workout", self.day(self.draft(self.example("profile.md")), "Sat")["gap"])

    def test_a_week_with_more_easy_runs_than_the_range_has_is_a_gap_not_a_repeat(self):
        runs = {d: "Endurance: run" for d in icu.DAYS[:4]}
        plan = self.draft(with_cells(rider(), **runs, Sat="Recovery: rest"))
        planned = [i for d in icu.DAYS[:4] for i in self.day(plan, d)["workouts"]]
        self.assertEqual(len(planned), len(set(planned)))
        self.assertIn("already in the week", self.day(plan, "Thu")["gap"])


class Composed(Drafting):
    def test_sizes_and_patterns(self):
        mon = self.day(self.draft(self.example("profile-gym.md")), "Mon")
        self.assertEqual({self.bank[i]["pattern"] for i in mon["workouts"]}, set(icu.STRENGTH_PATTERNS))
        self.assertEqual(len(self.day(self.draft(rider()), "Wed")["addon"]), 3)

    def test_strength_varies_in_the_week_and_from_last_week(self):
        first, second = self.weeks(rider(), "normal", "normal")
        def moves(plan):
            return [i for d in plan["days"] for i in icu.row_ids(d) if self.bank[i]["sport"] == "strength"]
        self.assertEqual(len(moves(first)), len(set(moves(first))))
        self.assertLessEqual({self.bank[i]["pattern"] for i in set(moves(first)) & set(moves(second))}, {"carry"})

    def test_a_pattern_nothing_fits_is_named(self):
        profile = {**self.example("profile-gym.md"), "places": {"home": ["bands", "band-anchor"], "gym": ["bands", "band-anchor"]}}
        plan = self.draft(profile)
        self.assertEqual(plan["warnings"], ["the week's strength misses carry"])
        self.assertIn("carry", plan["gaps"][0])

    def test_composed_mobility_covers_the_five_areas(self):
        for d in self.draft(rider())["days"]:
            areas = [self.bank[i]["area"] for i in d["workouts"] if icu.is_mobility(self.bank[i])]
            if areas:
                self.assertEqual(set(areas), set(icu.AREAS))
                self.assertIn(len(areas), range(6, 9))

    def test_a_routine_and_composed_mobility_take_turns(self):
        personal(self, {"workouts/pt.md": PT_ROUTINE}, INDOOR_PROFILE)
        self.bank = icu.load_bank()
        plan = self.draft(rider(), "light")
        self.assertEqual(["pt" in self.day(plan, d)["workouts"] for d in ("Mon", "Thu", "Fri", "Sun")],
                         [True, False, True, False])

    def test_a_choice_prefers_what_last_week_did_not_have(self):
        plans = self.weeks(rider(), "normal", "normal", "normal")
        self.assertEqual([self.sport(p, "Sun") for p in plans], ["mobility", "walk", "mobility"])

    def test_an_occasional_walk_is_drafted_on_one_day_at_most(self):
        # Generation rule 3: each Occasional activity is on at most 1 day a week.
        profile = with_cells(rider(), Fri="Recovery: mobility or walk")
        _, plan = self.weeks(profile, "normal", "normal")  # after a week without a walk
        self.assertEqual([self.sport(plan, d) for d in ("Fri", "Sun")], ["walk", "mobility"])


class UnavailableDays(Drafting):
    def test_quality_moves_to_an_endurance_day_that_keeps_the_spacing(self):
        plan = self.draft(rider(), unavailable=["Tue"])
        tue, sat = self.day(plan, "Tue"), self.day(plan, "Sat")
        self.assertEqual((tue["session"], tue["workouts"]), ("Recovery", []))
        self.assertIn("Sat", tue["reason"])
        self.assertEqual(sat["session"], "Quality")  # Wed is next to Thursday's
        self.assertIn("Tue", sat["reason"])
        self.assertEqual(plan["warnings"], [])

    def test_quality_with_no_room_is_dropped(self):
        profile = with_cells(rider(), Sat="Recovery: rest")
        plan = self.draft(profile, unavailable=["Tue"])
        self.assertEqual([d["day"] for d in plan["days"] if d["session"] == "Quality"], ["Thu"])
        self.assertIn("dropped", self.day(plan, "Tue")["reason"])

    def test_strength_moves_with_its_place_and_the_add_on_gives_way(self):
        profile = with_cells(rider(places={"home": ["bodyweight"], "gym": ["barbell", "bench", "cable", "bodyweight"]}),
                             Mon="Strength: strength @gym")
        wed = self.day(self.draft(profile, unavailable=["Mon"]), "Wed")
        self.assertEqual((wed["session"], wed["place"], wed["addon"]), ("Strength", "gym", []))

    def test_two_days_in_a_row(self):
        plan = self.draft(rider(), "push", unavailable=["Tue", "Wed"])
        self.assertEqual(self.day(plan, "Tue")["workouts"] + self.day(plan, "Wed")["workouts"], [])
        self.assertEqual(sum(d["session"] == "Quality" for d in plan["days"]), 2)
        self.assertEqual(plan["warnings"], [])

    def test_five_days(self):
        away = icu.DAYS[:5]
        for level in ("light", "normal", "push"):
            plan = self.draft(rider(), level, unavailable=away)
            self.assertTrue(all(self.day(plan, d)["workouts"] == [] for d in away))
            self.assertEqual(sum(d["session"] == "Quality" for d in plan["days"]), 1)
            self.assertEqual(plan["warnings"], [])

    def test_an_unknown_day_is_an_error(self):
        with self.assertRaisesRegex(icu.PlanError, "Tuesday"):
            self.draft(rider(), unavailable=["Tuesday"])


class Swaps(Drafting):
    def swaps(self, plan, day, profile, exercise=None, records=()):
        state = planner.read_state(list(records), profile, self.bank)
        return planner.swaps(plan, day, profile, self.bank, state, list(records), exercise)

    def ids(self, options):
        return [o["row"]["workouts"] for o in options]

    def test_a_quality_day_offers_its_ladders_then_easier_days_then_the_test_last(self):
        plan = self.draft(rider())
        options = self.swaps(plan, "Tue", rider())
        ids = self.ids(options)
        self.assertEqual(ids[0], ["th-1"])  # easier, on the same Ladder
        self.assertIn(["vo2-2"], ids)
        self.assertNotIn(["th-3"], ids)     # no step ahead of the climb
        self.assertIn(["rec-walk"], ids)
        self.assertIn([], ids)              # rest
        self.assertEqual((options[-1]["row"]["session"], ids[-1]), ("Test", ["ftp-ramp-test", "test-spin"]))
        self.assertEqual(sum(o["row"]["session"] == "Test" for o in options), 1)

    def test_a_test_replaces_only_the_first_quality_of_a_primary_sport_that_has_one(self):
        def tests(profile, day, level="normal"):
            options = self.swaps(self.draft(profile, level), day, profile)
            return [o["row"]["workouts"] for o in options if o["row"]["session"] == "Test"]
        self.assertEqual(tests(rider(), "Thu"), [])
        self.assertEqual(tests(rider(), "Wed"), [])
        triathlete = self.example("profile.md")  # no smart trainer, so no Core FTP test
        self.assertEqual(tests(triathlete, "Tue"), [])
        self.assertEqual(tests(triathlete, "Thu"), [["run-test-20"]])

    def test_no_second_sport_is_tested_in_the_same_week(self):
        profile = self.example("profile.md")
        profile["places"] = {"home": ["bodyweight", "bands", "smart-trainer"], "gym": ["pool"]}
        plan = self.draft(profile)
        plan["days"][1] = self.swaps(plan, "Tue", profile)[-1]["row"]
        self.assertEqual(plan["days"][1]["session"], "Test")
        self.assertFalse(any(o["row"]["session"] == "Test" for o in self.swaps(plan, "Thu", profile)))

    def test_an_extension_is_offered_only_on_a_push_quality_ride(self):
        def extensions(level, day):
            return [o["row"]["extend"] for o in self.swaps(self.draft(rider(), level), day, rider())
                    if o["row"]["extend"]]
        self.assertEqual(extensions("push", "Tue"), [("th-2", 10), ("th-2", 15)])
        self.assertEqual(extensions("normal", "Tue"), [])
        self.assertEqual(extensions("push", "Wed"), [])
        plan = self.draft(rider(), "push")
        plan["days"][3]["extend"] = ("ss-2", 10)  # one a week
        self.assertFalse(any(o["row"]["extend"] for o in self.swaps(plan, "Tue", rider())))

    def test_an_endurance_day_offers_the_same_sport_then_the_alternative(self):
        plan = self.draft(rider())
        options = self.swaps(plan, "Wed", rider())
        sports = [self.bank[i[0]]["sport"] if i else "rest" for i in self.ids(options)]
        self.assertEqual(sports[0], "ride")
        self.assertLess(sports.index("ride"), sports.index("run"))
        self.assertNotIn(self.day(plan, "Wed")["workouts"], self.ids(options))
        self.assertEqual(options[0]["warnings"], [])
        repeated = next(o for o in options if o["row"]["workouts"] == ["end-ride-75"])
        self.assertIn("end-ride-75 is planned more than once: Wed, Sat", repeated["warnings"])
        self.assertGreater(options.index(repeated), sports.index("run"))

    def test_other_sports_are_offered_only_with_alternatives_on(self):
        profile = rider(alternatives="off")
        options = self.swaps(self.draft(profile), "Wed", profile)
        self.assertFalse(any(self.bank[i]["sport"] == "run" for ids in self.ids(options) for i in ids))

    def test_a_swim_alternative_brings_its_place(self):
        profile = self.example("profile.md")
        options = self.swaps(self.draft(profile, "light"), "Fri", profile)
        swim = next(o["row"] for o in options if o["row"]["workouts"] == ["swim-easy-1500"])
        self.assertEqual(swim["place"], "gym")

    def test_an_add_on_stays_only_after_an_endurance_session(self):
        for o in self.swaps(self.draft(rider()), "Wed", rider()):
            self.assertEqual(bool(o["row"]["addon"]), o["row"]["session"] == "Endurance", o["label"])

    def test_an_exercise_is_swapped_for_the_same_pattern_first(self):
        plan = self.draft(rider())
        mon = self.day(plan, "Mon")
        squat = next(i for i in mon["workouts"] if self.bank[i]["pattern"] == "squat")
        options = self.swaps(plan, "Mon", rider(), exercise=squat)
        at = mon["workouts"].index(squat)
        new = [o["row"]["workouts"][at] for o in options]
        self.assertEqual(self.bank[new[0]]["pattern"], "squat")
        patterns = [self.bank[i]["pattern"] for i in new]
        self.assertEqual(patterns, sorted(patterns, key=lambda p: p != "squat"))
        self.assertFalse(set(new) & set(mon["workouts"]))
        other = next(o for o, p in zip(options, patterns) if p == "core")
        self.assertEqual(other["row"]["workouts"][:at], mon["workouts"][:at])

    def test_losing_a_pattern_is_a_warning(self):
        profile = self.example("profile-gym.md")
        plan = self.draft(with_cells(profile, Wed="Recovery: rest", Fri="Recovery: rest"))
        carry = next(i for i in self.day(plan, "Mon")["workouts"] if self.bank[i]["pattern"] == "carry")
        last = self.swaps(plan, "Mon", profile, exercise=carry)[-1]
        self.assertEqual(last["warnings"], ["the week's strength misses carry"])

    def test_a_mobility_exercise_is_swapped_for_the_same_area_first(self):
        plan = self.draft(rider())
        fri = self.day(plan, "Fri")
        ankle = next(i for i in fri["workouts"] if self.bank[i]["area"] == "ankles")
        first = self.swaps(plan, "Fri", rider(), exercise=ankle)[0]["row"]["workouts"]
        self.assertEqual(self.bank[first[fri["workouts"].index(ankle)]]["area"], "ankles")

    def test_an_add_on_exercise_can_be_swapped(self):
        plan = self.draft(rider())
        wed = self.day(plan, "Wed")
        new = self.swaps(plan, "Wed", rider(), exercise=wed["addon"][0])[0]["row"]
        self.assertEqual((new["workouts"], new["addon"][1:]), (wed["workouts"], wed["addon"][1:]))
        self.assertNotEqual(new["addon"][0], wed["addon"][0])

    def test_a_gap_can_be_swapped(self):
        profile = {**self.example("profile.md"), "places": {"home": ["bodyweight"], "gym": ["hr-strap"]}}
        options = self.swaps(self.draft(profile), "Sat", profile)
        self.assertIn(["rec-walk"], self.ids(options))
        self.assertTrue(all(o["row"]["gap"] is None for o in options))

    def test_every_option_can_be_pushed_and_nothing_passed_in_changes(self):
        for name in ("profile.md", "profile-home.md", "profile-gym.md"):
            profile = self.example(name)
            for level in ("light", "push"):
                plan = self.draft(profile, level)
                before = repr(plan)
                for i, d in enumerate(plan["days"]):
                    for o in self.swaps(plan, d["day"], profile):
                        days = plan["days"][:i] + [o["row"]] + plan["days"][i + 1:]
                        self.assertNotEqual(icu.row_ids(o["row"]) + [o["row"]["extend"]],
                                            icu.row_ids(d) + [d["extend"]])
                        with self.subTest(name=name, level=level, day=d["day"], label=o["label"]):
                            self.assertEqual(self.problems({**plan, "days": days}, profile),
                                             [f"{d['day']}: {w}" for w in o["warnings"] if "needs" in w])
                self.assertEqual(repr(plan), before)

    def test_a_record_read_from_disk_works_as_the_plan(self):
        profile, last = self.example("profile.md"), planner.read_record(EXAMPLE_WEEK)
        options = self.swaps(last, "Tue", profile)
        # one slot starts its rotation on Sweet Spot; then the easier step of what's planned
        self.assertEqual(self.ids(options)[:2], [["ss-2"], ["th-1"]])


class SavingADraft(Drafting):
    def test_a_draft_with_a_swap_saves_as_a_record_that_reads_back(self):
        profile = self.example("profile.md")
        state = planner.read_state([], profile, self.bank)
        plan = self.draft(profile, "push")
        plan["days"][1] = next(o["row"] for o in planner.swaps(plan, "Tue", profile, self.bank, state, [])
                               if o["row"]["extend"])
        reasoning = "\n".join(f"{d['day']}: {d['reason']}" for d in plan["days"])
        path = planner.save_checkin(dict(plan, reasoning=reasoning), self.bank, profile)["paths"][0]
        self.assertEqual([planner.plan_row(d) for d in planner.read_record(path)["days"]],
                         [planner.plan_row(d) for d in plan["days"]])


class CommandLine(unittest.TestCase):
    def run_draft(self, *args, profile="profile.md", record=True):
        d = athlete_dir(self, example_profile(profile))
        (d / "weeks").mkdir()
        if record:
            (d / "weeks" / "2026-W44.md").write_text(EXAMPLE_WEEK.read_text(encoding="utf-8"), encoding="utf-8")
        before = sorted(d.rglob("*"))
        out = subprocess.run([sys.executable, str(Path(planner.__file__)), "draft", *args], text=True,
                             encoding="utf-8", capture_output=True, env={**os.environ, "ATHLETE_DIR": str(d)})
        self.assertEqual(sorted(d.rglob("*")), before)
        return out

    def test_it_prints_a_readable_week(self):
        out = self.run_draft("--level", "normal", "--start", "2026-11-02")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("2026-W45 · Normal", out.stdout)
        for text in ("Tue 11-03", "VO2max", "Sat 11-07", "Endurance @gym", "Rides are outdoors"):
            self.assertIn(text, out.stdout)

    def test_unavailable_days_and_no_records(self):
        out = self.run_draft("--level", "push", "--unavailable", "Tue,Wed", record=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("Tue is unavailable", out.stdout)

    def test_mistakes_are_explained_without_a_traceback(self):
        for args, why in (((), "Usage"), (("--level", "hard"), "unknown Level"),
                          (("--level", "light", "--unavailable", "Someday"), "unknown day"),
                          (("--level", "light", "--start", "2026-11-03"), "not a Monday"),
                          (("--level", "light", "--start", "soon"), "YYYY-MM-DD"),
                          (("--levle", "light"), "Usage"), (("--level",), "Usage")):
            with self.subTest(args=args):
                out = self.run_draft(*args)
                self.assertNotEqual(out.returncode, 0)
                self.assertIn(why, out.stderr)
                self.assertNotIn("Traceback", out.stderr)


class TargetWeek(unittest.TestCase):
    def test_the_coming_week_or_an_unplanned_monday(self):
        monday = dt.date(2026, 11, 2)
        self.assertEqual(planner.target_week([], dt.date(2026, 11, 1)), monday)
        self.assertEqual(planner.target_week([], monday), monday)
        self.assertEqual(planner.target_week([{"start": monday}], monday), dt.date(2026, 11, 9))
        self.assertEqual(planner.target_week([], dt.date(2026, 11, 3)), dt.date(2026, 11, 9))


if __name__ == "__main__":
    unittest.main()
