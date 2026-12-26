"""Tests for the solo page's Setup (solo_setup.py), over HTTP on 127.0.0.1. Run with:
python3 -m unittest discover -s scripts (on Windows: py -m unittest discover -s scripts)

Every .env and profile here is a temporary file. Nothing reaches intervals.icu."""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import planner  # noqa: E402
import solo_setup  # noqa: E402
from test_icu import example_profile  # noqa: E402
from test_solo import KEY, Page  # noqa: E402

STARTERS = {"walks", "home", "gym", "riding", "triathlon"}


class SetupPage(Page):
    profile = None

    def setUp(self):
        super().setUp()
        self.env = self.dir / "temporary.env"
        p = mock.patch.object(solo_setup, "ENV_FILE", self.env)
        p.start()
        self.addCleanup(p.stop)
        self.path = self.dir / "profile.md"

    def records(self):
        pass

    def open(self, **body):
        return self.post("/api/setup", body)

    def check(self, form):
        return self.post("/api/setup/check", {"form": form})

    def save(self, got, status=200, **more):
        return self.post("/api/setup/save", {"form": got["form"], "version": got["version"], **more}, status=status)

    def text(self):
        return self.path.read_text(encoding="utf-8")


class FirstTime(SetupPage):
    def test_without_a_profile_it_offers_the_five_starters(self):
        got = self.open()
        self.assertFalse(got["exists"])
        self.assertIsNone(got["form"])
        self.assertEqual({s["id"] for s in got["starters"]}, STARTERS)
        self.assertTrue(all(s["text"].startswith("This is for you if") for s in got["starters"]))

    def test_a_starter_brings_nothing_of_the_invented_person(self):
        for name in STARTERS:
            with self.subTest(name):
                form = self.open(starter=name)["form"]
                self.assertEqual([form[f] for f in ("easy_run_pace", "threshold_run_pace", "ftp", "lthr", "max_hr", "notes")],
                                 [""] * 6)
                self.assertEqual((form["other"], form["avoid"]), ([], []))
                self.assertNotIn("other:", str(form))

    def test_every_starter_follows_the_rules_and_drafts_every_level(self):
        for name in STARTERS:
            with self.subTest(name):
                self.path.unlink(missing_ok=True)
                got = self.open(starter=name)
                self.assertEqual(got["view"]["problems"], [])
                self.assertEqual(got["view"]["gaps"], [])
                if got["view"]["shown"]["easy_run_pace"]:
                    got["form"]["easy_run_pace"] = "6:00-6:30"
                self.save(got, starter=name)
                for level in icu.ROUNDS:
                    week = self.post("/api/draft", {"choices": {"level": level}})
                    self.assertEqual([w for w in week["warnings"] if w["error"]], [])
                    self.assertEqual((week["empty"], week["gaps"]), ([], []))

    def test_no_profile_to_a_saved_first_week(self):
        with mock.patch.dict(os.environ, {"ATHLETE_DIR": str(self.dir / "new" / "athlete")}):
            self.assertEqual(self.post("/api/start")["problem"], "no-profile")
            got = self.open(starter="walks")
            saved = self.save(got, starter="walks")
            self.assertIsNone(saved["note"])
            self.assertIsNone(self.post("/api/start")["problem"])
            week = self.post("/api/draft", {"choices": {"level": "normal"}})
            body = {"choices": {"level": "normal"}, "days": [d["row"] for d in week["days"]]}
            self.post("/api/save", body)
            self.assertEqual(len(planner.load_records()), 1)
            self.assertEqual(planner.load_profile()["setup"], {"sync_verified": "no", "strava_connected": "no"})

    def test_a_profile_made_meanwhile_is_not_replaced(self):
        got = self.open(starter="walks")
        self.path.write_text(example_profile(), encoding="utf-8")
        self.assertEqual(self.save(got, status=409, starter="walks", replace=True)["code"], "profile-changed")
        self.assertEqual(self.text(), example_profile())

    def test_what_was_typed_lands_in_the_file(self):
        got = self.open(starter="riding")
        got["form"].update(easy_run_pace="6:00 - 6:30", ftp="190", lthr="", max_hr="180", notes="Sore knee.\nEasy on squats.")
        got["form"]["places"].append({"name": "The gym!", "tags": ["pool", "barbell"]})
        got["form"]["other"].append({"id": None, "name": 'Choir "loud", weekly', "minutes": "90", "counts_as": "recovery"})
        self.save(got, starter="riding")
        profile = planner.load_profile()
        self.assertEqual((profile["easy_run_pace"], profile["ftp"], profile["max_hr"]), ("6:00–6:30/km", "190", "180"))
        self.assertNotIn("lthr", profile)
        self.assertEqual(list(profile["places"]), ["home", "the-gym"])
        self.assertEqual(profile["other"][0]["name"], "Choir 'loud', weekly")
        self.assertEqual(profile["notes"], "Sore knee.\nEasy on squats.")


class Changing(SetupPage):
    profile = "profile.md"

    def test_opening_and_saving_changes_nothing(self):
        for name in ("profile.md", "profile-home.md", "profile-gym.md", "profile-riding.md", "profile-walks.md"):
            with self.subTest(name):
                self.path.write_text(example_profile(name), encoding="utf-8")
                self.save(self.open())
                self.assertEqual(self.text(), example_profile(name))

    def test_a_new_number_changes_only_its_line(self):
        got = self.open()
        got["form"]["ftp"] = "245"
        after = self.save(got)
        self.assertEqual(self.text(), example_profile().replace("ftp: 230", "ftp: 245"))
        after["form"]["ftp"] = "250"  # and the page can go on from there
        self.save(after)

    def test_one_template_day_changes_only_its_cell(self):
        got = self.open()
        got["form"]["templates"]["light"]["Sat"] = "Strength: strength"
        self.save(got)
        self.assertEqual(self.text(), example_profile().replace(
            "| Sat | Recovery: rest |", "| Sat | Strength: strength |"))

    def test_unknown_fields_tags_and_activities_stay(self):
        text = example_profile().replace("ftp: 230", "ftp: 230\nshoe_size: 44").replace("[pool, hr-strap]", "[pool, sauna]")
        self.path.write_text(text, encoding="utf-8")
        got = self.open()
        got["form"]["places"][1]["tags"].append("barbell")
        self.save(got)
        self.assertEqual(self.text(), text.replace("[pool, sauna]", "[pool, sauna, barbell]"))

    def test_a_profile_with_odd_values_still_opens_and_keeps_what_is_not_changed(self):
        text = (example_profile("profile-home.md").replace("[mobility+strength]", "[mobility+strength, yoga+walk]")
                .replace("days_per_week: 4", "days_per_week: 7").replace("Thu: other:pilates", "Thu: other:pilates and tea")
                .replace("| Sun | Recovery: rest |", "| Sun | |"))
        self.path.write_text(text, encoding="utf-8")
        got = self.open()
        self.assertEqual([(p["level"], p["day"]) for p in got["view"]["problems"] if p["fatal"]], [("light", "Sun")])
        got["form"]["templates"]["light"]["Sun"] = "Recovery: rest"
        self.save(got)
        self.assertIn("yoga+walk", self.text())
        self.assertIn("Thu: other:pilates and tea", self.text())
        self.assertIn("days_per_week: 6", self.text())

    def test_a_file_that_changed_is_not_overwritten(self):
        got = self.open()
        self.path.write_text(example_profile("profile-gym.md"), encoding="utf-8")
        got["form"]["ftp"] = "245"
        self.assertEqual(self.save(got, status=409)["code"], "profile-changed")
        self.assertEqual(self.text(), example_profile("profile-gym.md"))

    def test_a_starter_needs_a_yes_and_keeps_what_is_yours(self):
        got = self.open(starter="walks")
        self.assertIn("already have a profile", self.save(got, status=422, starter="walks")["error"])
        self.assertEqual(self.text(), example_profile())
        self.save(got, starter="walks", replace=True)
        profile = planner.load_profile()
        self.assertEqual(profile["tiers"], {"strength": "primary", "walk": "primary", "mobility": "secondary"})
        self.assertIn("Rides are outdoors", profile["notes"])
        self.assertEqual(profile["setup"]["strava_connected"], "yes")
        self.assertIn("How the rules in", self.text())

    def test_dropping_a_sport_takes_its_numbers_along_and_says_so(self):
        got = self.open()
        del got["form"]["tiers"]["ride"]
        view = self.check(got["form"])["view"]
        self.assertFalse(view["shown"]["ftp"])
        self.assertIn("FTP", view["removed"])
        self.assertTrue([p for p in view["problems"] if p["level"] == "light" and p["day"] == "Fri"])
        self.save(got)
        self.assertNotIn("ftp", planner.load_profile())

    def test_it_is_committed_when_the_folder_is_a_repo(self):
        def git(*args):
            return subprocess.run(["git", "-C", str(self.dir), *args], capture_output=True, encoding="utf-8", check=True).stdout
        git("init", "--quiet")
        git("config", "user.email", "test@example.com")
        git("config", "user.name", "Test")
        git("config", "commit.gpgsign", "false")
        got = self.open()
        got["form"]["ftp"] = "245"
        self.assertIsNone(self.save(got)["note"])
        self.assertEqual(git("log", "--format=%s"), "Setup: profile\n")

    def test_new_gaps_go_in_the_notes_and_leave_again(self):
        got = self.open()
        got["form"]["places"][1]["tags"] = []
        after = self.save(got)
        self.assertEqual(self.text().count("every swim needs a pool"), 1)
        self.assertNotIn("every swim needs a pool", after["form"]["notes"])
        after["form"]["places"][1]["tags"] = ["pool", "hr-strap"]
        self.save(after)
        self.assertEqual(planner.load_profile()["notes"], planner.read_profile(example_profile())["notes"])

    def test_a_changed_setting_leaves_hand_written_gaps_alone(self):
        self.path.write_text(example_profile().replace("[pool, hr-strap]", "[]"), encoding="utf-8")
        before = self.text()
        got = self.open()
        got["form"]["ftp"] = "245"
        self.save(got)
        self.assertEqual(self.text(), before.replace("ftp: 230", "ftp: 245"))


class Checks(SetupPage):
    profile = "profile.md"

    def refused(self, field, **changes):
        got = self.open()
        got["form"].update(changes)
        errors = self.check(got["form"])["view"]["errors"]
        self.assertEqual([e["field"] for e in errors if e["fatal"]], [field])
        self.save(got, status=422)
        self.assertEqual(self.text(), example_profile())

    def test_what_cannot_be_used_is_refused_with_a_reason(self):
        self.refused("ftp", ftp="lots")
        self.refused("max_hr", max_hr="20")
        self.refused("easy_run_pace", easy_run_pace="fast")
        self.refused("tiers", tiers={})
        self.refused("places", places=[])
        self.refused("avoid", avoid=["made-up"])
        self.refused("other", other=[{"id": None, "name": " ", "minutes": "30", "counts_as": "training"}])

    def test_a_day_the_check_in_could_not_read_is_refused(self):
        got = self.open()
        got["form"]["places"].pop()
        self.assertTrue(any(p["fatal"] for p in self.check(got["form"])["view"]["problems"]))
        self.assertIn("Friday", self.save(got, status=422)["error"])

    def test_a_request_that_is_not_the_pages_is_refused(self):
        for change in ({"tiers": []}, {"tiers": {"ride": "best"}}, {"days": "9"}, {"places": ["home"]},
                       {"templates": {}}, {"fixed": {"Mon": "rest\nftp: 1"}}, {"notes": 5}, {"pairings": ["ride+run"]}):
            got = self.open()
            got["form"].update(change)
            with self.subTest(change):
                self.post("/api/setup/check", {"form": got["form"]}, status=422)
        got["form"] = self.open()["form"]
        got["form"]["templates"]["light"]["Mon"] = "Recovery: rest |\n## Notes"
        self.post("/api/setup/check", {"form": got["form"]}, status=422)
        self.post("/api/setup", {"starter": "../../profile"}, status=422)

    def test_the_chosen_value_is_always_among_the_options(self):
        for name in ("profile.md", "profile-home.md"):
            self.path.write_text(example_profile(name), encoding="utf-8")
            got = self.open()
            for level, days in got["form"]["templates"].items():
                for day, value in days.items():
                    self.assertIn(value, [o["value"] for o in got["view"]["days"][level][day]])

    def test_tests_are_never_brought_up(self):
        said = str(self.open()) + str(self.open(starter="riding"))
        self.assertNotRegex(said, r"(?i)\b(ftp|run|ramp|fitness) test|retest")


class Connecting(SetupPage):
    profile = "profile.md"
    ENV = "# mine\r\nOTHER_SECRET=hunter2\nINTERVALS_ATHLETE_ID=i1\n#INTERVALS_ATHLETE_ID=i0\nLAST=caf\xe9"

    def connect(self, me=None, athlete="i1"):
        self.api.side_effect = None
        self.api.return_value = me or {"id": "i1", "name": "<b>Ada</b>"}
        icu.ATHLETE = athlete
        os.environ["INTERVALS_API_KEY"] = KEY

    def test_the_id_changes_only_its_line(self):
        self.env.write_bytes(self.ENV.encode("latin-1"))
        os.chmod(self.env, 0o600)
        got = self.post("/api/setup/athlete-id", {"id": " i777 "})
        self.assertEqual(got, {"id": "i777"})
        self.assertEqual(self.env.read_bytes(), self.ENV.replace("ID=i1\n", "ID=i777\n").encode("latin-1"))
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        self.assertEqual(icu.ATHLETE, "i777")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["profile.md", "temporary.env", "weeks"])

    def test_the_id_is_added_when_there_is_none(self):
        self.post("/api/setup/athlete-id", {"id": "i7"})
        self.assertEqual(self.env.read_text(), "INTERVALS_ATHLETE_ID=i7\n")
        self.env.write_text("A=1")
        self.post("/api/setup/athlete-id", {"id": "i8"})
        self.assertEqual(self.env.read_text(), "A=1\nINTERVALS_ATHLETE_ID=i8\n")

    def test_only_an_id_can_be_saved(self):
        for bad in ("", None, "i1\nINTERVALS_API_KEY=x", "abc", 5, KEY):
            self.post("/api/setup/athlete-id", {"id": bad}, status=422)
        self.assertFalse(self.env.exists())

    def test_nothing_else_in_env_reaches_the_page(self):
        self.env.write_bytes(self.ENV.encode("latin-1"))
        said = [self.open(), self.post("/api/setup/guide"), self.post("/api/setup/athlete-id", {"id": "i7"}),
                self.post("/api/setup/connection")]
        with mock.patch("os.replace", side_effect=OSError("hunter2")), mock.patch("traceback.print_exc"):
            said.append(self.post("/api/setup/athlete-id", {"id": "i8"}, status=500))
        self.assertNotIn("hunter2", str(said))

    def test_the_connection(self):
        self.assertEqual(self.post("/api/setup/connection")["status"], "no-key")
        self.api.assert_not_called()
        self.connect()
        self.assertEqual(self.post("/api/setup/connection"), {"status": "ok", "id": "i1", "name": "<b>Ada</b>"})
        self.assertEqual(self.api.call_args[0], ("GET", "", None, "0"))
        self.connect(me={"id": "i2", "name": "Ada"})
        self.assertEqual(self.post("/api/setup/connection")["status"], "other-id")
        self.connect(athlete=None)
        self.assertEqual(self.post("/api/setup/connection")["status"], "no-id")
        self.api.side_effect = icu.ApiError(f"no {KEY}")
        self.assertNotIn(KEY, str(self.post("/api/setup/connection", status=502)))

    def test_the_key_file_is_made_empty_and_never_touched_again(self):
        key = self.dir / "key"
        with mock.patch.object(icu, "KEY_FILE", key):
            self.assertEqual(self.post("/api/setup/key-file"), {"path": str(key)})
            self.assertEqual(key.read_text(), "")
            key.write_text("mine")
            self.post("/api/setup/key-file")
            self.assertEqual(key.read_text(), "mine")

    def test_the_guide_is_the_doc(self):
        got = self.post("/api/setup/guide")
        said = " ".join(s["text"] for b in got["blocks"] for line in b["lines"] for s in line)
        doc = (icu.ROOT / "docs" / "intervals-icu.md").read_text(encoding="utf-8")
        for heading in re.findall(r"^## (.+)", doc, re.M):
            self.assertIn(heading, said)
        self.assertNotRegex(said, r"\*\*|\]\(|`|<http")
        links = {s["href"] for b in got["blocks"] for line in b["lines"] for s in line if "href" in s}
        self.assertIn("https://intervals.icu/settings", links)
        self.assertTrue(all(l.startswith("https://") for l in links))


if __name__ == "__main__":
    unittest.main()
