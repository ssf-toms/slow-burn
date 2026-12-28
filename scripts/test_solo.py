"""Tests for the solo page's server (solo.py), over HTTP on 127.0.0.1. Run with:
python3 -m unittest discover -s scripts (on Windows: py -m unittest discover -s scripts)

Every Record and profile here is invented, or comes from examples/. Nothing reaches
intervals.icu: icu.call is replaced in every test."""
import datetime as dt
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import planner  # noqa: E402
import solo  # noqa: E402
from test_icu import EXAMPLES, athlete_dir, example_profile  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent
KEY = "s3cret-key"
SUNDAY = dt.date(2026, 11, 1)  # the last day of examples/2026-W44.md
WEEK_44 = {"Tue": {"mark": "done", "effort": 6}, "Wed": {"mark": "swapped", "sport": "run"},
           "Thu": {"mark": "done", "effort": 8}, "Sat": {"mark": "done"}, "Sun": {"mark": "missed"}}


class Page(unittest.TestCase):
    """A running server for the triathlete in examples/profile.md, on the Sunday of a week they
    planned and haven't looked back at."""
    profile, today = "profile.md", SUNDAY

    def setUp(self):
        self.dir = athlete_dir(self, example_profile(self.profile) if self.profile else None)
        (self.dir / "weeks").mkdir()
        self.api = mock.Mock(side_effect=AssertionError("a test tried to reach intervals.icu"))
        patches = [mock.patch.object(icu, "call", self.api), mock.patch.object(icu, "ATHLETE", None),
                   mock.patch.object(icu, "KEY_FILE", self.dir / "no-key")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("INTERVALS_API_KEY", None)  # athlete_dir's patch puts it back
        self.records()
        self.serve()

    def records(self):
        self.earlier("2026-W43", "2026-10-19")
        self.last = self.unreviewed("2026-W44.md")

    def earlier(self, week, start):
        """A Normal week before the last one, looked back at. Threshold is the ride's next Ladder."""
        path = self.unreviewed("2026-W44.md", f"{week}.md")
        text = re.sub(r"\| 1[01]-\d\d \|", "|       |", path.read_text(encoding="utf-8"))
        path.write_text(text.replace("2026-W44", week).replace("2026-10-26", start)
                        + "\n## Next\n\n- Ladders: ride: ss-2 · th-2 · vo2-2 · ride → threshold · "
                          "run: run-tempo-2 · run-th-2 · run-vo2-2 · run → tempo\n", encoding="utf-8")

    def unreviewed(self, example, name=None, **replace):
        """An example Record in weeks/, as it is before its Check-in."""
        text = (EXAMPLES / example).read_text(encoding="utf-8")
        text = text[:text.index("## Review")] + "## Review\n" if "## Review" in text else text
        text = re.sub(r"\| [^|]*\|$", "|      |", text, flags=re.M)
        text = text.replace("|      |\n|-----", "| Done |\n|-----", 1)
        path = self.dir / "weeks" / (name or example)
        path.write_text(text, encoding="utf-8")
        return path

    def serve(self):
        self.server = solo.make_server(port=0, today=lambda: self.today)
        self.port = self.server.server_address[1]
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        page = self.request("GET", "/")[2].decode()
        self.token = re.search(r'name="token" content="([^"]+)"', page)[1]

    def request(self, method, path, body=None, headers=None):
        """(status, headers, body) of one request, with only the headers given."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.request(method, path, body, headers or {})
            r = c.getresponse()
            return r.status, r.headers, r.read()
        finally:
            c.close()

    def headers(self, **changes):
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json",
                   "X-Slow-Burn-Token": self.token, **changes}
        return {k: v for k, v in headers.items() if v is not None}

    def post(self, path, body=None, status=200):
        got, _, raw = self.request("POST", path, json.dumps(body or {}), self.headers())
        self.assertEqual(got, status, raw.decode())
        return json.loads(raw)


class Security(Page):
    def refused(self, method, path, body=None, **headers):
        status, _, raw = self.request(method, path, body, self.headers(**headers))
        self.assertIn(status, (400, 403, 404, 411, 413, 415), raw)
        self.assertNotIn(self.token.encode(), raw)
        return status

    def test_it_listens_on_this_computer_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_a_wrong_host_is_refused_even_for_the_page(self):
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1:1", ""):
            with self.subTest(host):
                self.assertEqual(self.refused("GET", "/", Host=host), 403)
                self.assertEqual(self.refused("POST", "/api/start", "{}", Host=host), 403)

    def test_a_wrong_or_missing_origin_is_refused(self):
        for origin in ("http://evil.example", "null", "http://127.0.0.1:1",
                       f"https://127.0.0.1:{self.port}", None):
            with self.subTest(origin):
                self.assertEqual(self.refused("POST", "/api/start", "{}", Origin=origin), 403)
        self.assertEqual(self.refused("GET", "/", Origin="http://evil.example"), 403)

    def test_a_wrong_or_missing_token_is_refused(self):
        for token in ("", "nope", "é", None):
            with self.subTest(token):
                self.assertEqual(self.refused("POST", "/api/start", "{}", **{"X-Slow-Burn-Token": token}), 403)

    def test_only_json_of_a_sensible_size_is_read(self):
        self.assertEqual(self.refused("POST", "/api/start", "{}", **{"Content-Type": "text/plain"}), 415)
        self.assertEqual(self.refused("POST", "/api/start", None, **{"Content-Length": str(10 ** 9)}), 413)
        self.assertEqual(self.refused("POST", "/api/start", None, **{"Content-Length": "-1"}), 400)
        for body in ("{", "[]", '"x"', b"\xff"):
            self.assertEqual(self.refused("POST", "/api/start", body), 400)

    def test_only_the_page_files_are_served(self):
        for path in ("/solo.py", "/../solo.py", "/%2e%2e/solo.py", "/..%2fsolo.py", "//etc/passwd",
                     "/.intervals-key", "/screens", "/api/start", "/api/nothing"):
            with self.subTest(path):
                self.assertEqual(self.refused("GET", path), 404)
        self.assertEqual(self.refused("POST", "/api/nothing", "{}"), 404)

    def test_the_page_and_its_files_come_with_a_strict_policy(self):
        page = self.request("GET", "/")[2].decode()
        self.assertNotIn("{{", page)
        for path in ["/"] + re.findall(r'(?:src|href)="(/[^"]+)"', page):
            with self.subTest(path):
                status, headers, body = self.request("GET", path)
                self.assertEqual(status, 200)
                policy = headers["Content-Security-Policy"]
                self.assertIn("default-src 'none'", policy)
                self.assertNotIn("unsafe", policy)
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(headers["Cache-Control"], "no-store")

    def test_nothing_on_the_page_comes_from_elsewhere_or_is_put_in_as_html(self):
        files = [p for p in (SCRIPTS / "solo").rglob("*") if p.is_file()]
        self.assertTrue(files)
        for p in files:
            text = p.read_text(encoding="utf-8")
            with self.subTest(p.name):
                self.assertNotRegex(text, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(")
                self.assertNotRegex(text, r"(src|href)=[\"']?(https?:)?//|@import|url\(\s*[\"']?https?:")


class Starting(Page):
    def test_solo_py_and_the_solo_folder_can_share_a_name(self):
        self.assertEqual(Path(solo.__file__), SCRIPTS / "solo.py")
        r = subprocess.run([sys.executable, str(SCRIPTS / "solo.py"), "--help"], capture_output=True,
                           encoding="utf-8", cwd=self.dir)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertIn("solo.py", r.stdout)

    def test_it_takes_another_port_when_its_own_is_taken(self):
        other = solo.make_server(port=self.port)
        self.addCleanup(other.server_close)
        self.assertNotEqual(other.server_address[1], self.port)


class LastWeek(Page):
    """Screen 1: looking back."""
    def start(self):
        return self.post("/api/start")

    def review(self, done, **more):
        return self.post("/api/review", {"last": self.post("/api/start")["last"], "answers": {"done": done, **more}})

    def test_it_opens_on_the_last_record_and_the_coming_week(self):
        got = self.start()
        self.assertEqual(got["target"], {"week": "2026-W45", "start": "2026-11-02", "dates": "Monday 2 to Sunday 8 November",
                                         "saved": False})
        last = got["last"]
        self.assertEqual((last["week"], last["reviewed"], last["over"], last["weeksWithout"]),
                         ("2026-W44", False, True, 0))
        by = {d["day"]: d for d in last["days"]}
        self.assertEqual(by["Tue"]["title"], "Threshold ride")
        self.assertEqual(by["Tue"]["marks"], ["done", "partly", "missed"])
        self.assertTrue(by["Tue"]["quality"])
        self.assertEqual(by["Wed"]["marks"], ["done", "partly", "missed", "swapped"])
        self.assertEqual([s for s, _ in by["Wed"]["swapTo"]], ["run", "swim"])
        self.assertEqual(by["Mon"]["marks"], [])  # a rest day: nothing to ask

    def test_each_quality_session_says_what_its_effort_means(self):
        got = self.review({"Tue": {"mark": "done", "effort": 6}, "Thu": {"mark": "done", "effort": 8}})
        self.assertIn("one step up, to 3 × 10 min", got["messages"]["Tue"])
        self.assertIn("stays at this step (3 × 8 min)", got["messages"]["Thu"])
        got = self.review({"Tue": {"mark": "done", "effort": 7, "cut": 2}, "Thu": {"mark": "partly"}})
        self.assertIn("If the next one is this hard too, it drops a step", got["messages"]["Tue"])
        self.assertIn("stays at this step", got["messages"]["Thu"])

    def hard(self, tue="th-2", thu="run-tempo-2", level="normal"):
        """Last week with these Quality Sessions. It was planned from th-2 and run-tempo-2."""
        text = self.last.read_text(encoding="utf-8").replace("level: normal", f"level: {level}")
        for was, now in (("th-2 ", tue), ("run-tempo-2 ", thu)):
            text = text.replace(f"| {was}", f"| {now} ", 1)
        self.last.write_text(text, encoding="utf-8")

    def said_of(self, workout, effort, **more):
        """What the page says of Tuesday's ride."""
        original = self.last.read_text(encoding="utf-8")
        self.hard(workout, **more)
        got = self.review({"Tue": {"mark": "done", "effort": effort}})["messages"]["Tue"]
        self.last.write_text(original, encoding="utf-8")
        return got

    def test_a_step_above_or_below_says_what_it_does(self):
        above, below = "This was above your step, so nothing changes", "This was easier than your step, so nothing changes"
        for workout, effort, texts in (
                ("th-3", 7, ("Manageable, and above your step", "goes up to 2 × 20 min")),
                ("th-4", 7, ("Manageable, and above your step", "goes up to 2 × 20 min")),
                ("th-3", 8, ("Tough", above, "still 3 × 8 min")),
                ("th-4", 10, ("Very hard", above, "still 3 × 8 min")),
                ("th-1", 5, (below, "still 3 × 8 min")),
                ("th-1", 9, (below, "still 3 × 8 min"))):
            for level in ("normal", "light"):
                with self.subTest(workout=workout, effort=effort, level=level):
                    said = self.said_of(workout, effort, level=level)
                    for text in texts:
                        self.assertIn(text, said)
                    self.assertNotIn("drops a step", said)

    def test_a_light_week_says_what_its_effort_means_too(self):
        self.assertIn("one step up, to 3 × 10 min", self.said_of("th-2", 6, level="light"))

    def test_two_sessions_on_one_ladder_each_say_what_they_do(self):
        self.hard("th-2", "th-2")
        got = self.review({"Tue": {"mark": "done", "effort": 9}, "Thu": {"mark": "done", "effort": 9}})["messages"]
        self.assertIn("If the next one is this hard too, it drops a step", got["Tue"])
        self.assertIn("one step down, to 4 × 5 min", got["Thu"])
        got = self.review({"Tue": {"mark": "done", "effort": 6}, "Thu": {"mark": "done", "effort": 6}})["messages"]
        self.assertIn("one step up, to 3 × 10 min", got["Tue"])
        self.assertIn("easier than your step", got["Thu"])

    def test_a_test_in_the_same_week_has_the_last_word(self):
        self.hard("th-2", "th-2")
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(text.replace("| Quality        | th-2", "| Test | ftp-ramp-test", 1), encoding="utf-8")
        got = self.review({"Tue": {"mark": "done"}, "Thu": {"mark": "done", "effort": 6}})["messages"]
        self.assertIn("after a test", got["Thu"])
        self.assertIn("3 × 8 min", got["Thu"])  # up to th-3, then down one

    def test_it_lists_what_is_still_to_answer(self):
        got = self.review({"Tue": {"mark": "done"}, "Wed": {"mark": "swapped"}, "Sat": {"mark": "done"}})
        self.assertEqual(got["unanswered"], [{"day": "Tue", "what": "effort"}, {"day": "Wed", "what": "sport"},
                                             {"day": "Thu", "what": "mark"}, {"day": "Sun", "what": "mark"}])

    def test_only_an_endurance_session_can_be_swapped(self):
        last = self.start()["last"]
        for done in ({"Tue": {"mark": "swapped", "sport": "run"}}, {"Tue": {"mark": "done", "effort": 11}},
                     {"Tue": "✓"}, {"Tue": {"mark": "great"}}, {"Mon | x": {"mark": "done"}}):
            with self.subTest(done):
                self.post("/api/review", {"last": last, "answers": {"done": done}}, status=422)

    def test_a_week_that_is_not_over_says_so(self):
        self.today = dt.date(2026, 10, 30)
        last = self.start()["last"]
        self.assertFalse(last["over"])
        self.assertEqual([d["day"] for d in last["days"] if d["toCome"]], ["Sat", "Sun"])

    def test_a_monday_without_a_record_plans_the_week_that_has_begun(self):
        self.today = dt.date(2026, 11, 2)
        self.assertEqual(self.start()["target"]["week"], "2026-W45")

    def test_weeks_without_a_plan_are_counted(self):
        self.today = dt.date(2026, 11, 22)
        got = self.start()
        self.assertEqual((got["target"]["week"], got["last"]["weeksWithout"]), ("2026-W48", 3))

    def test_a_record_already_looked_back_at_is_not_asked_about_again(self):
        shutil.copyfile(EXAMPLES / "2026-W44.md", self.last)
        self.assertTrue(self.start()["last"]["reviewed"])

    def test_a_week_that_is_planned_already_is_shown(self):
        self.today = dt.date(2026, 11, 2)
        shutil.copyfile(EXAMPLES / "2026-W44.md", self.last)
        self.unreviewed("profile-2026-W45.md", "2026-W45.md")
        self.unreviewed("profile-2026-W45.md", "2026-W46.md")
        path = self.dir / "weeks" / "2026-W46.md"
        text = path.read_text(encoding="utf-8").replace("2026-W45", "2026-W46").replace("2026-11-02", "2026-11-09")
        for i in range(7):
            text = text.replace(f"| 11-{2 + i:02d} |", f"| @{9 + i:02d} |")
        path.write_text(text.replace("| @", "| 11-"), encoding="utf-8")
        got = self.start()
        self.assertEqual((got["target"]["week"], got["target"]["saved"]), ("2026-W46", True))
        self.assertEqual(self.post("/api/saved", {"week": "2026-W46"})["days"][1]["title"], "Sweet Spot ride")

    def test_a_record_that_cannot_be_read_is_named(self):
        for text in ("nonsense", "---\nweek: 2026-W40\n---\n"):
            (self.dir / "weeks" / "2026-W40.md").write_text(text, encoding="utf-8")
            self.assertIn("2026-W40.md", self.post("/api/start", status=422)["error"])

    def test_after_a_test_it_offers_a_new_number_and_not_before(self):
        self.last.write_text(self.last.read_text(encoding="utf-8").replace(
            "| Quality        | th-2             |", "| Test | ftp-ramp-test |"), encoding="utf-8")
        self.assertEqual(self.review({"Tue": {"mark": "missed"}})["tested"], [])
        self.assertEqual(self.review({"Tue": {"mark": "done"}})["tested"], ["ride"])


class NoProfile(Page):
    profile = None

    def records(self):
        pass

    def test_it_explains_what_is_missing(self):
        got = self.post("/api/start")
        self.assertEqual(got["problem"], "no-profile")


class Rides(Page):
    def connect(self, activities=(), fitness=()):
        def call(method, path, body=None, athlete_id=None, /, **query):
            self.assertEqual(method, "GET")
            return list(activities) if path == "/activities" else list(fitness)
        self.api.side_effect = call
        icu.ATHLETE = "i1"
        os.environ["INTERVALS_API_KEY"] = KEY

    def ride(self, date, minutes, kind="Ride"):
        return {"start_date_local": f"{date}T07:00:00", "type": kind, "moving_time": minutes * 60,
                "name": "<script>alert(1)</script>"}

    def rides(self, status=200):
        self.post("/api/start")
        return self.post("/api/rides", status=status)

    def test_without_intervals_icu_nothing_is_asked_of_it(self):
        self.assertEqual(self.rides(), {"connected": False})
        self.api.assert_not_called()

    def test_a_ride_of_about_the_planned_length_is_filled_in_as_done(self):
        self.connect([self.ride("2026-10-27", 57, "VirtualRide"), self.ride("2026-10-28", 20),
                      self.ride("2026-10-29", 50, "Run")])
        got = self.rides()
        self.assertEqual(got["days"]["Tue"], {"text": "57 min ride found", "done": True})
        self.assertEqual(got["days"]["Wed"], {"text": "20 min ride found", "done": False})
        self.assertNotIn("Thu", got["days"])  # a run was planned, and runs are reported by hand

    def test_when_it_cannot_be_reached_the_page_says_so_without_the_key(self):
        self.connect()
        self.api.side_effect = icu.ApiError(f"can't reach intervals.icu: {KEY}")
        got = self.rides()
        self.assertIn("can't reach intervals.icu", got["error"])
        self.assertNotIn(KEY, json.dumps(got))


class TwoTabs(Rides):
    """What one tab found on intervals.icu is that tab's, whatever another one asks."""
    def tired(self):
        days = [SUNDAY - dt.timedelta(days=n) for n in range(50)]
        return [{"id": str(d), "ctl": 40, "atl": 65, "rampRate": 2, "weight": 70} for d in days]

    def test_a_second_tab_does_not_take_the_load_warning_away(self):
        self.connect([self.ride("2026-10-27", 57)], self.tired())
        got = self.rides()
        body = {"last": self.post("/api/start")["last"], "found": got["found"], "choices": {"level": "normal"},
                "answers": {"done": WEEK_44}}  # the other tab opens in between
        choices = self.post("/api/choices", body)
        self.assertEqual((choices["recommended"], choices["loadWarning"]), ("light", True))
        self.assertFalse(self.post("/api/choices", {**body, "found": None})["loadWarning"])
        days = [d["row"] for d in self.post("/api/draft", body)["days"]]
        self.post("/api/save", {**body, "days": days})
        self.assertEqual(planner.load_records()[-1]["load_warning"], "form <= -20; overridden")
        self.assertIn("Rides (intervals.icu): 1 ride, 0 h 57 min", self.last.read_text(encoding="utf-8"))

    def test_what_was_found_for_another_week_is_left_out_and_nonsense_refused(self):
        self.connect([], self.tired())
        found = self.rides()["found"]
        self.assertFalse(self.post("/api/choices", {"found": {**found, "week": "2026-W01"}})["loadWarning"])
        for bad in ("x", {**found, "count": "1"}, {**found, "fitness": [{"id": "2026-99-01", "ctl": 1, "atl": 1, "rampRate": 1}]},
                    {**found, "fitness": [{"id": "2026-11-01", "ctl": "1", "atl": 1, "rampRate": 1}]}, {**found, "fitness": 5}):
            with self.subTest(bad):
                self.post("/api/choices", {"found": bad}, status=422)


class Planning(Page):
    """Screens 2 and 3."""
    def said(self, level="normal", done=None, **choices):
        """A request as the page sends it, before the week is drafted."""
        got = self.post("/api/start")
        return {"target": got["target"]["week"], "last": {k: got["last"][k] for k in ("week", "version")},
                "answers": {"done": WEEK_44 if done is None else done, "feel": "Tired legs"},
                "choices": {"level": level, "away": [], "ill": False, "ladders": "keep", **choices}}

    def draft(self, level="normal", **choices):
        """(request, view): the request holds the drafted rows, ready for the next one."""
        body = self.said(level, **choices)
        view = self.post("/api/draft", body)
        return {**body, "days": [d["row"] for d in view["days"]]}, view

    def swapped(self, body, day, option):
        return {**body, "days": [option["row"] if r["day"] == day else r for r in body["days"]]}

    def texts(self, view):
        return " ".join(w["text"] for w in view["warnings"])


class Choices(Planning):
    def test_normal_is_recommended_without_a_load_warning(self):
        got = self.post("/api/choices", self.said())
        self.assertEqual((got["recommended"], got["loadWarning"]), ("normal", False))
        texts = {l["id"]: l["text"] for l in got["levels"]}
        self.assertEqual(texts["push"], "6 training days and 1 easier one. Two hard Sessions. Easy rides of 60–75 min. "
                                        "Easy runs of 45–70 min. 4 rounds of strength.")

    def test_light_is_recommended_when_a_load_warning_triggers(self):
        self.earlier("2026-W42", "2026-10-12")
        got = self.post("/api/choices", self.said())
        self.assertEqual((got["recommended"], got["loadWarning"]), ("light", True))
        self.assertIn("last three weeks were all Normal or Push", got["why"])
        for level, answer in (("light", "accepted"), ("push", "overridden")):
            with self.subTest(level):
                body, _ = self.draft(level)
                self.post("/api/save", body)
                path = self.dir / "weeks" / "2026-W45.md"
                self.assertEqual(planner.read_record(path)["load_warning"], f"3 normal+ weeks; {answer}")
                path.unlink()
                self.unreviewed("2026-W44.md")

    def test_light_is_recommended_after_being_ill(self):
        self.assertEqual(self.post("/api/choices", self.said(ill=True))["recommended"], "light")


class Draft(Planning):
    def test_the_draft_carries_on_from_last_weeks_answers(self):
        _, view = self.draft()
        by = {d["day"]: d for d in view["days"]}
        self.assertEqual([d["name"] for d in view["days"]][::6], ["Monday", "Sunday"])
        self.assertEqual(by["Tue"]["row"]["workouts"], ["vo2-2"])  # Threshold was done, so VO2max is next
        self.assertEqual(by["Thu"]["row"]["workouts"], ["run-th-2"])
        self.assertEqual(by["Tue"]["title"], "VO2max ride")
        self.assertEqual(by["Tue"]["summary"], "5 × 3 min hard, 55 min in all")
        self.assertIn("VO2max's turn", by["Tue"]["reason"])

    def test_a_quality_session_left_out_or_without_an_effort_keeps_its_step(self):
        _, view = self.draft(done={})
        self.assertEqual(view["days"][1]["row"]["workouts"], ["th-2"])
        _, view = self.draft(done={"Tue": {"mark": "done"}})
        self.assertEqual(view["days"][1]["row"]["workouts"], ["vo2-2"])

    def test_the_instructions_are_ready_to_show(self):
        body, view = self.draft()
        ride = next(p for p in view["days"][1]["parts"] if p["type"] == "ride")
        self.assertEqual([g["name"] for g in ride["groups"]],
                         ["Warm up", "Repeat 5 times", "Easy spin", "Cool down"])
        self.assertEqual(ride["groups"][1]["steps"][0], {"minutes": 3, "length": "3 min", "percent": 110,
                                                         "target": "253 watts", "effort": "very hard"})
        run = view["days"][3]["parts"]
        self.assertEqual(run[0]["items"][0], "Warm-up: 15 min easy (5:20–5:40/km), with 4 × 20 s strides at the end.")
        addon = next(p for p in view["days"][2]["parts"] if p["type"] == "exercises")
        self.assertEqual((addon["field"], addon["rounds"], len(addon["exercises"])), ("addon", 3, 3))

    def test_a_missing_pace_is_put_in_plain_words(self):
        path = self.dir / "profile.md"
        path.write_text(re.sub(r"(easy|threshold)_run_pace: .*\n", "", example_profile()), encoding="utf-8")
        _, view = self.draft()
        said = json.dumps(view, ensure_ascii=False)
        self.assertIn("the profile has no threshold run pace", said)
        self.assertNotIn("run_pace", said)
        view = self.post("/api/saved", {"week": "2026-W44"})
        self.assertIn("Run Tempo 2: 3×8 min goes by your easy run pace, which isn't in your profile yet. "
                      "Go by feel instead", self.texts(view))
        self.assertNotIn("run_pace", json.dumps(view))

    def test_unavailable_days_are_planned_around_and_filling_one_warns(self):
        body, view = self.draft(away=["Tue"])
        self.assertEqual(view["days"][1]["title"], "Rest")
        self.assertIn("Tuesday is unavailable", view["days"][1]["reason"])
        options = self.post("/api/swaps", {**body, "day": "Tue"})["options"]
        ride = next(o for o in options if o["row"]["workouts"])
        self.assertIn("You said you can't train on Tuesday", " ".join(ride["warnings"]))
        self.assertIn("You said you can't train on Tuesday",
                      self.texts(self.post("/api/week", self.swapped(body, "Tue", ride))))

    def test_after_illness_a_hard_first_day_warns(self):
        body, view = self.draft(ill=True)
        self.assertEqual(view["days"][1]["session"], "Endurance")
        self.assertNotIn("being ill", self.texts(view))
        hard = next(d["day"] for d in view["days"] if d["session"] == "Quality")
        to_tuesday = self.post("/api/moves", {**body, "day": hard})["options"]
        option = next(o for o in to_tuesday if o["day"] == "Tue")
        self.assertIn("first training day after being ill", " ".join(option["warnings"]))

    def test_the_draft_after_illness_never_warns_about_its_own_walk(self):
        profile = self.dir / "profile.md"
        text = example_profile("profile-gym.md")
        profile.write_text(re.sub(r"(?m)^(\| Mon \|).*", r"\1 Strength: strength | Strength: strength | Strength: strength |",
                                  re.sub(r"Endurance: \w+[^|]*", "Recovery: rest ", text)), encoding="utf-8")
        _, view = self.draft(done={}, ill=True)
        self.assertEqual(view["days"][0]["row"]["workouts"], ["rec-walk"])
        self.assertTrue(any(d["session"] == "Strength" for d in view["days"][1:]))
        self.assertNotIn("being ill", self.texts(view))

    def test_a_request_it_never_made_is_refused(self):
        body, _ = self.draft()
        first = body["days"][0]
        for change in ({"workouts": ["x | y"]}, {"workouts": ["nope"]}, {"session": "Party"}, {"place": "moon"},
                       {"workouts": "th-2"}, {"day": "Tue"}, {"extend": ["th-2", 10]}, {"reason": 5}):
            with self.subTest(change):
                self.post("/api/week", {**body, "days": [{**first, **change}] + body["days"][1:]}, status=422)
        self.post("/api/week", {**body, "days": []}, status=422)
        self.post("/api/draft", {**body, "target": "2026-W01"}, status=422)
        self.post("/api/draft", {**body, "choices": {"level": "extreme"}}, status=422)
        self.post("/api/draft", {**body, "choices": []}, status=422)


class Changes(Planning):
    def options(self, body, day, **more):
        return self.post("/api/swaps", {**body, "day": day, **more})["options"]

    def test_a_test_is_offered_only_for_quality_and_last(self):
        path = self.dir / "profile.md"
        path.write_text(example_profile().replace("home: [", "home: [smart-trainer, "), encoding="utf-8")
        body, view = self.draft()
        for d in view["days"]:
            tests = [n for n, o in enumerate(self.options(body, d["day"])) if o["row"]["session"] == "Test"]
            self.assertEqual(tests, [len(self.options(body, "Tue")) - 1] if d["day"] == "Tue" else
                             tests if d["session"] == "Quality" else [])
        rest = json.dumps([view, self.post("/api/choices", body), self.post("/api/start")])
        self.assertNotRegex(rest, r"(?i)\b(FTP|run|fitness) tests?\b")

    def test_a_swap_says_what_it_replaced_and_can_be_put_back(self):
        body, view = self.draft()
        option = next(o for o in self.options(body, "Sun") if o["row"]["session"] == "Recovery")
        body = self.swapped(body, "Sun", option)
        week = self.post("/api/week", body)
        self.assertTrue(week["days"][6]["reason"].startswith("You chose this instead of Easy run"))
        back = self.options(body, "Sun")[0]
        self.assertEqual(back["note"], "What Slow Burn first planned.")
        self.assertEqual(back["row"]["workouts"], view["days"][6]["row"]["workouts"])

    def test_one_exercise_can_be_swapped(self):
        body, view = self.draft()
        old = view["days"][2]["row"]["addon"]
        option = self.options(body, "Wed", exercise=old[0])[0]
        self.assertTrue(option["same"])
        self.assertEqual(option["row"]["addon"][1:], old[1:])
        self.assertNotEqual(option["row"]["addon"][0], old[0])

    def test_a_swap_that_puts_hard_days_together_warns_in_plain_words(self):
        body, _ = self.draft()
        option = next(o for o in self.post("/api/moves", {**body, "day": "Tue"})["options"] if o["day"] == "Wed")
        self.assertIn("Wednesday and Thursday are hard days in a row", " ".join(option["warnings"]))
        self.assertIn("moves to Tuesday", option["summary"])
        rows = {r["day"]: r for r in option["rows"]}
        week = self.post("/api/week", {**body, "days": [rows.get(r["day"], r) for r in body["days"]]})
        self.assertIn("hard days in a row", self.texts(week))
        self.assertEqual(week["days"][2]["title"], "VO2max ride")


class ChooseSomethingElse(Planning):
    """Anything on any day (picking rule 10): the kind first, then the Workout."""
    def kinds(self, body, day):
        return {k["id"]: k for k in self.post("/api/kinds", {**body, "day": day})["options"]}

    def test_every_kind_the_profile_allows_is_offered_with_your_step_marked(self):
        body, _ = self.draft()
        got = self.kinds(body, "Mon")
        self.assertEqual([k["name"] for k in got.values()], ["Hard", "Easy", "Strength", "Walk", "Rest"])  # Mobility isn't tiered
        hard = got["hard"]
        groups = list(dict.fromkeys(o["group"] for o in hard["options"]))
        self.assertEqual({"Threshold ride", "Threshold run", "VO2max ride", "VO2max run"} - set(groups), set())
        self.assertEqual(hard["options"][-1]["group"], "Fitness tests")
        first = hard["options"][hard["start"]]
        self.assertTrue(first["own"])
        self.assertRegex(first["label"], r"^Step 2, your step: \d+ × \d+ min$")
        self.assertEqual({o["label"].partition(":")[0] for o in hard["options"] if o["own"]}, {"Step 2, your step", "Step 3, your step"})
        self.assertEqual(list(dict.fromkeys(o["group"] for o in got["easy"]["options"]))[0], "Ride")

    def test_an_option_says_what_it_is_how_long_it_takes_and_what_it_warns_of(self):
        body, _ = self.draft()
        step = next(o for o in self.kinds(body, "Mon")["hard"]["options"] if o["row"]["workouts"] == ["vo2-4"])
        self.assertEqual(step["title"], "VO2max ride, step 4 of 4")
        self.assertRegex(step["summary"], r"\d+ min in all$")
        self.assertTrue(step["about"])
        self.assertIn("steps above yours", " ".join(step["warnings"]))
        self.assertEqual(len(step["warnings"]), len(set(step["warnings"])))
        strength = self.kinds(body, "Mon")["strength"]["options"][0]
        self.assertIn("exercises", strength["summary"])
        self.assertIn(", ", strength["about"])

    def test_what_the_day_has_now_is_marked(self):
        body, _ = self.draft()
        now = [o["row"]["workouts"] for k in self.kinds(body, "Tue").values() for o in k["options"] if o["now"]]
        self.assertEqual(now, [["vo2-2"]])

    def test_a_hard_ride_with_an_extension_is_what_the_day_has_now(self):
        body, _ = self.draft(level="push")
        row = body["days"][1]
        ride = row["workouts"][0]
        body = self.swapped(body, "Tue", {"row": dict(row, extend=[ride, 15])})
        hard = self.kinds(body, "Tue")["hard"]["options"]
        now = [o for o in hard if o["now"]]
        self.assertEqual([(o["row"]["workouts"], o["row"]["extend"], o["note"]) for o in now], [([ride], [ride, 15], "")])
        other = next(o for o in hard if not o["now"] and o["group"] == now[0]["group"])
        self.assertIn("Leaves out the 15 extra easy minutes", other["note"])

    def test_a_left_out_add_on_is_explained_once(self):
        body, _ = self.draft()  # Wednesday has an Add-on
        got = self.kinds(body, "Wed")
        self.assertEqual(got["rest"]["options"][0]["note"], "Leaves out the Add-on: a rest day has none.")
        easy = next(o for o in got["easy"]["options"] if o["group"] == "Ride")
        self.assertEqual(easy["note"], "")
        self.assertTrue(easy["row"]["addon"])

    def test_another_place_is_named(self):
        body, _ = self.draft()
        swim = next(o for o in self.kinds(body, "Tue")["easy"]["options"] if o["group"] == "Swim")
        self.assertEqual((swim["row"]["place"], swim["note"]), ("gym", "Place: gym."))

    def test_any_day_can_become_any_kind_and_the_week_saves(self):
        body, view = self.draft()
        for day in icu.DAYS:
            for kind, k in self.kinds(body, day).items():
                with self.subTest(day=day, kind=kind):
                    option = k["options"][k["start"]]
                    week = self.post("/api/week", self.swapped(body, day, option))
                    self.assertFalse([w for w in week["warnings"] if w["error"]])
                    shown = week["days"][icu.DAYS.index(day)]
                    self.assertTrue(shown["reason"].startswith("You chose this instead of "), shown["reason"])
        for day, kind in (("Mon", "hard"), ("Wed", "hard"), ("Sat", "strength")):
            k = self.kinds(body, day)[kind]
            body = self.swapped(body, day, k["options"][k["start"]])
        got = self.post("/api/save", body)
        self.assertEqual([got["days"][n]["session"] for n in (0, 2, 5)], ["Quality", "Quality", "Strength"])
        path = self.dir / "weeks" / "2026-W45.md"
        self.assertIn("- Mon: You chose this instead of Rest.", path.read_text(encoding="utf-8"))
        Rides.connect(self)
        self.api.side_effect = lambda method, path, body=None, *a, **q: []
        asked = self.post("/api/push", {"week": "2026-W45"})["confirm"]
        self.assertIn("That makes 4 hard days", " ".join(asked))
        self.assertIn("pushed", self.post("/api/push", {"week": "2026-W45", "confirmed": True}))

    def test_an_empty_day_can_be_filled(self):
        body, _ = self.draft()
        empty = {**body["days"][1], "workouts": [], "extend": None, "gap": "nothing fits"}
        body = {**body, "days": [empty if r["day"] == "Tue" else r for r in body["days"]]}
        self.assertTrue(self.kinds(body, "Tue")["easy"]["options"][0]["row"]["reason"].startswith("You chose this for the empty day."))

    def test_a_day_it_cannot_read_is_refused(self):
        body, _ = self.draft()
        self.post("/api/kinds", {**body, "day": "Someday"}, status=422)


class EditExercises(Planning):
    """Add-ons and single Exercises that come and go (picking rule 10)."""
    profile = "profile-home.md"

    def setUp(self):
        super().setUp()
        self.body, self.view = self.draft(done={})

    def records(self):
        self.last = self.unreviewed("profile-home-2026-W45.md", "2026-W45.md")
        self.today = dt.date(2026, 11, 8)

    def ask(self, what, day, **more):
        return self.post(f"/api/{what}", {**self.body, "day": day, **more})["options"]

    def put(self, row):
        """The day after a change to it, and the texts of the week's warnings about it."""
        self.body = self.swapped(self.body, row["day"], {"row": row})
        self.view = self.post("/api/week", self.body)
        return self.day(row["day"]), " ".join(w["text"] for w in self.view["warnings"] if row["day"] in w["days"])

    def day(self, name):
        return next(d for d in self.view["days"] if d["day"] == name)

    def of(self, session, look=None):
        return next(d for d in self.view["days"] if d["session"] == session and look in (None, d["look"]))

    def test_an_add_on_comes_and_goes(self):
        day = self.of("Strength")
        self.assertTrue(day["edits"]["canAdd"])
        self.assertIsNone(day["edits"]["withoutAddon"])
        options = self.ask("addons", day["day"])
        self.assertEqual([o["title"] for o in options], ["Strength", "Mobility"])
        self.assertRegex(options[1]["summary"], r"^\w.*, .*, about \d+ min$")
        after, _ = self.put(options[1]["row"])
        self.assertIn("of mobility", after["summary"])
        self.assertFalse(after["edits"]["canAdd"])
        self.assertEqual(self.ask("addons", day["day"]), [])
        back, _ = self.put(after["edits"]["withoutAddon"])
        self.assertEqual((back["row"]["addon"], back["reason"]), ([], day["reason"]))

    def test_an_exercise_comes_and_goes_and_an_unusual_size_warns(self):
        day = self.of("Recovery", "mobility")
        part = next(p for p in day["parts"] if p["type"] == "exercises")
        self.assertEqual(part["block"], "workouts-mobility")
        options = self.ask("exercises", day["day"], block=part["block"])
        self.assertRegex(options[0]["summary"], r"^For the .+\. \d")
        after, warned = self.put(options[0]["row"])
        self.assertEqual((len(after["row"]["workouts"]), warned), (len(part["exercises"]) + 1, ""))
        for m in part["exercises"][:3]:
            after, warned = self.put(after["edits"]["without"][m["id"]])
        self.assertIn("A mobility Session usually has 6 to 8 exercises. This one has 4.", warned)
        while len(after["row"]["workouts"]) > 1:
            after, warned = self.put(after["edits"]["without"][after["row"]["workouts"][0]])
        self.assertIn("This one has 1.", warned)
        self.assertEqual(after["edits"]["without"], {after["row"]["workouts"][0]: None})

    def test_a_small_add_on_warns_and_its_last_exercise_takes_it_away(self):
        day = self.of("Strength")
        after, _ = self.put(self.ask("addons", day["day"])[0]["row"])
        while len(after["row"]["addon"]) > 1:
            after, warned = self.put(after["edits"]["without"][after["row"]["addon"][0]])
        self.assertIn("An Add-on usually has 2 to 4 exercises. This one has 1.", warned)
        after, warned = self.put(after["edits"]["without"][after["row"]["addon"][0]])
        self.assertEqual((after["row"]["addon"], warned), ([], ""))

    def test_a_rest_day_with_an_add_on_shows_it_and_lets_it_go(self):
        rest = dict(self.of("Recovery")["row"], workouts=[], addon=["cat-cow", "open-book"])
        after, warned = self.put(rest)
        self.assertIn("A rest day has nothing after it.", warned)
        self.assertEqual((after["look"], after["title"]), ("rest", "Rest"))
        self.assertEqual([m["id"] for p in after["parts"] for m in p["exercises"]], rest["addon"])
        self.assertRegex(after["summary"], r"^About \d+ min of mobility$")
        self.assertEqual([after["edits"][k] for k in ("canAdd", "canAddExercises")], [False, False])
        self.post("/api/exercises", {**self.body, "day": after["day"], "block": "addon-mobility"}, status=422)
        after, _ = self.put(after["edits"]["withoutAddon"])
        self.assertEqual((after["parts"], after["summary"], after["edits"]["canAdd"]), ([], "A full day off", False))

    def test_what_cannot_be_read_is_refused(self):
        day = self.of("Strength")["day"]
        for block in (None, 5, "", "addon-strength", "done-strength", "workouts-", "workouts"):
            with self.subTest(block):
                self.post("/api/exercises", {**self.body, "day": day, "block": block}, status=422)
        self.post("/api/addons", {**self.body, "day": "Someday"}, status=422)

    def test_an_edited_week_saves_and_a_saved_one_has_nothing_to_edit(self):
        day = self.of("Strength")["day"]
        after, _ = self.put(self.ask("addons", day)[1]["row"])
        saved = self.post("/api/save", self.body)
        self.assertNotIn("edits", saved["days"][0])
        written = icu.parse_week(self.dir / "weeks" / "2026-W46.md")[1]
        self.assertEqual(next(d for d in written if d["day"] == day)["addon"], after["row"]["addon"])


class Saving(Planning):
    path = property(lambda self: self.dir / "weeks" / "2026-W45.md")

    def test_a_check_in_saves_both_records_and_the_next_one_can_carry_on(self):
        body, view = self.draft()
        got = self.post("/api/save", body)
        self.assertEqual([d["title"] for d in got["days"]], [d["title"] for d in view["days"]])
        last, new = planner.load_records()[-2:]
        self.assertEqual([d["done"] for d in last["days"]], ["✓", "✓ 6", "↔ run", "✓ 8", "✓", "✓", "✗"])
        self.assertEqual(last["next"], ["Ladders: ride: ss-2 · th-3 · vo2-2 · ride → vo2max · "
                                        "run: run-tempo-2 · run-th-2 · run-vo2-2 · run → threshold"])
        text = self.last.read_text(encoding="utf-8")
        self.assertIn("- Ladders: th-2 at 6/10 → climb · run-tempo-2 at 8/10 → repeat", text)
        self.assertIn("- How it felt: Tired legs", text)
        self.assertEqual((new["week"], new["level"], new["load_warning"]), ("2026-W45", "normal", "none"))
        r = subprocess.run([sys.executable, str(SCRIPTS / "icu.py"), "push-week", str(self.path), "--dry-run"],
                           capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_reasoning_says_why(self):
        body, _ = self.draft("push", away=["Fri"])
        self.post("/api/save", body)
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("Push, chosen over the recommended Normal.", text)
        self.assertIn("Unavailable: Fri.", text)
        self.assertIn("- Tue: It's VO2max's turn", text)

    def test_what_the_review_already_says_stays_byte_for_byte(self):
        own = ("## Review\n\nMy own words,  over\ntwo lines.\n\n1. first\n   - nested  \n* star\n\n\n### Later\n\n"
               "- a\n\n  still a\n")
        text = self.last.read_text(encoding="utf-8").partition("## Review")[0]
        for nl in ("\n", "\r\n"):
            with self.subTest(nl):
                self.last.write_bytes((text + own).replace("\r\n", "\n").replace("\n", nl).encode())
                self.path.unlink(missing_ok=True)
                body, _ = self.draft()
                self.post("/api/save", body)
                after = self.last.read_bytes().decode()
                self.assertIn(own.replace("\n", nl) + f"- Rides: reported by hand{nl}- Reported: ", after)
                self.assertNotIn("\r\r", after)

    def test_a_week_saved_elsewhere_meanwhile_is_not_overwritten(self):
        body, _ = self.draft()
        self.post("/api/save", body)
        before = self.path.read_bytes()
        self.assertEqual(self.post("/api/save", body, status=409)["code"], "exists")
        self.assertEqual(self.path.read_bytes(), before)

    def test_last_weeks_record_changed_elsewhere_is_not_overwritten(self):
        body, _ = self.draft()
        with open(self.last, "a", encoding="utf-8") as f:
            f.write("- a line of my own\n")
        self.assertEqual(self.post("/api/save", body, status=409)["code"], "changed")
        self.assertFalse(self.path.exists())

    def test_what_the_person_types_cannot_change_the_records_shape(self):
        body = self.said()
        body["answers"]["feel"] = "Fine\n## Next\n- Ladders: ride: ss-5 <script>alert(1)</script>"
        view = self.post("/api/draft", body)
        self.post("/api/save", {**body, "days": [d["row"] for d in view["days"]]})
        self.assertEqual(len(planner.read_record(self.last)["next"]), 1)
        self.assertNotIn("ss-5", planner.read_record(self.last)["next"][0])

    def test_the_review_says_what_a_hard_session_did_to_its_ladder(self):
        original = self.last.read_text(encoding="utf-8")
        for workout, effort, line, step in (
                ("th-1", 5, "th-1 at 5/10 → below the current step, no change", "th-2"),
                ("th-4", 9, "th-4 at 9/10 → above the current step, no change", "th-2"),
                ("th-3", 6, "th-3 at 6/10 → climb", "th-4")):
            with self.subTest(workout):
                self.last.write_text(original.replace("| th-2 ", f"| {workout} ", 1).replace(
                    "level: normal", "level: light"), encoding="utf-8")
                body, view = self.draft(done={"Tue": {"mark": "done", "effort": effort},
                                              "Thu": {"mark": "done", "effort": 8}})
                self.post("/api/save", {**body, "days": [d["row"] for d in view["days"]]})
                self.assertIn(f"- Ladders: {line} · run-tempo-2 at 8/10 → repeat", self.last.read_text(encoding="utf-8"))
                self.assertIn(step, planner.read_record(self.last)["next"][0])
                (self.dir / "weeks" / "2026-W45.md").unlink()

    def test_after_weeks_without_a_plan_the_steps_can_drop(self):
        body, view = self.draft(ladders="drop")  # no week was left out, so there's nothing to choose
        self.assertEqual(view["days"][1]["row"]["workouts"], ["vo2-2"])
        self.today = dt.date(2026, 11, 22)
        self.assertEqual(self.draft()[1]["days"][1]["row"]["workouts"], ["vo2-2"])  # it's optional
        body, view = self.draft(ladders="drop")
        self.assertEqual(view["days"][1]["row"]["workouts"], ["vo2-1"])
        self.post("/api/save", body)
        self.assertIn("ss-1 · th-2 · vo2-1", planner.read_record(self.last)["next"][0])

    def test_the_drop_is_kept_when_last_week_was_already_looked_back_at(self):
        shutil.copyfile(EXAMPLES / "2026-W44.md", self.last)
        self.today = dt.date(2026, 11, 22)
        body, _ = self.draft(ladders="drop", done={})
        self.post("/api/save", body)
        self.assertIn("ss-1 · th-2 · vo2-1", planner.read_record(self.last)["next"][0])
        text = self.last.read_text(encoding="utf-8")
        review = (EXAMPLES / "2026-W44.md").read_text(encoding="utf-8").partition("## Review\n")[2].partition("\n\n## Next")[0]
        self.assertIn("## Review\n" + review + "\n- After 3 weeks without a plan", text)
        self.assertIn("| ✓ 6   |", text)

    def test_a_record_already_looked_back_at_stays_as_it_is(self):
        shutil.copyfile(EXAMPLES / "2026-W44.md", self.last)
        body, _ = self.draft(done={})
        self.post("/api/save", body)
        self.assertEqual(self.last.read_bytes(), (EXAMPLES / "2026-W44.md").read_bytes())

    def test_a_new_number_after_a_test_goes_in_the_profile(self):
        self.last.write_text(self.last.read_text(encoding="utf-8").replace(
            "| Quality        | th-2             |", "| Test | ftp-ramp-test |"), encoding="utf-8")
        body = self.said(done={"Tue": {"mark": "done"}})
        body["answers"]["ftp"] = "lots"
        self.post("/api/draft", body, status=422)
        body["answers"]["ftp"] = "245"
        view = self.post("/api/draft", body)
        self.post("/api/save", {**body, "days": [d["row"] for d in view["days"]]})
        self.assertEqual(icu.load_profile()["ftp"], "245")
        self.assertIn("ftp: 245", self.path.read_text(encoding="utf-8"))
        self.assertEqual((self.dir / "profile.md").read_text(encoding="utf-8"),
                         example_profile().replace("ftp: 230", "ftp: 245"))

    def test_a_number_that_cannot_go_in_the_profile_is_only_told(self):
        self.last.write_text(self.last.read_text(encoding="utf-8").replace(
            "| Quality        | th-2             |", "| Test | ftp-ramp-test |"), encoding="utf-8")
        body = self.said(done={"Tue": {"mark": "done"}})
        body["answers"]["ftp"] = "245"
        days = [d["row"] for d in self.post("/api/draft", body)["days"]]
        with mock.patch.object(solo.solo_profile, "save", side_effect=OSError("disk full")):
            got = self.post("/api/save", {**body, "days": days})
        self.assertEqual(got["note"], "The week is saved, but the new number isn't in your profile: disk full.")
        self.assertTrue(self.path.exists())

    def test_a_number_without_a_test_is_ignored(self):
        body, _ = self.draft()
        body["answers"]["ftp"] = "300"
        self.post("/api/save", body)
        self.assertEqual(icu.load_profile()["ftp"], "230")


class FirstWeek(Planning):
    def records(self):
        pass

    def test_a_first_week_starts_from_the_starting_steps(self):
        self.assertIsNone(self.post("/api/start")["last"])
        body = {"choices": {"level": "normal"}}
        self.assertEqual(self.post("/api/choices", body)["recommended"], "normal")
        view = self.post("/api/draft", body)
        self.assertEqual(view["days"][1]["row"]["workouts"], ["ss-2"])
        self.post("/api/save", {**body, "days": [d["row"] for d in view["days"]]})
        self.assertEqual(len(planner.load_records()), 1)


class NoLadders(Planning):
    profile = "profile-home.md"

    def test_the_other_kinds_are_offered_and_a_mobility_session_names_its_exercises(self):
        body, _ = self.draft(done={})
        got = {k["name"]: k["options"] for k in self.post("/api/kinds", {**body, "day": "Wed"})["options"]}
        self.assertEqual(list(got), ["Strength", "Mobility", "Walk", "Rest", "Other"])
        self.assertEqual([o["label"] for o in got["Strength"]], ["Strength", "Mobility, then strength"])
        self.assertIn("Cat-cow", got["Mobility"][0]["about"])
        self.assertIn("Pilates class", [o["label"] for o in got["Other"]])

    def records(self):
        self.last = self.unreviewed("profile-home-2026-W45.md", "2026-W45.md")
        self.today = dt.date(2026, 11, 8)

    def test_a_week_of_strength_and_mobility_can_be_checked_in(self):
        start = self.post("/api/start")
        self.assertFalse(start["last"]["reviewed"])
        done = {d["day"]: {"mark": "done"} for d in start["last"]["days"] if d["marks"]}
        body, view = self.draft(done=done)
        strength = next(d for d in view["days"] if d["session"] == "Strength")
        old = strength["row"]["workouts"][-1]
        self.assertTrue(self.post("/api/swaps", {**body, "day": strength["day"], "exercise": old})["options"])
        self.post("/api/save", body)
        self.today = dt.date(2026, 11, 15)
        self.assertEqual(self.post("/api/start")["last"]["week"], "2026-W46")
        (self.dir / "weeks" / "2026-W46.md").unlink()
        self.assertTrue(self.post("/api/start")["last"]["reviewed"])


class ProfileChanged(Planning):
    """The triathlete's profile, after a week planned with another one."""
    today = dt.date(2026, 11, 8)

    def records(self):
        """A week of strength and mobility, looked back at: no sport had Ladders then."""
        self.last = self.unreviewed("profile-home-2026-W45.md", "2026-W45.md")
        text = re.sub(r"(?m)^(\| (?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) .*\|)[^|]*\|$", r"\1 ✓ |", self.last.read_text(encoding="utf-8"))
        self.last.write_text(text.partition("## Review")[0].rstrip() + "\n\n## Review\n\n- Reported: all of it\n\n## Next\n",
                             encoding="utf-8")

    def next_line(self, line):
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(text[:text.index("## Next")] + f"## Next\n\n- Ladders: {line}\n", encoding="utf-8")

    def test_a_sport_that_became_primary_starts_from_the_starting_steps_and_the_page_says_so(self):
        got = self.post("/api/choices", self.said(done={}))
        self.assertEqual(got["unclear"], [])
        self.assertIn("Hard rides are new in your plan", got["changed"][0])
        body, view = self.draft(done={})
        self.assertEqual(view["days"][1]["row"]["workouts"], ["ss-2"])
        self.post("/api/save", body)
        self.assertIn("Hard rides are new in your plan", (self.dir / "weeks" / "2026-W46.md").read_text(encoding="utf-8"))
        self.assertIn("- Ladders: ride: ss-2 · th-2 · vo2-2 · ride → sweet-spot", self.last.read_text(encoding="utf-8"))
        self.assertEqual(self.post("/api/adjust/open")["week"], "2026-W45")

    def test_a_rotation_that_goes_through_other_ladders_now_is_explained(self):
        profile = self.dir / "profile.md"
        profile.write_text(re.sub(r"(?m)^  run: primary$", "  run: secondary", profile.read_text(encoding="utf-8"))
                           .replace("Quality: run", "Quality: ride"), encoding="utf-8")
        self.next_line("ride: ss-3 · th-3 · vo2-3 · ride → sweet-spot · run: run-tempo-2 · run-th-2 · run-vo2-2 · run → tempo")
        got = self.post("/api/choices", self.said(done={}))
        self.assertIn("takes turns between Threshold and VO2max", got["changed"][0])
        _, view = self.draft(done={})
        self.assertEqual([d["row"]["workouts"] for d in view["days"] if d["session"] == "Quality"], [["th-3"], ["ss-3"]])

    def test_when_the_records_cannot_say_where_the_steps_are_the_person_chooses(self):
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(re.sub(r"\| Tue \|.*", "| Tue | 11-03 | Quality | th-3 | | ✓ 6 |", text), encoding="utf-8")
        said = self.said(done={})
        self.assertEqual(self.post("/api/choices", said)["unclear"], ["ride"])
        self.assertIn("where your hard rides should start", self.post("/api/draft", said, status=422)["error"])
        body, view = self.draft(done={}, start={"ride": "experienced"})
        self.assertEqual(view["days"][1]["row"]["workouts"], ["ss-3"])
        self.post("/api/draft", self.said(done={}, start={"ride": "expert"}), status=422)
        self.post("/api/save", body)
        self.today = dt.date(2026, 11, 15)
        self.assertEqual(self.post("/api/choices", self.said(done={}))["unclear"], [])  # the choice was kept

    def test_looking_back_works_before_the_steps_are_chosen(self):
        self.unreviewed("2026-W44.md")
        self.last.unlink()
        self.earlier("2026-W43", "2026-10-19")
        path = self.dir / "weeks" / "2026-W43.md"
        path.write_text(path.read_text(encoding="utf-8").partition("## Next")[0], encoding="utf-8")
        self.today = SUNDAY
        got = self.post("/api/review", self.said())
        self.assertEqual((got["messages"], got["unanswered"]), ({}, []))
        self.assertEqual(self.post("/api/choices", self.said())["unclear"], ["ride", "run"])

    def test_a_line_that_cannot_be_read_still_stops_the_draft(self):
        self.next_line("ride: ss-2 · th-99 · vo2-2 · ride → sweet-spot")
        self.assertIn("th-99", self.post("/api/draft", self.said(done={}), status=422)["error"])


class Pushing(Planning):
    """Nothing real is ever sent: icu.call is a stub."""
    def connect(self):
        self.sent = []

        def call(method, path, body=None, athlete_id=None, /, **query):
            self.sent.append((method, path, body))
            return body if method == "POST" else []
        self.api.side_effect = call
        icu.ATHLETE = "i1"
        os.environ["INTERVALS_API_KEY"] = KEY

    def test_without_intervals_icu_it_says_so(self):
        body, _ = self.draft()
        self.post("/api/save", body)
        self.assertIn("isn't connected", self.post("/api/push", {"week": "2026-W45"}, status=422)["error"])

    def test_a_week_without_warnings_is_sent(self):
        body, _ = self.draft()
        self.post("/api/save", body)
        self.connect()
        got = self.post("/api/push", {"week": "2026-W45"})
        self.assertGreater(got["pushed"], 5)
        self.assertEqual([s[:2] for s in self.sent], [("PUT", "/events/bulk-delete"), ("POST", "/events/bulk")])

    def test_a_week_with_warnings_is_sent_only_after_a_yes(self):
        body, _ = self.draft()
        option = next(o for o in self.post("/api/moves", {**body, "day": "Tue"})["options"] if o["day"] == "Wed")
        rows = {r["day"]: r for r in option["rows"]}
        self.post("/api/save", {**body, "days": [rows.get(r["day"], r) for r in body["days"]]})
        self.connect()
        got = self.post("/api/push", {"week": "2026-W45"})
        self.assertIn("hard days in a row", " ".join(got["confirm"]))
        self.assertEqual(self.sent, [])
        self.assertIn("pushed", self.post("/api/push", {"week": "2026-W45", "confirmed": True}))

    def test_a_step_above_your_own_warns_in_the_week_at_the_save_and_before_sending(self):
        body, view = self.draft()
        tuesday = dict(view["days"][1]["row"], workouts=["vo2-4"])
        body = self.swapped(body, "Tue", {"row": tuesday})
        said = "is two steps above yours"
        self.assertNotIn("above yours", self.texts(view))
        warning = next(w for w in self.post("/api/week", body)["warnings"] if said in w["text"])
        self.assertEqual((warning["days"], warning["error"]), (["Tue"], False))
        self.assertRegex(warning["text"], r"^Tuesday: VO2max 4.* is two steps above yours, ")
        self.assertIn(said, self.texts(self.post("/api/save", body)))
        self.assertIn(said, (self.dir / "weeks" / "2026-W45.md").read_text(encoding="utf-8"))
        self.connect()
        self.assertIn(said, " ".join(self.post("/api/push", {"week": "2026-W45"})["confirm"]))
        self.assertEqual(self.sent, [])

    def test_records_that_cannot_say_the_steps_do_not_stop_a_saved_week(self):
        body, _ = self.draft()
        self.post("/api/save", body)
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(re.sub(r"- Ladders: ride:.*", "- Ladders: nonsense", text), encoding="utf-8")
        self.assertEqual(self.post("/api/saved", {"week": "2026-W45"})["warnings"], [])

    def test_the_key_never_reaches_the_page(self):
        body, _ = self.draft()
        self.post("/api/save", body)
        self.connect()
        for e in (icu.ApiError(f"refused {KEY}"), icu.PlanError(KEY)):
            self.api.side_effect = e
            c = self.request("POST", "/api/push", json.dumps({"week": "2026-W45"}), self.headers())
            self.assertGreaterEqual(c[0], 400)
            self.assertNotIn(KEY.encode(), c[2])

    def test_only_a_saved_week_can_be_named(self):
        for week in ("../profile", "2026-W99", None, 5):
            self.post("/api/push", {"week": week}, status=422)
            self.post("/api/saved", {"week": week}, status=422)


if __name__ == "__main__":
    unittest.main()
