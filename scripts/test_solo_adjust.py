"""Tests for the solo page's Adjustment (solo_adjust.py), over HTTP on 127.0.0.1. Run with:
python3 -m unittest discover -s scripts (on Windows: py -m unittest discover -s scripts)

The week is examples/2026-W44.md before its Check-in. Nothing reaches intervals.icu."""
import datetime as dt
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import planner  # noqa: E402
import test_solo  # noqa: E402
from test_icu import EXAMPLES  # noqa: E402

WEDNESDAY = dt.date(2026, 10, 28)


class Adjusting(test_solo.Page):
    """The triathlete, on the Wednesday of a planned week: Tuesday was Threshold, today is an easy
    ride with an Add-on, then a Tempo run, rest, a swim at the gym and an easy run."""
    today = WEDNESDAY

    def open(self):
        """(request, view): the request holds the week's rows, ready for the next one."""
        view = self.post("/api/adjust/open")
        return {"week": view["week"], "version": view["version"], "ill": [], "days": [d["row"] for d in view["days"]]}, view

    @staticmethod
    def by_day(view):
        return {d["day"]: d for d in view["days"]}

    @staticmethod
    def put(body, *rows):
        new = {r["day"]: r for r in rows}
        return {**body, "days": [new.get(r["day"], r) for r in body["days"]]}

    def moved(self, body, day, to):
        options = self.post("/api/adjust/moves", {**body, "day": day})["options"]
        return self.put(body, *next(o for o in options if o["day"] == to)["rows"])

    def rested(self, body, view, *days):
        return self.put(body, *(self.by_day(view)[d]["rest"] for d in days))

    def plan(self):
        return {d["day"]: d for d in icu.parse_week(self.last)[1]}

    def adjustments(self):
        text = self.last.read_text(encoding="utf-8")
        return re.search(r"^## Adjustments\n\n(.*?)\n\n## Review", text, re.S | re.M)[1].splitlines()

    @staticmethod
    def texts(view):
        return " ".join(w["text"] for w in view["warnings"])


class Opening(Adjusting):
    def test_the_current_week_opens_with_only_today_onward_to_change(self):
        _, view = self.open()
        self.assertEqual((view["week"], view["dates"]), ("2026-W44", "Monday 26 October to Sunday 1 November"))
        self.assertEqual([d["day"] for d in view["days"] if d["open"]], ["Wed", "Thu", "Fri", "Sat", "Sun"])
        self.assertEqual([d["day"] for d in view["days"] if d["today"]], ["Wed"])
        self.assertEqual(view["changes"], [])

    def test_a_day_with_a_done_value_is_read_only_too(self):
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(re.sub(r"(\| Sun .*\|)[^|]*\|$", r"\1 ✓ |", text, flags=re.M), encoding="utf-8")
        day = self.by_day(self.open()[1])["Sun"]
        self.assertFalse(day["open"])
        self.assertIn("Done", day["summary"])

    def test_without_a_record_for_this_week_there_is_nothing_to_open(self):
        self.today = dt.date(2026, 11, 3)
        self.assertIsNone(self.post("/api/adjust/open")["week"])

    def test_on_a_sunday_both_the_week_and_the_check_in_are_there(self):
        self.today = dt.date(2026, 11, 1)
        self.assertEqual([d["day"] for d in self.open()[1]["days"] if d["open"]], ["Sun"])
        start = self.post("/api/start")
        self.assertEqual((start["target"]["week"], start["target"]["saved"], start["last"]["week"]),
                         ("2026-W45", False, "2026-W44"))


    def test_a_workout_the_bank_no_longer_has_does_not_stop_the_page(self):
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(text.replace("run-tempo-2 ", "retired-one "), encoding="utf-8")
        body, view = self.open()
        self.assertTrue(any(w["error"] and "Thu" in w["days"] for w in view["warnings"]))
        self.post("/api/adjust/swaps", {**body, "day": "Thu"})
        self.post("/api/adjust/kinds", {**body, "day": "Thu"})
        self.post("/api/adjust/moves", {**body, "day": "Thu"})
        self.post("/api/adjust/save", self.rested(body, view, "Thu"))
        self.assertEqual(self.plan()["Thu"]["workouts"], [])

    def test_a_workout_the_bank_no_longer_has_is_named_in_plain_words(self):
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(text.replace("run-easy-strides", "run-easy-gone"), encoding="utf-8")
        self.assertIn("Sunday: “run-easy-gone” isn't in the Workout Bank any more.", self.texts(self.open()[1]))


class Changing(Adjusting):
    def test_a_session_moves_only_to_days_that_can_still_change(self):
        body, _ = self.open()
        options = self.post("/api/adjust/moves", {**body, "day": "Thu"})["options"]
        self.assertEqual([o["day"] for o in options], ["Wed", "Fri", "Sat", "Sun"])
        self.assertIn("hard days in a row", " ".join(options[0]["warnings"]))  # next to Tuesday's
        self.post("/api/adjust/moves", {**body, "day": "Mon"}, status=409)

    def test_a_swap_is_offered_as_at_the_check_in(self):
        body, _ = self.open()
        options = self.post("/api/adjust/swaps", {**body, "day": "Wed"})["options"]
        self.assertTrue(options)
        view = self.post("/api/adjust/week", self.put(body, options[0]["row"]))
        self.assertEqual(self.by_day(view)["Wed"]["title"], options[0]["title"])
        self.assertEqual([c["day"] for c in view["changes"]], ["Wed"])
        self.post("/api/adjust/swaps", {**body, "day": "Tue"}, status=409)

    def test_swaps_are_offered_when_the_records_cannot_say_where_the_steps_are(self):
        path = self.dir / "weeks" / "2026-W43.md"
        path.write_text(path.read_text(encoding="utf-8").partition("## Next")[0], encoding="utf-8")
        body, _ = self.open()
        self.assertTrue(self.post("/api/adjust/swaps", {**body, "day": "Thu"})["options"])

    def test_an_easy_session_can_become_its_alternative(self):
        body, view = self.open()
        days = self.by_day(view)
        self.assertEqual(days["Wed"]["swapTo"]["row"]["workouts"], ["run-easy-8-10"])
        self.assertIsNone(days["Thu"]["swapTo"])
        self.assertIsNone(days["Fri"]["rest"])  # it's rest already
        self.post("/api/adjust/save", self.put(body, days["Wed"]["swapTo"]["row"]))
        self.assertEqual(self.plan()["Wed"]["workouts"], ["run-easy-8-10"])
        self.assertEqual(self.adjustments()[-1], "- 10-28: end-ride-60 → run-easy-8-10")

    def test_a_change_taken_back_is_no_change(self):
        body, _ = self.open()
        there = self.moved(body, "Thu", "Sat")
        self.assertEqual(len(self.post("/api/adjust/week", there)["changes"]), 1)
        back = self.moved(there, "Sat", "Thu")
        self.assertEqual(self.post("/api/adjust/week", back)["changes"], [])
        self.assertIn("Nothing", self.post("/api/adjust/save", back, status=422)["error"])

    def test_a_dropped_hard_session_is_called_lighter_and_the_level_stays(self):
        body, view = self.open()
        self.assertIsNone(view["lighter"])
        self.assertIsNone(self.post("/api/adjust/week", self.moved(body, "Thu", "Sat"))["lighter"])
        rest = self.rested(body, view, "Thu")
        self.assertIn("1 hard Session instead of 2", self.post("/api/adjust/week", rest)["lighter"])
        self.post("/api/adjust/save", rest)
        self.assertEqual(planner.read_record(self.last)["level"], "normal")

    def test_a_strength_add_on_counts_as_a_training_day_and_a_mobility_one_does_not(self):
        body, view = self.open()
        rest = self.rested(body, view, "Wed")
        self.assertIn("4 training days instead of 5", self.post("/api/adjust/week", rest)["lighter"])
        friday = dict(self.by_day(view)["Fri"]["row"], workouts=["rec-walk"])
        moved = self.put(rest, dict(friday, addon=["cat-cow", "couch-stretch"]))
        self.assertIn("4 training days instead of 5", self.post("/api/adjust/week", moved)["lighter"])
        moved = self.put(rest, dict(friday, addon=["push-up", "dead-bug"]))
        self.assertIsNone(self.post("/api/adjust/week", moved)["lighter"])

    def test_each_kind_of_add_on_is_shown_with_its_own_rounds_and_name(self):
        body, view = self.open()
        thursday = self.by_day(view)["Thu"]["row"]
        for addon, title, rounds, said in ((["cat-cow", "couch-stretch"], "Straight after: Mobility Add-on", 2, "of mobility"),
                                           (["push-up", "dead-bug"], "Straight after: Strength Add-on", 3, "of strength")):
            with self.subTest(addon=addon):
                day = self.by_day(self.post("/api/adjust/week", self.put(body, dict(thursday, addon=addon))))["Thu"]
                part = day["parts"][-1]
                self.assertEqual((part["title"], part["rounds"], part["mobility"]), (title, rounds, rounds == 2))
                self.assertRegex(day["summary"], rf"plus about \d+ min {said}$")

    def test_the_new_warnings_are_in_plain_words(self):
        body, view = self.open()
        days = self.by_day(view)
        def said(day, **row):
            return self.texts(self.post("/api/adjust/week", self.put(body, dict(days[day]["row"], **row))))
        strength, mobility = ["push-up", "dead-bug"], ["cat-cow", "couch-stretch"]
        self.assertIn("Thursday: Strength exercises after a hard Session make a hard day harder.", said("Thu", addon=strength))
        self.assertNotIn("Thursday", said("Thu", addon=mobility))
        self.assertIn("Friday: A rest day has nothing after it.", said("Fri", addon=mobility))
        self.assertIn("Wednesday: An Add-on is either strength or mobility, not both.", said("Wed", addon=["push-up", "cat-cow"]))
        self.assertIn("That makes 6 training days. A Normal week has 5 for you.",
                      said("Fri", workouts=["rec-walk"], addon=strength))

    def test_a_step_above_your_own_warns_while_the_day_can_still_change(self):
        body, view = self.open()
        thursday = dict(self.by_day(view)["Thu"]["row"], workouts=["run-tempo-3"])
        week = self.post("/api/adjust/week", self.put(body, thursday))
        self.assertRegex(self.texts(week), r"Thursday: Run Tempo 3.* is one step above yours, ")
        self.assertNotIn("above yours", self.texts(view))
        self.last.write_text(self.last.read_text(encoding="utf-8").replace("run-tempo-2", "run-tempo-3"), encoding="utf-8")
        self.assertIn("above yours", self.texts(self.open()[1]))
        self.today = dt.date(2026, 10, 30)
        self.assertNotIn("above yours", self.texts(self.open()[1]))

    def test_the_first_day_back_with_a_strength_add_on(self):
        body, view = self.open()
        easy = self.moved(self.rested(body, view, "Wed"), "Thu", "Sun")  # Thursday is an easy run now
        thursday = dict(self.by_day(view)["Thu"]["row"], session="Recovery", extend=None)
        mobility = ["hip-90-90", "cat-cow", "thread-the-needle", "ankle-knee-to-wall", "hamstring-fold", "wall-slide"]
        strength = ["push-up", "dead-bug"]
        for workouts, addon, warned in ((mobility, [], False), (mobility, ["couch-stretch", "open-book"], False),
                                        (mobility, strength, True), (["rec-walk"], strength, False)):
            with self.subTest(workouts=workouts, addon=addon):
                week = self.put(easy, dict(thursday, workouts=workouts, addon=addon))
                said = self.texts(self.post("/api/adjust/week", {**week, "ill": ["Wed"]}))
                self.assertEqual("Thursday: This is your first training day after being ill" in said, warned)

    def test_after_an_ill_day_the_first_day_back_is_an_easy_one(self):
        body, view = self.open()
        rest = self.rested(body, view, "Wed")
        got = self.post("/api/adjust/week", rest)
        self.assertEqual([d["day"] for d in got["days"] if d["askIll"]], ["Wed"])  # not Friday's planned rest
        self.assertNotIn("being ill", self.texts(got))
        got = self.post("/api/adjust/week", {**rest, "ill": ["Wed"]})
        self.assertIn("being ill", self.texts(got))
        easy = self.moved(rest, "Thu", "Sun")
        self.assertNotIn("being ill", self.texts(self.post("/api/adjust/week", {**easy, "ill": ["Wed"]})))

    def test_a_walk_after_an_ill_day_is_the_first_day_back(self):
        body, view = self.open()
        rest = {**self.rested(body, view, "Wed"), "ill": ["Wed"]}
        options = self.post("/api/adjust/swaps", {**rest, "day": "Thu"})["options"]
        walk = next(o for o in options if o["row"]["workouts"] == ["rec-walk"])
        self.assertNotIn("being ill", " ".join(walk["warnings"]))
        moved = self.put(self.moved(rest, "Thu", "Fri"), dict(walk["row"]))
        got = self.post("/api/adjust/week", moved)
        self.assertEqual(self.by_day(got)["Fri"]["session"], "Quality")
        self.assertNotIn("being ill", self.texts(got))

    def test_an_ill_day_still_counts_the_next_time_the_page_opens(self):
        body, view = self.open()
        self.post("/api/adjust/save", {**self.rested(body, view, "Wed"), "ill": ["Wed"], "reasons": {"Wed": "a cold"}})
        self.assertEqual(self.adjustments()[-1], "- 10-28: end-ride-60 → rest (ill, a cold)")
        self.today = dt.date(2026, 10, 29)
        self.assertIn("being ill", self.texts(self.open()[1]))

    def kinds(self, body, day):
        return {k["id"]: k for k in self.post("/api/adjust/kinds", {**body, "day": day})["options"]}

    def test_any_day_that_can_change_can_become_any_kind(self):
        body, _ = self.open()
        for day in ("Wed", "Thu", "Fri", "Sat", "Sun"):
            for kind, k in self.kinds(body, day).items():
                with self.subTest(day=day, kind=kind):
                    option = next((o for o in k["options"] if not o["now"]), None)
                    if option:
                        view = self.post("/api/adjust/week", self.put(body, option["row"]))
                        self.assertFalse([w for w in view["warnings"] if w["error"]])
                        self.assertEqual([c["day"] for c in view["changes"]], [day])
        self.post("/api/adjust/kinds", {**body, "day": "Tue"}, status=409)

    def test_a_free_choice_is_logged_as_a_swap_and_called_harder(self):
        body, _ = self.open()
        hard = self.kinds(body, "Fri")["hard"]
        own = hard["options"][hard["start"]]
        self.assertTrue(own["own"])
        week = self.put(body, own["row"])
        view = self.post("/api/adjust/week", week)
        self.assertIn("3 hard Sessions instead of 2 and 6 training days instead of 5", view["harder"])
        self.assertIsNone(view["lighter"])
        self.assertTrue(self.by_day(view)["Fri"]["reason"].startswith("You chose this instead of Rest."))
        self.post("/api/adjust/save", week)
        self.assertEqual(self.adjustments()[-1], f"- 10-30: rest → {own['row']['workouts'][0]}")
        self.assertEqual(planner.read_record(self.last)["level"], "normal")

    def test_a_week_with_more_hard_days_but_fewer_training_days_is_only_called_harder(self):
        body, view = self.open()
        hard = self.kinds(body, "Wed")["hard"]
        week = self.put(self.rested(body, view, "Sat"), hard["options"][hard["start"]]["row"])
        view = self.post("/api/adjust/week", week)
        self.assertIn("3 hard Sessions instead of 2.", view["harder"])
        self.assertIsNone(view["lighter"])

    def test_a_step_above_your_own_is_said_once(self):
        body, _ = self.open()
        above = next(o for o in self.kinds(body, "Fri")["hard"]["options"] if o["row"]["workouts"] == ["th-4"])
        self.assertEqual(sum("above yours" in w for w in above["warnings"]), 1)


class EditExercises(Adjusting):
    """Add-ons and single Exercises, as at the Check-in, and how each is logged."""
    def setUp(self):
        super().setUp()
        self.body, view = self.open()
        self.addon = self.by_day(view)["Wed"]["row"]["addon"]

    def ask(self, what, day, status=200, **more):
        return self.post(f"/api/adjust/{what}", {**self.body, "day": day, **more}, status)

    def change(self, row):
        """The changed day, and the week, after putting `row` in it."""
        self.body = self.put(self.body, row)
        view = self.post("/api/adjust/week", self.body)
        return self.by_day(view)[row["day"]], view

    def logged(self):
        self.post("/api/adjust/save", self.body)
        return self.adjustments()[-1]

    def name(self, i):
        return icu.load_bank()[i]["name"]

    def test_only_a_day_that_can_change_can_be_edited(self):
        view = self.open()[1]
        self.assertEqual([d["day"] for d in view["days"] if "edits" in d], ["Wed", "Thu", "Fri", "Sat", "Sun"])
        self.ask("addons", "Tue", status=409)
        self.ask("exercises", "Mon", status=409, block="addon-strength")
        self.ask("swaps", "Wed", status=422, exercise=5)

    def test_an_exercise_is_swapped_and_logged(self):
        old = self.addon[1]
        option = self.ask("swaps", "Wed", exercise=old)["options"][0]
        self.assertTrue(option["same"])
        new = option["row"]["addon"][1]
        day, view = self.change(option["row"])
        self.assertIn(f"You swapped {self.name(old)} for {self.name(new)}.", day["reason"])
        self.assertEqual(view["changes"][0]["text"],
                         f"Wednesday: {day['title']}, with {self.name(new)} instead of {self.name(old)}")
        self.assertRegex(self.logged(), rf"^- 10-28: \S+, with {new} instead of {old}$")

    def test_an_exercise_is_added_and_another_removed(self):
        option = self.ask("exercises", "Wed", block="addon-strength")["options"][0]
        new = option["row"]["addon"][-1]
        day, view = self.change(option["row"])
        self.assertEqual(view["changes"][0]["text"], f"Wednesday: {day['title']}, with {self.name(new)}")
        day, view = self.change(day["edits"]["without"][self.addon[0]])
        self.assertEqual(day["row"]["addon"], [*self.addon[1:], new])
        self.assertRegex(self.logged(), rf"^- 10-28: \S+, with {new} instead of {self.addon[0]}$")
        self.assertEqual(self.plan()["Wed"]["addon"], [*self.addon[1:], new])

    def test_an_add_on_is_removed(self):
        day, view = self.change(self.by_day(self.open()[1])["Wed"]["edits"]["withoutAddon"])
        self.assertEqual(view["changes"][0]["text"], f"Wednesday: {day['title']}, without the Add-on")
        self.assertRegex(self.logged(), r"^- 10-28: \S+, without the Add-on$")
        self.assertEqual(self.plan()["Wed"]["addon"], [])

    def test_an_add_on_is_added_after_a_hard_session(self):
        strength = self.ask("addons", "Thu")["options"]
        self.assertEqual([o["title"] for o in strength], ["Strength"])  # mobility isn't tiered
        self.assertIn("make a hard day harder", " ".join(strength[0]["warnings"]))
        day, view = self.change(strength[0]["row"])
        self.assertEqual(view["changes"][0]["text"], f"Thursday: {day['title']}, with a strength Add-on")
        self.assertIsNone(view["harder"])  # it was a training day already
        self.assertEqual(self.logged(), f"- 10-29: run-tempo-2, with the Add-on {', '.join(day['row']['addon'])}")

    def test_an_add_on_on_a_rest_day_is_removed(self):
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(re.sub(r"(\| Fri [^|]*\|[^|]*\| Recovery\s*\|[^|]*\|)[^|]*\|", r"\1 cat-cow, open-book |", text), encoding="utf-8")
        self.body, view = self.open()
        friday = self.by_day(view)["Fri"]
        self.assertEqual([m["id"] for m in friday["parts"][0]["exercises"]], ["cat-cow", "open-book"])
        _, view = self.change(friday["edits"]["withoutAddon"])
        self.assertEqual(view["changes"][0]["text"], "Friday: Rest, without the Add-on")
        self.assertEqual(self.logged(), "- 10-30: rest, without the Add-on")
        self.assertEqual([d["ill"] for d in self.open()[1]["days"]], [False] * 7)

    def test_a_session_and_its_add_on_changed_together_are_one_line(self):
        option = next(o for o in self.ask("swaps", "Wed")["options"] if o["row"]["workouts"] == ["run-easy-8-10"])
        day, _ = self.change(option["row"])
        _, view = self.change(day["edits"]["withoutAddon"])
        self.assertRegex(view["changes"][0]["text"], r"^Wednesday: .+ becomes Easy run 8–10 km, without the Add-on$")
        self.assertRegex(self.logged(), r"^- 10-28: \S+ → run-easy-8-10, without the Add-on$")

    def test_a_new_session_with_a_new_add_on_says_both_before_it_is_saved(self):
        walk = next(k for k in self.ask("kinds", "Thu")["options"] if k["id"] == "walk")["options"][0]
        self.change(walk["row"])
        _, view = self.change(self.ask("addons", "Thu")["options"][0]["row"])
        self.assertRegex(view["changes"][0]["text"], r"^Thursday: .+ becomes Walk, with a strength Add-on$")
        self.assertRegex(self.logged(), r"^- 10-29: run-tempo-2 → rec-walk, with the Add-on ")

    def lose(self, old, new):
        """Write something in the week's Record that the Bank or the profile doesn't have."""
        self.last.write_text(re.sub(old, new, self.last.read_text(encoding="utf-8")), encoding="utf-8")
        self.body, view = self.open()
        return view

    def errors(self, view, day):
        return [w["text"] for w in view["warnings"] if w["error"] and day in w["days"]]

    def test_editing_an_add_on_leaves_a_workout_the_bank_has_lost(self):
        was = self.errors(self.lose("run-tempo-2 ", "retired-one "), "Thu")
        self.assertEqual(len(was), 1)
        day, view = self.change(self.ask("addons", "Thu")["options"][0]["row"])
        self.assertEqual((day["row"]["workouts"], self.errors(view, "Thu")), (["retired-one"], was))
        for what, more in (("exercises", dict(block="addon-strength")), ("swaps", dict(exercise=day["row"]["addon"][0]))):
            with self.subTest(what):
                row = self.ask(what, "Thu", **more)["options"][0]["row"]
                self.assertNotEqual(row["addon"], day["row"]["addon"])
                self.assertEqual(row["workouts"], ["retired-one"])

    def test_editing_an_add_on_leaves_its_exercise_the_bank_has_lost(self):
        self.lose(self.addon[0], "retired-move")
        for what, more in (("exercises", dict(block="addon-strength")), ("swaps", dict(exercise=self.addon[1]))):
            with self.subTest(what):
                self.assertEqual(self.ask(what, "Wed", **more)["options"][0]["row"]["addon"][0], "retired-move")

    def test_another_session_leaves_the_add_on_as_it_is(self):
        self.lose(self.addon[0], "retired-move")
        addon = ["retired-move", *self.addon[1:]]
        easy = next(k for k in self.ask("kinds", "Wed")["options"] if k["id"] == "easy")["options"]
        self.assertEqual(next(o for o in easy if o["group"] == "Ride")["row"]["addon"], addon)
        swap = next(o for o in self.ask("swaps", "Wed")["options"] if o["row"]["session"] == "Endurance")
        self.assertEqual(swap["row"]["addon"], addon)

    def test_editing_an_add_on_leaves_a_place_the_profile_has_lost(self):
        was = self.errors(self.lose(r"\| Endurance  ( *)\| end-ride-60", r"| Endurance @moon\1| end-ride-60"), "Wed")
        self.assertEqual(len(was), 1)
        for what, more in (("exercises", dict(block="addon-strength")), ("swaps", dict(exercise=self.addon[0]))):
            with self.subTest(what):
                row = self.ask(what, "Wed", **more)["options"][0]["row"]
                self.assertEqual(row["place"], "moon")
                view = self.post("/api/adjust/week", self.put(self.body, row))
                self.assertEqual(self.errors(view, "Wed"), was)
        bare = self.by_day(self.open()[1])["Wed"]["edits"]["withoutAddon"]
        self.body = self.put(self.body, bare)
        self.assertEqual(self.ask("addons", "Wed")["options"][0]["row"]["place"], "moon")


class StrengthWeek(Adjusting):
    """A week of strength and mobility at home, on its Monday."""
    profile, today = "profile-home.md", dt.date(2026, 11, 2)

    def records(self):
        self.last = self.unreviewed("profile-home-2026-W45.md", "2026-W45.md")

    def test_exercises_of_a_session_come_and_go(self):
        body, view = self.open()
        day = next(d for d in view["days"] if d["session"] == "Strength")
        ids = day["row"]["workouts"]
        view = self.post("/api/adjust/week", self.put(body, day["edits"]["without"][ids[0]]))
        self.assertRegex(view["changes"][0]["text"], rf"^{day['name']}: Mobility, then strength, without \w")
        body = self.put(body, day["edits"]["without"][ids[0]])
        self.post("/api/adjust/save", body)
        self.assertEqual(self.plan()[day["day"]]["workouts"], ids[1:])
        self.assertIn(f"\n- {day['date'][5:]}: Mobility, Strength, without {ids[0]}\n", self.last.read_text(encoding="utf-8"))

    def test_a_rest_day_that_becomes_mobility_is_another_session(self):
        body, view = self.open()
        day = next(d for d in view["days"] if d["session"] == "Recovery" and d["look"] == "mobility")
        ids = day["row"]["workouts"]
        rest = self.put(body, day["rest"])
        self.post("/api/adjust/save", rest)
        body, view = self.open()
        body = self.put(body, day["row"])
        view = self.post("/api/adjust/week", body)
        self.assertEqual(view["changes"][0]["text"], f"{day['name']}: Rest becomes Mobility")
        self.post("/api/adjust/save", body)
        self.assertIn(f"- {day['date'][5:]}: rest → {', '.join(ids)}\n", self.last.read_text(encoding="utf-8"))

    def test_an_empty_strength_day_that_is_filled_is_another_session(self):
        body, view = self.open()
        day = next(d for d in view["days"] if d["session"] == "Strength")
        ids = day["row"]["workouts"]
        self.post("/api/adjust/save", self.put(body, dict(day["row"], workouts=[], addon=[])))
        body, _ = self.open()
        body = self.put(body, dict(day["row"], addon=[]))
        view = self.post("/api/adjust/week", body)
        self.assertEqual(view["changes"][0]["text"], f"{day['name']}: Nothing planned becomes {day['title']}")
        self.post("/api/adjust/save", body)
        self.assertIn(f": nothing → {', '.join(ids)}\n", self.last.read_text(encoding="utf-8"))

    def test_only_a_strength_add_on_makes_a_walk_day_a_training_day(self):
        body, view = self.open()
        sunday = dict(self.by_day(view)["Sun"]["row"], session="Recovery", workouts=["rec-walk"], addon=[], place=None)
        body = self.put(body, sunday)
        before = self.post("/api/adjust/week", body)["harder"]
        strength, mobility = self.post("/api/adjust/addons", {**body, "day": "Sun"})["options"]
        self.assertEqual(self.post("/api/adjust/week", self.put(body, mobility["row"]))["harder"], before)
        self.assertIn("training days instead of", self.post("/api/adjust/week", self.put(body, strength["row"]))["harder"])


class PlaceGone(Adjusting):
    """The gym was renamed in the profile after the week was planned with a swim there."""
    def setUp(self):
        super().setUp()
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(re.sub(r"\| Quality  ( *)\| run-tempo-2", r"| Quality @gym\1| run-tempo-2", text), encoding="utf-8")
        self.rename("pool-hall")

    def rename(self, name):
        path = self.dir / "profile.md"
        path.write_text(re.sub(r"(?m)^  gym: ", f"  {name}: ", path.read_text(encoding="utf-8")).replace("@gym", f"@{name}"),
                        encoding="utf-8")

    def test_the_week_opens_and_says_which_days_it_touches(self):
        self.assertEqual({d: r["place"] for d, r in self.plan().items() if r["place"]}, {"Thu": "gym", "Sat": "gym"})
        _, view = self.open()
        said = [w for w in view["warnings"] if w["error"]]
        self.assertEqual([w["days"] for w in said], [["Thu"], ["Sat"]])
        self.assertIn("Saturday: This is planned at “gym”, which isn't one of the places in your profile any more", said[1]["text"])

    def test_an_affected_day_can_be_put_right(self):
        body, _ = self.open()
        self.post("/api/adjust/save", self.moved(body, "Wed", "Sun"), status=422)  # Thursday and Saturday are still at the gym
        for day, title in (("Thu", "home"), ("Sat", "pool-hall")):
            options = self.post("/api/adjust/swaps", {**body, "day": day})["options"]
            self.assertIn(f"The same, at {title}", [o["note"] for o in options])
            self.assertTrue(all(o["row"]["place"] != "gym" for o in options))
            body = self.put(body, next(o for o in options if o["note"] == f"The same, at {title}")["row"])
        view = self.post("/api/adjust/week", body)
        self.assertEqual([w for w in view["warnings"] if w["error"]], [])
        self.post("/api/adjust/save", body)
        self.assertEqual((self.plan()["Thu"]["place"], self.plan()["Sat"]["place"]), (None, "pool-hall"))

    def test_an_affected_day_can_become_something_else(self):
        body, _ = self.open()
        kinds = self.post("/api/adjust/kinds", {**body, "day": "Sat"})["options"]
        self.assertTrue(all(o["row"]["place"] != "gym" and not o["now"] for k in kinds for o in k["options"]))

    def test_an_affected_day_can_be_moved_or_rested(self):
        body, view = self.open()
        options = self.post("/api/adjust/moves", {**body, "day": "Sat"})["options"]
        self.assertNotIn("gym", " ".join(w for o in options for w in o["warnings"]))  # it was wrong already
        self.post("/api/adjust/save", self.rested(body, view, "Thu", "Sat"))
        self.assertEqual(self.plan()["Sat"]["workouts"], [])

    def test_a_day_that_has_passed_does_not_stop_the_rest(self):
        self.today = dt.date(2026, 10, 31)
        body, view = self.open()
        self.assertEqual([w["days"] for w in view["warnings"] if w["error"]], [["Sat"]])
        got = self.post("/api/adjust/save", self.rested(body, view, "Sat"))
        self.assertEqual([w for w in got["warnings"] if w["error"]], [])
        self.assertEqual(self.post("/api/calendar", {"week": "2026-W44"})["name"], "Slow Burn 26 October.ics")
        Pushing.connect(self)
        self.assertIn("pushed", self.post("/api/push", {"week": "2026-W44", "from": got["from"], "confirmed": True}))
        with self.assertRaises(icu.PlanProblems):  # a guided push still refuses
            icu.prepare_push(self.last, "2026-10-31")

    def test_the_check_in_goes_on(self):
        self.today = dt.date(2026, 11, 1)
        start = self.post("/api/start")
        request = {"target": "2026-W45", "last": start["last"], "choices": {"level": "normal"}}
        days = [d["row"] for d in self.post("/api/draft", request)["days"]]
        self.post("/api/save", {**request, "days": days})
        self.rename("baths")  # and the week that's saved for later
        self.post("/api/saved", {"week": "2026-W45"})

    def test_a_place_no_day_had_is_still_refused(self):
        body, view = self.open()
        self.post("/api/adjust/week", self.put(body, dict(self.by_day(view)["Wed"]["row"], place="moon")), status=422)


class Fixed(Adjusting):
    """The home athlete's class is always on a Thursday."""
    profile, today = "profile-home.md", dt.date(2026, 10, 27)

    def records(self):
        example = next(p for p in EXAMPLES.glob("*W*.md") if "other:pilates" in p.read_text(encoding="utf-8")
                       and "## Plan" in p.read_text(encoding="utf-8"))
        self.last = self.unreviewed(example.name, "current.md")
        start = planner.read_record(self.last)["start"]
        self.last = self.last.rename(self.last.with_name(f"{icu.week_id(start)}.md"))
        self.today = start

    def test_moving_a_class_off_its_day_warns(self):
        body, view = self.open()
        thursday = self.by_day(view)["Thu"]
        self.assertEqual(thursday["row"]["workouts"], ["other:pilates"])
        options = self.post("/api/adjust/moves", {**body, "day": "Thu"})["options"]
        self.assertTrue(all("always on Thursday" in " ".join(o["warnings"]) for o in options))
        self.assertIn("always on Thursday", self.texts(self.post("/api/adjust/week", self.moved(body, "Thu", "Fri"))))


class Saving(Adjusting):
    def test_a_moved_session_keeps_its_place_and_the_change_is_logged_once(self):
        body, _ = self.open()
        got = self.post("/api/adjust/save", {**self.moved(body, "Sat", "Fri"), "reasons": {"Fri": "away  on\nSaturday"}})
        plan = self.plan()
        self.assertEqual((plan["Fri"]["place"], plan["Fri"]["workouts"]), ("gym", ["swim-steady-2500"]))
        self.assertIn("| Endurance @gym", self.last.read_text(encoding="utf-8"))
        self.assertEqual((plan["Sat"]["place"], plan["Sat"]["session"], plan["Sat"]["workouts"]), (None, "Recovery", []))
        self.assertEqual(self.adjustments()[1:], [
            "- 10-30: Fri and Sat change places: swim-steady-2500 @gym on Fri, rest on Sat (away on Saturday)"])
        self.assertEqual((got["from"], got["changes"]), ("2026-10-30", []))
        self.assertNotEqual(got["version"], body["version"])

    def test_the_server_refuses_to_change_an_earlier_day(self):
        body, view = self.open()
        before = self.last.read_bytes()
        rest = dict(self.by_day(view)["Fri"]["row"], day="Tue", date="2026-10-27")
        for path in ("week", "save"):
            got = self.post(f"/api/adjust/{path}", self.put(body, rest), status=409)
            self.assertEqual(got["code"], "passed")
            self.assertIn("Tuesday", got["error"])
        self.assertEqual(self.last.read_bytes(), before)

    def test_a_day_that_passed_while_the_page_was_open_is_refused(self):
        body, view = self.open()
        self.today = dt.date(2026, 10, 29)
        self.assertEqual(self.post("/api/adjust/save", self.rested(body, view, "Wed"), status=409)["code"], "passed")
        self.today = dt.date(2026, 11, 2)
        self.assertEqual(self.post("/api/adjust/save", self.rested(body, view, "Thu"), status=409)["code"], "passed")

    def test_a_record_changed_elsewhere_is_not_overwritten(self):
        body, view = self.open()
        self.last.write_text(self.last.read_text(encoding="utf-8") + "\nmine\n", encoding="utf-8")
        before = self.last.read_bytes()
        self.assertEqual(self.post("/api/adjust/save", self.rested(body, view, "Thu"), status=409)["code"], "changed")
        self.assertEqual(self.last.read_bytes(), before)

    def test_what_cannot_be_read_is_refused(self):
        body, view = self.open()
        rest = self.rested(body, view, "Thu")
        for bad in ({"days": None}, {"ill": ["Someday"]}, {"ill": "Thu"}, {"reasons": {"Thu": 5}}, {"reasons": ["x"]}):
            with self.subTest(bad):
                self.post("/api/adjust/save", {**rest, **bad}, status=422)
        self.post("/api/adjust/swaps", {**body, "day": "Someday"}, status=422)

    def test_the_next_check_in_can_read_each_kind_of_change(self):
        """Moved, swapped and rested, then read as a guided and as a solo Check-in would."""
        body, view = self.open()
        body = self.moved(body, "Sat", "Fri")
        option = next(o for o in self.post("/api/adjust/swaps", {**body, "day": "Wed"})["options"] if not o["warnings"])
        body = self.rested(self.put(body, option["row"]), view, "Sun")
        self.post("/api/adjust/save", body)
        wanted = {r["day"]: (r["session"], r["workouts"], r["addon"], r["place"]) for r in body["days"]}
        self.assertEqual({k: (d["session"], d["workouts"], d["addon"], d["place"]) for k, d in self.plan().items()}, wanted)
        icu.prepare_push(self.last)  # refuses what a guided week may not hold
        self.today = dt.date(2026, 11, 1)
        start = self.post("/api/start")
        self.assertEqual([d["day"] for d in start["last"]["days"] if d["marks"]], ["Tue", "Wed", "Thu", "Fri"])
        done = {"Tue": {"mark": "done", "effort": 6}, "Thu": {"mark": "done", "effort": 6}}
        request = {"target": "2026-W45", "last": start["last"], "answers": {"done": done}, "choices": {"level": "normal"}}
        days = [d["row"] for d in self.post("/api/draft", request)["days"]]
        self.post("/api/save", {**request, "days": days})
        profile = planner.load_profile()
        state = planner.read_state(planner.load_records()[:-1], profile, icu.load_bank())
        self.assertEqual((state["ride"]["steps"]["threshold"], state["run"]["steps"]["run-tempo"]), (3, 3))


class Pushing(Adjusting):
    connect = test_solo.Pushing.connect

    def test_only_from_the_first_changed_day_on_is_sent(self):
        body, view = self.open()
        got = self.post("/api/adjust/save", self.rested(body, view, "Sat"))
        self.connect()
        self.post("/api/push", {"week": got["week"], "from": got["from"], "confirmed": True})
        deleted, sent = ([e for e in s[2]] for s in self.sent)
        self.assertTrue(all(e["start_date_local"][:10] >= "2026-10-31" for e in sent))
        self.assertTrue(sent)
        ids = " ".join(e["external_id"] for e in deleted + sent)
        for day in ("Mon", "Tue", "Wed", "Thu", "Fri"):
            self.assertNotIn(f"W44-{day}", ids)
        self.assertIn("W44-Sat", ids)

    def test_sending_this_week_again_keeps_check_in_needed_off_a_planned_week(self):
        needed = "tp-2026-W45-checkin-needed"

        def sent(**changes):
            self.connect()
            self.post("/api/push", {"week": "2026-W44", "confirmed": True, **changes})
            deleted, made = ([e["external_id"] for e in s[2]] for s in self.sent)
            return needed in deleted, needed in made
        self.assertEqual(sent(), (False, True))
        self.unreviewed("profile-2026-W45.md", "2026-W45.md")
        self.assertEqual(sent(), (True, False))
        self.assertEqual(sent(**{"from": "2026-10-31"}), (True, False))

    def test_a_passed_day_is_never_sent(self):
        self.connect()
        self.post("/api/push", {"week": "2026-W44", "from": "2026-10-26", "confirmed": True})
        self.assertTrue(all(e["start_date_local"][:10] >= "2026-10-28" for e in self.sent[1][2]))
        self.post("/api/push", {"week": "2026-W44", "from": "soon", "confirmed": True}, status=422)


if __name__ == "__main__":
    unittest.main()
