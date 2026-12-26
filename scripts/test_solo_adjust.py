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

    def test_a_passed_day_is_never_sent(self):
        self.connect()
        self.post("/api/push", {"week": "2026-W44", "from": "2026-10-26", "confirmed": True})
        self.assertTrue(all(e["start_date_local"][:10] >= "2026-10-28" for e in self.sent[1][2]))
        self.post("/api/push", {"week": "2026-W44", "from": "soon", "confirmed": True}, status=422)


if __name__ == "__main__":
    unittest.main()
