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

    def test_a_strength_session_uses_the_places_weights_and_varies_among_them(self):
        def loaded(plan, day):
            return {self.bank[i]["pattern"]: i for i in self.day(plan, day)["workouts"]
                    if self.bank[i]["pattern"] in ("squat", "hinge", "push", "pull")}
        first, second, third = (loaded(p, "Mon") for p in self.weeks(rider(), "normal", "normal", "normal"))
        for week in (first, second, third):  # a third week can't be fresh for push and pull: they repeat
            self.assertEqual(set(week), {"squat", "hinge", "push", "pull"})
            self.assertTrue(all("kettlebell" in self.bank[i]["equipment"] for i in week.values()), week)
        self.assertFalse(set(first.values()) & set(second.values()))
        gym = loaded(self.draft(self.example("profile-gym.md")), "Wed")
        self.assertFalse(any({"bodyweight", "bands"} & set(self.bank[i]["equipment"]) or
                             self.bank[i]["equipment"] == ["pull-up-bar"] for i in gym.values()))

    def test_without_weights_strength_is_bands_and_bodyweight(self):
        plan = self.draft(rider(places={"home": ["bodyweight", "bands", "smart-trainer"]}))
        self.assertEqual((plan["gaps"], plan["warnings"]), ([], []))

    def test_a_pattern_nothing_fits_is_named(self):
        profile = {**self.example("profile-gym.md"), "places": {"home": ["bands", "band-anchor"], "gym": ["bands", "band-anchor"]}}
        plan = self.draft(profile)
        self.assertEqual(plan["warnings"], ["the week's strength misses carry"])
        self.assertIn("carry", plan["gaps"][0])

    def test_a_mobility_add_on_covers_areas_whatever_it_follows(self):
        days = [dict(self.day(self.draft(rider()), day), workouts=[], addon=[], session="Recovery") for day in icu.DAYS]
        days[4]["workouts"] = ["hip-90-90", "couch-stretch", "cat-cow", "open-book", "calf-stretch", "hamstring-fold"]

        def gaps():
            return planner.Week(rider(), self.bank, {}, [], "normal", days).gaps()
        self.assertEqual([g.partition(":")[0] for g in gaps()], ["shoulders"])
        days[1].update(session="Quality", workouts=["th-2"], addon=["wall-slide", "puppy-stretch"])
        self.assertEqual(gaps(), [])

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

    def test_a_routine_always_comes_before_strength(self):
        personal(self, {"workouts/pt.md": PT_ROUTINE}, INDOOR_PROFILE)
        self.bank = icu.load_bank()
        for plan in self.weeks(rider(), "normal", "normal", "light", "push"):
            self.assertEqual(self.day(plan, "Mon")["workouts"][0], "pt")
        # and the Recovery Days take it into account, whichever day strength is on
        profile = with_cells(rider(), Mon="Recovery: mobility", Fri="Strength: mobility, strength",
                             Sun="Recovery: mobility")
        plan = self.draft(profile)
        self.assertEqual(["pt" in self.day(plan, d)["workouts"] for d in ("Mon", "Fri", "Sun")],
                         [False, True, True])

    def test_a_choice_prefers_what_last_week_did_not_have(self):
        plans = self.weeks(rider(), "normal", "normal", "normal")
        self.assertEqual([self.sport(p, "Sun") for p in plans], ["mobility", "walk", "mobility"])

    def test_an_occasional_walk_is_drafted_on_one_day_at_most(self):
        # Generation rule 3: each Occasional activity is on at most 1 day a week.
        profile = with_cells(rider(), Fri="Recovery: mobility or walk")
        _, plan = self.weeks(profile, "normal", "normal")  # after a week without a walk
        self.assertEqual([self.sport(plan, d) for d in ("Fri", "Sun")], ["walk", "mobility"])


class AvoidedExercises(Drafting):
    CARRIES = ["bear-crawl", "kb-rack-carry", "kb-suitcase-carry"]

    def test_they_are_never_drafted_or_offered(self):
        profile = rider(avoid=["kb-goblet-squat", "cat-cow", "push-up"])
        state = planner.read_state([], profile, self.bank)
        for plan in self.weeks(profile, "normal", "light", "push", "normal"):
            rows = [d for d in plan["days"]]
            for d in plan["days"]:
                rows += [o["row"] for o in planner.swaps(plan, d["day"], profile, self.bank, state, [])]
                for i in filter(lambda i: icu.is_exercise(self.bank[i]), icu.row_ids(d)):
                    rows += [o["row"] for o in planner.swaps(plan, d["day"], profile, self.bank, state, [], i)]
            self.assertFalse({i for row in rows for i in icu.row_ids(row)} & set(profile["avoid"]))

    def test_a_pattern_or_area_left_empty_is_an_accepted_gap(self):
        areas = ["hamstring-fold", "band-hamstring-stretch"]
        plan = self.draft(rider(avoid=self.CARRIES + areas))
        patterns = {self.bank[i]["pattern"] for i in self.day(plan, "Mon")["workouts"]} - {"mobility"}
        self.assertEqual(patterns, {"squat", "hinge", "push", "pull", "core"})
        self.assertEqual((plan["gaps"], plan["warnings"]), ([], []))

    def test_core_stands_in_for_the_carries_they_avoid(self):
        for avoid, core in ((self.CARRIES, 2), ([], 1), (self.CARRIES[:1], 1)):
            mon = self.day(self.draft(rider(avoid=avoid)), "Mon")
            patterns = [self.bank[i]["pattern"] for i in mon["workouts"] if self.bank[i]["sport"] == "strength"]
            with self.subTest(avoid=avoid):
                self.assertEqual((patterns.count("core"), patterns.count("squat"), len(patterns)), (core, 1, 6))

    def test_a_session_the_list_empties_says_why(self):
        everything = [i for i, w in self.bank.items() if icu.is_exercise(w) and w["sport"] == "strength"]
        gap = self.day(self.draft(rider(avoid=everything)), "Mon")["gap"]
        self.assertIn("avoid list", gap)


class UnavailableDays(Drafting):
    def sessions(self, plan):
        return [d["session"] for d in plan["days"]]

    def test_an_unavailable_day_takes_the_place_of_a_recovery_day(self):
        plan = self.draft(rider(), unavailable=["Tue"])
        tue, sun = self.day(plan, "Tue"), self.day(plan, "Sun")
        self.assertEqual((tue["session"], tue["workouts"]), ("Recovery", []))
        self.assertIn("Sun", tue["reason"])
        self.assertEqual(sun["session"], "Quality")  # Friday is next to Thursday's
        self.assertIn("Tue", sun["reason"])
        self.assertEqual(self.sessions(plan).count("Recovery"), 2)  # as many as the template
        self.assertEqual(plan["warnings"], [])

    def test_two_lost_days_still_leave_five_training_days(self):
        plan = self.draft(rider(), unavailable=["Mon", "Tue"])
        self.assertEqual(self.sessions(plan), ["Recovery", "Recovery", "Endurance", "Quality",
                                               "Strength", "Endurance", "Quality"])
        self.assertEqual(self.day(plan, "Sat")["workouts"], ["end-ride-75"])

    def test_an_endurance_session_moves_to_a_recovery_day_with_its_add_on(self):
        plan = self.draft(rider(), unavailable=["Wed"])
        fri = self.day(plan, "Fri")
        self.assertEqual((fri["session"], len(fri["addon"])), ("Endurance", 3))

    def test_quality_with_no_recovery_day_that_suits_takes_an_endurance_day(self):
        profile = with_cells(rider(), Fri="Recovery: rest", Sun="Endurance: run")
        plan = self.draft(profile, unavailable=["Tue"])
        # Friday is next to Thursday's Quality; the ride it displaces can still go there
        self.assertEqual(self.sessions(plan)[4:], ["Endurance", "Endurance", "Quality"])
        self.assertIn("Sun", self.day(plan, "Fri")["reason"])

    def test_with_no_recovery_day_to_spare_an_endurance_session_gives_way(self):
        plan = self.draft(rider(), unavailable=["Mon", "Fri", "Sun"])
        self.assertEqual(self.sessions(plan), ["Recovery", "Quality", "Strength", "Quality",
                                               "Recovery", "Endurance", "Recovery"])

    def test_a_recovery_day_that_is_always_the_same_stays(self):
        profile = rider(availability={"days_per_week": "6", "fixed": {"Fri": "rest", "Sun": "recovery"}})
        plan = self.draft(profile, unavailable=["Wed"])
        self.assertEqual([self.day(plan, d)["session"] for d in ("Wed", "Fri", "Sun")], ["Recovery"] * 3)
        self.assertIn("dropped", self.day(plan, "Wed")["reason"])

    def test_a_class_on_its_fixed_day_is_dropped_but_a_loose_activity_moves(self):
        pilates = [{"id": "pilates", "name": "Pilates", "minutes": "45", "counts_as": "training"}]
        for fixed, moves in (({"Mon": "other:pilates"}, False), ({}, True)):
            profile = with_cells(rider(other=pilates, availability={"days_per_week": "6", "fixed": fixed}),
                                 Mon="Other: other:pilates")
            plan = self.draft(profile, unavailable=["Mon"])
            with self.subTest(fixed=fixed):
                self.assertEqual("Other" in self.sessions(plan), moves)
                self.assertEqual("dropped" in self.day(plan, "Mon")["reason"], not moves)

    def test_quality_with_no_room_is_dropped(self):
        plan = self.draft(rider(), unavailable=["Tue", "Sat", "Sun"])
        self.assertEqual([d["day"] for d in plan["days"] if d["session"] == "Quality"], ["Thu"])
        self.assertIn("dropped", self.day(plan, "Tue")["reason"])

    def test_strength_moves_with_its_place(self):
        profile = with_cells(rider(places={"home": ["bodyweight"], "gym": ["barbell", "bench", "cable", "bodyweight"]}),
                             Mon="Strength: strength @gym")
        fri = self.day(self.draft(profile, unavailable=["Mon"]), "Fri")
        self.assertEqual((fri["session"], fri["place"]), ("Strength", "gym"))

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


class AfterIllness(Drafting):
    def back(self, profile, unavailable=(), level="normal"):
        state = planner.read_state([], profile, self.bank)
        plan = planner.draft(profile, self.bank, state, [], level, unavailable, dt.date(2026, 11, 2),
                             after_illness=True)
        self.assertEqual(plan["warnings"], [])
        return plan

    def test_an_easy_ride_changes_places_with_the_first_training_day(self):
        plan = self.back(rider())
        self.assertEqual([d["session"] for d in plan["days"]][:4],
                         ["Endurance", "Quality", "Strength", "Quality"])
        self.assertIn("ill", self.day(plan, "Mon")["reason"])
        self.assertIn("Mon", self.day(plan, "Wed")["reason"])

    def test_rest_days_and_unavailable_days_are_not_the_first_training_day(self):
        plan = self.back(rider(), unavailable=["Mon"])
        self.assertEqual(self.day(plan, "Tue")["session"], "Endurance")
        self.assertEqual(sum(d["session"] == "Quality" for d in plan["days"]), 2)
        plan = self.back(with_cells(rider(), Mon="Recovery: rest", Tue="Endurance: ride"))
        self.assertEqual(self.day(plan, "Tue")["session"], "Endurance")
        self.assertNotIn("ill", self.day(plan, "Tue")["reason"])

    def test_with_no_easy_day_to_change_with_it_is_a_walk(self):
        profile = self.example("profile-gym.md")  # no walk or run to swap in on a week of strength
        mon = self.day(self.back(with_cells(profile, Sat="Recovery: rest")), "Mon")
        self.assertEqual((mon["session"], mon["workouts"]), ("Recovery", ["rec-walk"]))
        self.assertIn("dropped", mon["reason"])

    def test_a_class_on_its_day_is_dropped_for_a_walk_but_a_loose_activity_moves(self):
        pilates = [{"id": "pilates", "name": "Pilates", "minutes": "45", "counts_as": "training"}]
        for fixed, there in (({"Mon": "other:pilates @home"}, "Recovery"), ({}, "Endurance")):
            with self.subTest(fixed=fixed):
                plan = self.back(with_cells(rider(other=pilates, availability={"days_per_week": "6", "fixed": fixed}),
                                            Mon="Other: other:pilates"))
                self.assertEqual(self.day(plan, "Mon")["session"], there)
                held = [d["day"] for d in plan["days"] if d["workouts"] == ["other:pilates"]]
                self.assertEqual(held, [] if fixed else ["Wed"])
                if fixed:
                    self.assertEqual(self.day(plan, "Mon")["workouts"], ["rec-walk"])
                    self.assertIn("always on that day", self.day(plan, "Mon")["reason"])
                    self.assertEqual(self.day(plan, "Wed")["session"], "Endurance")

    def test_a_walk_in_the_template_is_the_first_day_back(self):
        plan = self.back(with_cells(rider(), Mon="Recovery: walk"))
        self.assertEqual([d["session"] for d in plan["days"]][:2], ["Recovery", "Quality"])
        self.assertNotIn("ill", self.day(plan, "Tue")["reason"])
        plan = self.back(with_cells(rider(), Mon="Recovery: mobility"))  # not a walk, and no training either
        self.assertEqual(self.day(plan, "Tue")["session"], "Endurance")

    def test_a_week_with_every_day_unavailable_is_just_rest(self):
        self.assertTrue(all(d["workouts"] == [] for d in self.back(rider(), icu.DAYS)["days"]))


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

    def test_a_strength_sessions_swaps_offer_loaded_moves_first(self):
        profile = self.example("profile-gym.md")
        plan = self.draft(profile)
        row = self.day(plan, "Mon")["workouts"]
        push = next(i for i in row if self.bank[i]["pattern"] == "push")
        options = [o["row"]["workouts"][row.index(push)] for o in self.swaps(plan, "Mon", profile, push)]
        kinds = [self.bank[i]["equipment"] for i in options if self.bank[i]["pattern"] == "push"]
        self.assertEqual(kinds, [["dumbbells"], ["bodyweight"], ["bodyweight"]])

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


class FreeChoice(Drafting):
    """choices: anything the athlete could have on a day, whatever the rules say about it."""
    def choices(self, plan, day, profile, records=()):
        state = planner.read_state(list(records), profile, self.bank)
        return planner.choices(plan, day, profile, self.bank, state, list(records))

    @staticmethod
    def holding(options, *ids):
        return next(o for o in options if o["row"]["workouts"] == list(ids))

    def test_a_walk_becomes_vo2max_with_a_warning_for_a_step_above(self):
        profile = with_cells(rider(), Sun="Recovery: walk")
        plan = self.draft(profile)
        before = repr(plan)
        hard = self.choices(plan, "Sun", profile)["hard"]
        own, above = self.holding(hard, "vo2-2"), self.holding(hard, "vo2-4")
        self.assertEqual((own["row"]["session"], own["row"]["day"], own["group"]), ("Quality", "Sun", "vo2max"))
        self.assertEqual((own["own"], above["own"]), (True, False))
        self.assertIn("3 Quality Sessions: a Normal week has at most 2", own["warnings"])
        self.assertFalse(any("above yours" in w for w in own["warnings"]))
        self.assertIn("Sun: vo2-4 is 2 steps above yours", above["warnings"])
        self.assertEqual(repr(plan), before)

    def test_hard_has_every_step_of_every_ladder_the_due_one_first_and_a_test_last(self):
        hard = self.choices(self.draft(rider()), "Tue", rider())["hard"]
        ids = [o["row"]["workouts"][0] for o in hard]
        steps = {i for i, w in self.bank.items() if w["kind"] == "quality" and w["sport"] in ("ride", "run")}
        self.assertEqual(set(ids[:-1]), steps)
        self.assertEqual(len(ids), len(steps) + 1)
        self.assertEqual(ids[:4], ["th-1", "th-2", "th-3", "th-4"])  # Threshold's turn
        self.assertEqual((ids[-1], hard[-1]["group"]), ("ftp-ramp-test", "test"))
        self.assertEqual({i for i, o in zip(ids, hard) if o["own"]}, {"ss-2", "th-2", "vo2-2"})

    def test_a_ladder_the_week_already_has_is_not_the_one_to_preselect(self):
        profile = with_cells(rider(), Sun="Recovery: walk")
        hard = self.choices(self.draft(profile), "Sun", profile)["hard"]
        self.assertEqual(next(o for o in hard if o["own"])["row"]["workouts"], ["vo2-2"])

    def test_a_sport_that_is_not_primary_has_no_own_step_and_runs_without_a_pace_go_by_feel(self):
        run = self.holding(self.choices(self.draft(rider()), "Tue", rider())["hard"], "run-th-4")
        self.assertFalse(run["own"])
        self.assertEqual([w for w in run["warnings"] if "above" in w], [])
        self.assertIn("run-th-4 needs threshold_run_pace in the profile", run["warnings"])

    def test_a_quality_day_becomes_strength(self):
        plan = self.draft(rider())
        alone, paired = self.choices(plan, "Tue", rider())["strength"]
        self.assertEqual({self.bank[i]["sport"] for i in alone["row"]["workouts"]}, {"strength"})
        self.assertEqual((alone["row"]["session"], len(alone["row"]["workouts"]), alone["warnings"]), ("Strength", 6, []))
        sports = [self.bank[i]["sport"] for i in paired["row"]["workouts"]]
        self.assertEqual(sports, ["mobility"] * sports.count("mobility") + ["strength"] * 6)
        self.assertEqual(paired["warnings"], [])
        self.assertEqual(len(self.choices(plan, "Tue", rider(pairings=[]))["strength"]), 1)

    def test_a_rest_day_becomes_a_ride_and_so_does_an_unavailable_one(self):
        profile = self.example("profile.md")
        for unavailable, day in ((), "Mon"), (("Wed",), "Wed"):
            plan = self.draft(profile, "push", unavailable)
            self.assertEqual(self.day(plan, day)["workouts"], [])
            easy = self.choices(plan, day, profile)["easy"]
            sports = [w["id"] for w in self.bank.values() if w["kind"] == "endurance"]
            self.assertEqual(sorted(o["row"]["workouts"][0] for o in easy), sorted(sports))
            ride = self.holding(easy, "end-ride-60")
            self.assertEqual((ride["row"]["session"], ride["group"], ride["own"]), ("Endurance", "ride", False))
            if day == "Mon":
                self.assertIn("no Recovery Day: every week has at least one", ride["warnings"])
                self.assertIn("7 training days: a Push week has 6 for this profile", ride["warnings"])

    def test_workouts_for_another_level_come_after_those_that_fit_with_a_warning(self):
        profile = self.example("profile.md")
        easy = self.choices(self.draft(profile, "light"), "Mon", profile)["easy"]
        long = self.holding(easy, "swim-steady-2500")
        self.assertIn("swim-steady-2500 is for normal/push weeks only", long["warnings"])
        self.assertLess(easy.index(self.holding(easy, "swim-easy-1500")), easy.index(long))
        self.assertEqual(long["row"]["place"], "gym")  # the only Place with a pool

    def test_an_empty_day_can_hold_anything(self):
        profile = {**self.example("profile.md"), "places": {"home": ["bodyweight"], "gym": ["hr-strap"]}}
        plan = self.draft(profile)
        self.assertTrue(self.day(plan, "Sat")["gap"])
        options = self.choices(plan, "Sat", profile)
        self.assertEqual(list(options), ["hard", "easy", "strength", "walk", "rest"])
        self.assertTrue(all(o["row"]["gap"] is None for found in options.values() for o in found))

    def test_a_walk_is_offered_to_everyone_and_nothing_else_without_a_tier_is(self):
        profile = self.example("profile-gym.md")
        plan = self.draft(profile)
        profile["tiers"] = {"strength": "primary"}
        options = self.choices(plan, "Mon", profile)
        self.assertEqual(list(options), ["strength", "walk", "rest"])
        self.assertEqual([o["row"]["workouts"] for o in options["walk"]], [["rec-walk"]])

    def test_an_other_activity_is_recovery_or_training_as_the_profile_counts_it(self):
        profile = self.example("profile-home.md")
        options = self.choices(self.draft(profile), "Sun", profile)
        self.assertEqual({o["row"]["workouts"][0]: o["row"]["session"] for o in options["other"]},
                         {"other:pilates": "Other", "other:yin-yoga": "Recovery"})
        self.assertNotIn("hard", options)
        self.assertNotIn("easy", options)

    def test_an_add_on_stays_unless_the_day_cannot_hold_it(self):
        plan = self.draft(rider())
        addon = self.day(plan, "Wed")["addon"]
        options = self.choices(plan, "Wed", rider())
        for kind in ("hard", "easy", "strength", "walk"):
            for o in options[kind]:
                self.assertEqual((o["row"]["addon"], o["note"]), (addon, None), o["label"])
        self.assertIn("a strength Add-on after a Quality Session", options["hard"][0]["warnings"])
        rest = options["rest"][0]
        self.assertEqual(rest["row"]["addon"], [])
        self.assertIn("a rest day has none", rest["note"])

    def test_a_hard_ride_with_an_extension_is_among_the_options_and_another_step_says_it_goes(self):
        plan = self.draft(rider(), "push")
        self.day(plan, "Tue")["extend"] = ("th-2", 15)
        hard = self.choices(plan, "Tue", rider())["hard"]
        now = self.holding(hard, "th-2")
        self.assertEqual((now["row"]["extend"], now["note"], now["warnings"]), (("th-2", 15), None, []))
        other = self.holding(hard, "th-3")
        self.assertEqual((other["row"]["extend"], other["note"]),
                         (None, "Leaves out the 15 extra easy minutes before the cooldown."))
        self.day(plan, "Tue")["addon"] = ["bird-dog", "dead-bug"]
        self.assertEqual(self.holding(self.choices(plan, "Tue", rider())["hard"], "th-3")["row"]["addon"], ["bird-dog", "dead-bug"])

    def test_an_add_on_is_left_out_where_its_equipment_is_missing_and_that_is_said(self):
        profile = self.example("profile.md")
        plan = self.draft(profile)
        plan["days"][2]["addon"] = ["band-row", "band-squat"]
        swim = self.holding(self.choices(plan, "Wed", profile)["easy"], "swim-easy-1500")
        self.assertEqual((swim["row"]["place"], swim["row"]["addon"]), ("gym", []))
        self.assertIn("Equipment", swim["note"])

    def test_every_starter_profile_at_every_level_gets_only_what_it_can_do(self):
        for name in ("profile.md", "profile-home.md", "profile-gym.md", "profile-riding.md", "profile-walks.md"):
            profile = self.example(name)
            profile["avoid"] = ["bear-crawl", "cat-cow"]
            tiers, places = set(profile["tiers"]) | {"walk", "other"}, icu.places(profile)
            for level in icu.ROUNDS:
                plan = self.draft(profile, level)
                before = repr(plan)
                for i, d in enumerate(plan["days"]):
                    options = self.choices(plan, d["day"], profile)
                    self.assertEqual([k for k in planner.CHOICES if k in options], list(options))
                    self.assertTrue(all(options.values()))
                    for kind, o in ((k, o) for k, found in options.items() for o in found):
                        row = o["row"]
                        workouts = [self.bank[i] for i in icu.row_ids(row) if i in self.bank]
                        with self.subTest(name=name, level=level, day=d["day"], kind=kind, label=o["label"]):
                            self.assertLessEqual({w["sport"] for w in workouts}, tiers)
                            has = places[row["place"] or next(iter(places))]
                            self.assertTrue(all(set(icu.needed_equipment(w)) <= has for w in workouts))
                            self.assertFalse(set(icu.row_ids(row)) & set(profile["avoid"]))
                            self.assertEqual(len(set(icu.row_ids(row))), len(icu.row_ids(row)))
                            days = plan["days"][:i] + [row] + plan["days"][i + 1:]
                            fm = {"week": plan["week"], "level": level}
                            self.assertEqual(icu.check_week(fm, days, planner.Week(profile, self.bank, {}, [], level).bank,
                                                            profile)[1], [])  # no errors: it can be saved
                self.assertEqual(repr(plan), before)


class EditingExercises(Drafting):
    """Add-ons and single Exercises that come and go, wherever the athlete wants them."""
    def ask(self, what, plan, day, *more, profile=None, records=()):
        profile = profile or rider()
        state = planner.read_state(list(records), profile, self.bank)
        return what(plan, day, *more, profile, self.bank, state, list(records))

    def patterns(self, ids):
        return [self.bank[i]["pattern"] for i in ids]

    def with_day(self, plan, row):
        return dict(plan, days=[row if d["day"] == row["day"] else d for d in plan["days"]])

    def test_either_kind_of_add_on_after_a_hard_ride_and_only_strength_warns(self):
        plan = self.draft(rider())
        before = repr(plan)
        strength, mobility = self.ask(planner.addons, plan, "Tue")
        self.assertEqual((strength["kind"], mobility["kind"]), ("strength", "mobility"))
        self.assertEqual(strength["warnings"], ["a strength Add-on after a Quality Session"])
        self.assertEqual(mobility["warnings"], [])
        for o in (strength, mobility):
            self.assertEqual(o["row"]["workouts"], self.day(plan, "Tue")["workouts"])
            self.assertIn(len(o["row"]["addon"]), (2, 3))
        self.assertEqual(set(self.patterns(mobility["row"]["addon"])), {"mobility"})
        self.assertNotIn("mobility", self.patterns(strength["row"]["addon"]))
        self.assertEqual(repr(plan), before)

    def test_an_add_on_starts_with_what_the_week_lacks(self):
        profile = with_cells(rider(), Mon="Recovery: mobility", Wed="Endurance: ride")
        plan = self.draft(profile)
        self.day(plan, "Thu")["addon"] = ["kb-goblet-squat", "kb-swing", "push-up"]
        strength = self.ask(planner.addons, plan, "Sat", profile=profile)[0]
        self.assertEqual(set(self.patterns(strength["row"]["addon"])), {"pull", "carry", "core"})
        for d in plan["days"]:
            if d["session"] == "Recovery":
                d["workouts"] = ["hip-90-90", "cat-cow", "calf-stretch"]
        mobility = self.ask(planner.addons, plan, "Sat", profile=profile)[1]
        self.assertEqual({self.bank[i]["area"] for i in mobility["row"]["addon"][:2]}, {"hamstrings", "shoulders"})

    def test_an_add_on_has_nothing_the_session_already_has(self):
        plan = self.draft(rider())
        for day in ("Mon", "Fri"):
            for o in self.ask(planner.addons, plan, day):
                self.assertFalse(set(o["row"]["addon"]) & set(o["row"]["workouts"]))

    def test_only_a_tiered_kind_is_offered_and_only_where_one_can_go(self):
        plan, profile = self.draft(rider()), rider()
        self.assertEqual(self.ask(planner.addons, plan, "Wed"), [])  # it has one
        rest = dict(self.day(plan, "Sun"), workouts=[])
        self.assertEqual(self.ask(planner.addons, self.with_day(plan, rest), "Sun"), [])
        del profile["tiers"]["strength"]
        self.assertEqual([o["kind"] for o in self.ask(planner.addons, plan, "Tue", profile=profile)], ["mobility"])
        profile["avoid"] = [i for i, w in self.bank.items() if icu.is_mobility(w)]
        self.assertEqual(self.ask(planner.addons, plan, "Tue", profile=profile), [])

    def test_a_strength_add_on_on_a_walk_day_is_one_more_training_day(self):
        plan = self.draft(with_cells(rider(), Sun="Recovery: walk"))
        strength, mobility = self.ask(planner.addons, plan, "Sun")
        self.assertEqual(mobility["warnings"], [])
        self.assertIn("6 training days: a Normal week has 5 for this profile", strength["warnings"])

    def test_the_exercises_to_add_begin_with_a_pattern_the_week_lacks(self):
        profile = with_cells(rider(), Wed="Endurance: ride")
        plan = self.draft(profile)
        mon = self.day(plan, "Mon")
        mon["workouts"] = [i for i in mon["workouts"] if self.bank[i]["pattern"] != "carry"]
        options = self.ask(planner.additions, plan, "Mon", "workouts", "strength", profile=profile)
        new = [o["row"]["workouts"][-1] for o in options]
        self.assertEqual(options[0]["row"]["workouts"][:-1], mon["workouts"])
        self.assertEqual(self.patterns(new)[0], "carry")
        self.assertEqual({o["lacking"] for o, p in zip(options, self.patterns(new)) if p == "carry"}, {True})
        self.assertFalse(any(o["lacking"] for o, p in zip(options, self.patterns(new)) if p != "carry"))
        self.assertFalse(set(new) & set(mon["workouts"]))
        self.assertNotIn("mobility", self.patterns(new))
        firsts = [p for o, p in zip(options, self.patterns(new)) if o["first"]]
        self.assertEqual(sorted(firsts), sorted(icu.STRENGTH_PATTERNS))  # one of each to begin with

    def test_a_mobility_exercise_joins_the_mobility_and_not_the_strength_after_it(self):
        plan = self.draft(rider())
        mon = self.day(plan, "Mon")
        n = sum(icu.is_mobility(self.bank[i]) for i in mon["workouts"])
        row = self.ask(planner.additions, plan, "Mon", "workouts", "mobility")[0]["row"]
        self.assertTrue(icu.is_mobility(self.bank[row["workouts"][n]]))
        self.assertEqual(row["workouts"][:n] + row["workouts"][n + 1:], mon["workouts"])

    def test_only_a_composed_block_takes_another_exercise(self):
        plan = self.draft(rider())
        for day, field, kind in (("Tue", "workouts", "strength"), ("Tue", "addon", "strength"), ("Wed", "addon", "mobility"),
                                 ("Wed", "done", "strength")):
            with self.subTest(day=day, field=field), self.assertRaises(icu.PlanError):
                self.ask(planner.additions, plan, day, field, kind)

    def test_the_last_exercise_of_an_add_on_takes_the_add_on_with_it(self):
        row = self.day(self.draft(rider()), "Wed")
        for i in list(row["addon"]):
            row = planner.without(row, self.bank, i)
        self.assertEqual((row["addon"], row["workouts"] != []), ([], True))
        self.assertIn("You removed the Add-on.", row["reason"])
        self.assertNotIn("Add-on for", row["reason"])

    def test_a_sessions_last_exercise_stays(self):
        mon = self.day(self.draft(rider()), "Mon")
        mobility = [i for i in mon["workouts"] if icu.is_mobility(self.bank[i])]
        strength = [i for i in mon["workouts"] if i not in mobility]
        row = mon
        for i in mobility + strength[:-1]:  # mobility can go from a Strength Session altogether
            row = planner.without(row, self.bank, i)
        self.assertEqual(row["workouts"], strength[-1:])
        self.assertIsNone(planner.without(row, self.bank, strength[-1]))
        both = dict(mon, workouts=[mobility[0], strength[0]])  # mobility alone is no Strength Session
        self.assertIsNone(planner.without(both, self.bank, strength[0]))

    def test_a_change_and_its_opposite_leave_no_trace_in_the_reason(self):
        plan = self.draft(rider())
        tue = self.day(plan, "Tue")
        added = self.ask(planner.addons, plan, "Tue")[1]["row"]
        self.assertIn("You added a mobility Add-on for ", added["reason"])
        self.assertEqual(planner.without(added, self.bank)["reason"], tue["reason"])
        fewer = planner.without(added, self.bank, added["addon"][0])
        self.assertIn(" from the Add-on.", fewer["reason"])
        self.assertEqual(planner.without(fewer, self.bank)["reason"], tue["reason"])
        wed = self.day(plan, "Wed")
        more = self.ask(planner.additions, plan, "Wed", "addon", "strength")[0]["row"]
        self.assertIn(f"You added {self.bank[more['addon'][-1]]['name']} to the Add-on.", more["reason"])
        self.assertEqual(planner.without(more, self.bank, more["addon"][-1])["reason"], wed["reason"])
        gone = planner.without(more, self.bank)["reason"]
        self.assertTrue(gone.endswith("You removed the Add-on."))
        self.assertNotIn("You added", gone)


class Moving(Drafting):
    def move(self, plan, day, to, profile=None):
        moved = planner.move(plan, day, to, profile or rider(), self.bank)
        rows = {d["day"]: d for d in moved["rows"]}
        return moved, dict(plan, days=[rows.get(d["day"], d) for d in plan["days"]])

    def test_the_two_days_change_places_and_it_says_so(self):
        plan = self.draft(rider())
        before = repr(plan)
        moved, after = self.move(plan, "Wed", "Sun")
        self.assertEqual([(d["day"], d["date"]) for d in moved["rows"]],
                         [("Wed", dt.date(2026, 11, 4)), ("Sun", dt.date(2026, 11, 8))])
        for field in ("session", "workouts", "addon", "alternative"):
            self.assertEqual(self.day(after, "Sun")[field], self.day(plan, "Wed")[field])
            self.assertEqual(self.day(after, "Wed")[field], self.day(plan, "Sun")[field])
        self.assertEqual(moved["note"], "Wed's Endurance Session (Endurance 60: with openers) moves to Sun, "
                                        "and Sun's Mobility Session moves to Wed.")
        self.assertIn("You moved this from Wed.", self.day(after, "Sun")["reason"])
        self.assertEqual(moved["warnings"], [])
        self.assertEqual(repr(plan), before)

    def test_a_rest_day_is_named(self):
        profile = with_cells(rider(), Sun="Recovery: rest")
        moved, _ = self.move(self.draft(profile), "Tue", "Sun", profile)
        self.assertRegex(moved["note"], r"^Tue's Quality Session \(Threshold 2.*\) moves to Sun, "
                                        "and Sun's rest day moves to Tue.$")

    def test_only_the_warnings_it_adds_come_back(self):
        plan = self.draft(rider())
        plan["days"][2]["workouts"] = ["end-ride-50"]  # too short for a Normal week already
        self.assertEqual(self.move(plan, "Wed", "Sun")[0]["warnings"], [])
        self.assertEqual(self.move(plan, "Tue", "Wed")[0]["warnings"],
                         ["Quality Sessions on consecutive days: Wed and Thu"])

    def test_a_place_and_an_extension_travel_with_the_session(self):
        profile = self.example("profile.md")
        _, after = self.move(self.draft(profile), "Sat", "Fri", profile)
        self.assertEqual([self.day(after, d)["place"] for d in ("Fri", "Sat")], ["gym", None])
        plan = self.draft(rider(), "push")
        plan["days"][1]["extend"] = ("th-2", 10)
        self.assertEqual(self.day(self.move(plan, "Tue", "Sun")[1], "Sun")["extend"], ("th-2", 10))

    def test_moving_it_on_names_only_the_last_day(self):
        _, once = self.move(self.draft(rider()), "Wed", "Sun")
        _, twice = self.move(once, "Sun", "Fri")
        self.assertEqual(self.day(twice, "Fri")["reason"].count("You moved this"), 1)

    def test_what_cannot_move_is_an_error(self):
        plan = self.draft(rider())
        for day, to, why in (("Tue", "Tue", "already"), ("Tue", "Someday", "unknown day")):
            with self.subTest(to=to), self.assertRaisesRegex(icu.PlanError, why):
                self.move(plan, day, to)
        plan["days"][0]["done"] = "✓"
        for day, to in (("Mon", "Tue"), ("Tue", "Mon")):
            with self.assertRaisesRegex(icu.PlanError, "Mon.*Done"):
                self.move(plan, day, to)

    def test_a_record_read_from_disk_works_as_the_plan(self):
        profile, last = self.example("profile.md"), planner.read_record(EXAMPLE_WEEK)
        for d in last["days"]:
            d["done"] = ""
        moved, after = self.move(last, "Tue", "Sun", profile)
        self.assertEqual(self.day(after, "Sun")["workouts"], ["th-2"])
        self.assertEqual(moved["warnings"], [])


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

    def test_after_illness(self):
        out = self.run_draft("--after-illness", "--level", "push", "--start", "2026-11-02")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(out.stdout, r"Tue 11-03  Endurance")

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
