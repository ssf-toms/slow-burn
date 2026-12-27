"""Tests for writing Week Records (the end of planner.py). Run with:
python3 -m unittest discover -s scripts (on Windows: py -m unittest discover -s scripts)

Every Record and profile here is invented, or comes from examples/. Saves go to temporary
folders, and commits to temporary repos that ignore the user's git config."""
import contextlib
import copy
import datetime as dt
import io
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import planner  # noqa: E402
from test_icu import EXAMPLES, athlete_dir, example_profile  # noqa: E402

EXAMPLE_PROFILES = {"2026-W44.md": "profile.md", "profile-2026-W45.md": "profile.md",
                    "profile-gym-2026-W45.md": "profile-gym.md",
                    "profile-home-2026-W45.md": "profile-home.md"}
DONE = {"Mon": "✓", "Tue": "✓ 8 (1 cut)", "Wed": "↔ ride", "Thu": "✗", "Fri": "~", "Sat": "✓", "Sun": "✓"}


def git(d, *args):
    r = subprocess.run(["git", "-C", str(d), *args], capture_output=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout


class Records(unittest.TestCase):
    """An athlete folder holding the triathlete's profile and their Light week, 2026-W45."""
    def setUp(self):
        self.use("profile.md")
        patcher = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            **{f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
               for what, value in (("NAME", "Sam"), ("EMAIL", "sam@example.com"))}})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.last = self.put("profile-2026-W45.md", "2026-W45.md")

    def use(self, profile):
        self.dir = athlete_dir(self, example_profile(profile))
        (self.dir / "weeks").mkdir()
        self.bank, self.profile = icu.load_bank(), icu.load_profile()

    def put(self, example, name):
        path = self.dir / "weeks" / name
        shutil.copyfile(EXAMPLES / example, path)
        return path

    def text(self, path):
        return path.read_bytes().decode("utf-8")

    def plan(self, week=46, **changes):
        """A valid new week: a copy of the example Light week, `week` as its number."""
        _fm, days = icu.parse_week(EXAMPLES / "profile-2026-W45.md")
        for i, d in enumerate(days):
            d["date"] = dt.date.fromisocalendar(2026, week, i + 1)
        return {"level": "light", "load_warning": None, "days": days, "reasoning": "A quiet week.",
                **changes}

    def review(self, **changes):
        record = planner.open_record(self.last)
        state = planner.starting_sport("ride", self.profile, self.bank)
        run = planner.starting_sport("run", self.profile, self.bank)
        return {"path": self.last, "version": record["version"], "done": DONE,
                "lines": ["Rides (intervals.icu): none", "Felt fine"],
                "state": {"ride": state, "run": run}, **changes}

    def checkin(self, plan=None, review=None):
        return planner.save_checkin(plan or self.plan(), self.bank, self.profile, review)

    def adjust(self, days, changes=(("2026-11-06", "too tired → rest"),), reason="tired", **kw):
        kw.setdefault("version", planner.open_record(self.last)["version"])
        return planner.save_adjustment(self.last, kw["version"], days, changes, reason,
                                       self.bank, self.profile, kw.get("today", dt.date(2026, 11, 2)))

    def leftovers(self):
        return [p.name for p in (self.dir / "weeks").iterdir() if p.suffix != ".md"]


class NewRecord(Records):
    def test_every_example_reads_back_as_the_same_plan(self):
        for example, profile in EXAMPLE_PROFILES.items():
            with self.subTest(example):
                self.use(profile)
                fm, days = icu.parse_week(EXAMPLES / example)
                saved = self.checkin(self.plan(level=fm["level"], days=days))
                again, read = icu.parse_week(saved["paths"][0])
                self.assertEqual(read, days)
                self.assertEqual(again, fm)

    def test_it_is_laid_out_as_the_format_says(self):
        saved = self.checkin(self.plan(load_warning="form <= -20; accepted"))
        self.assertEqual(saved["paths"], [self.dir / "weeks" / "2026-W46.md"])
        text = self.text(saved["paths"][0])
        self.assertTrue(text.startswith(
            '---\nweek: 2026-W46\nstart: 2026-11-09\nlevel: light\n'
            'load_warning: "form <= -20; accepted"\nftp: 230\n---\n\n# 2026-W46 · Light\n\n## Plan\n\n'
            "| Day | Date  | Session   | Workout      | Add-on | Done |\n"
            "|-----|-------|-----------|--------------|--------|------|\n"
            "| Mon | 11-09 | Recovery  |              |        |      |\n"
            "| Tue | 11-10 | Quality   | ss-1         |        |      |\n"), text)
        self.assertTrue(text.endswith("## Reasoning\n\nA quiet week.\n\n## Adjustments\n\n## Review\n"), text)
        self.assertEqual(planner.read_record(saved["paths"][0])["load_warning"], "form <= -20; accepted")

    def test_a_place_an_extension_and_an_unplanned_day_survive(self):
        plan = self.plan(level="push")
        by = {d["day"]: d for d in plan["days"]}
        by["Mon"].update(session="", workouts=[])
        by["Tue"].update(workouts=["th-2"], extend=("th-2", 15))
        by["Sat"].update(session="Endurance", place="gym", workouts=["swim-steady-2500"])
        saved = self.checkin(plan)
        self.assertEqual(icu.parse_week(saved["paths"][0])[1], plan["days"])

    def test_ftp_is_left_out_when_ride_is_not_tiered(self):
        self.use("profile-home.md")
        _fm, days = icu.parse_week(EXAMPLES / "profile-home-2026-W45.md")
        self.profile["ftp"] = "230"
        self.assertNotIn("ftp", self.text(self.checkin(self.plan(level="normal", days=days))["paths"][0]))

    def test_a_heading_typed_into_the_reasoning_stays_text(self):
        saved = self.checkin(self.plan(reasoning="Busy.\r\n## Next\n- Ladders: nonsense"))
        self.assertEqual(planner.read_record(saved["paths"][0])["next"], [])

    def test_an_existing_record_is_never_overwritten(self):
        before = self.last.read_bytes()
        with self.assertRaises(planner.RecordExists) as cm:
            self.checkin(self.plan(week=45))
        self.assertEqual(cm.exception.path, self.last)
        self.assertEqual(self.last.read_bytes(), before)

    def test_an_error_stops_the_save_and_a_warning_does_not(self):
        plan = self.plan()
        plan["days"][1]["workouts"] = ["ss-99"]
        with self.assertRaisesRegex(icu.PlanProblems, "not in Bank: ss-99"):
            self.checkin(plan, self.review())
        self.assertEqual([p.name for p in (self.dir / "weeks").iterdir()], ["2026-W45.md"])
        self.assertNotIn("✓", self.text(self.last))
        plan["days"][1]["workouts"] = ["vo2-2"]
        self.checkin(plan)

    def test_what_would_not_read_back_is_not_saved(self):
        for changes in ({"load_warning": "form <= -20"}, {"level": "medium"}):
            with self.subTest(**changes), self.assertRaises(icu.PlanError):
                self.checkin(self.plan(**changes))
        plan = self.plan()
        plan["days"][1]["workouts"] = ["ss-1 | ss-2"]
        with self.assertRaises(icu.PlanError):
            self.checkin(plan)
        self.assertEqual(self.leftovers(), [])

    def test_a_crash_while_replacing_leaves_no_half_record(self):
        before = self.last.read_bytes()
        with mock.patch.object(planner.os, "replace", side_effect=OSError("disk gone")), \
                self.assertRaises(OSError):
            self.checkin(review=self.review())
        self.assertEqual(self.last.read_bytes(), before)
        self.assertEqual([p.name for p in (self.dir / "weeks").iterdir()], ["2026-W45.md"])


class Review(Records):
    def test_only_done_review_and_next_change(self):
        before = self.text(self.last)
        saved = self.checkin(review=self.review())
        self.assertEqual([p.name for p in saved["paths"]], ["2026-W45.md", "2026-W46.md"])
        after = self.text(self.last)
        self.assertEqual({d["day"]: d["done"] for d in icu.parse_week(self.last)[1]}, DONE)
        head, review = after.split("\n## Review\n")
        self.assertEqual(review, "\n- Rides (intervals.icu): none\n- Felt fine\n\n## Next\n\n"
                         "- Ladders: ride: ss-2 · th-2 · vo2-2 · ride → sweet-spot · "
                         "run: run-tempo-2 · run-th-2 · run-vo2-2 · run → tempo\n")
        for old, new in zip(before.splitlines(), head.splitlines()):
            if old[:5] not in {f"| {d}" for d in DONE}:
                self.assertEqual(new, old)
            else:
                self.assertEqual(new.rsplit("|", 2)[0], old.rsplit("|", 2)[0])
        self.assertEqual(len(head.splitlines()), len(before.splitlines()))

    def test_a_hand_edited_guided_record_keeps_its_quirks(self):
        self.last.write_bytes((
            "---\nweek: 2026-W45\nstart: 2026-11-02\nlevel: light\nmood: odd   \n---\n# Mine\n\n## Plan\n"
            "|Day|Date|Session|Workout|Add-on|Done|\n|-|-|-|-|-|-|\n"
            "|Mon||Recovery|str-a| | |\n"
            "| Tue | 11-03 | Quality |  ss-1  | | ✓ 5\n"
            "| Wed | | Recovery | | | |  \n| Thu | | Recovery | | | |\n| Fri | | Recovery | | | |\n"
            "| Sat | | Recovery | | | |\n| Sun | | Recovery | | | |\n\ntrailing  \n\n"
            "## Next\n\nold\n\n## Notes\nkeep\tthis").replace("\n", "\r\n").encode())
        self.checkin(review=self.review(done={"Mon": "✓", "Tue": "✓ 6"}, lines=["Good"]))
        self.assertEqual(self.text(self.last), (
            "---\nweek: 2026-W45\nstart: 2026-11-02\nlevel: light\nmood: odd   \n---\n# Mine\n\n## Plan\n"
            "|Day|Date|Session|Workout|Add-on|Done|\n|-|-|-|-|-|-|\n"
            "|Mon||Recovery|str-a| | ✓ |\n| Tue | 11-03 | Quality |  ss-1  | | ✓ 6\n"
            "| Wed | | Recovery | | | |  \n| Thu | | Recovery | | | |\n| Fri | | Recovery | | | |\n"
            "| Sat | | Recovery | | | |\n| Sun | | Recovery | | | |\n\ntrailing  \n\n"
            "## Review\n\n- Good\n\n## Next\n\n- Ladders: ride: ss-2 · th-2 · vo2-2 · ride → sweet-spot · "
            "run: run-tempo-2 · run-th-2 · run-vo2-2 · run → tempo\n\n## Notes\nkeep\tthis"
            ).replace("\n", "\r\n"))

    def test_the_reviews_own_text_stays_and_lines_go_after_it(self):
        head = self.text(self.last).rstrip()
        for own, gap in (("A line of mine", "\n"), ("- mine\n    more  ", ""), ("| a |\n|---|", "\n")):
            with self.subTest(own):
                self.last.write_text(f"{head}\n\n## Review\n\n{own}\n\n## Next\n\n- old\n", encoding="utf-8")
                (self.dir / "weeks" / "2026-W46.md").unlink(missing_ok=True)
                self.checkin(review=self.review())
                self.assertIn(f"## Review\n\n{own}\n{gap}- Rides (intervals.icu): none\n- Felt fine\n\n## Next\n",
                              self.text(self.last))

    def test_the_next_check_in_reads_the_state_back(self):
        review = self.review()
        review["state"]["ride"].update(steps={"sweet-spot": 3, "threshold": 1, "vo2max": 4}, rotating="vo2max")
        self.checkin(review=review)
        state = planner.read_state([planner.read_record(self.last)], self.profile, self.bank)
        self.assertEqual(state["ride"]["steps"], {"sweet-spot": 3, "threshold": 1, "vo2max": 4})
        self.assertEqual(state["ride"]["rotating"], "vo2max")

    def test_the_example_next_block_is_written_the_same(self):
        record = planner.read_record(EXAMPLES / "2026-W44.md")
        state = planner.read_state([record], self.profile, self.bank)
        self.assertEqual(planner.next_lines(state, self.bank), record["next"])

    def test_a_file_changed_since_it_was_opened_is_left_alone(self):
        review = self.review()
        self.last.write_text(self.text(self.last) + "- edited in another window\n", encoding="utf-8")
        before = self.last.read_bytes()
        with self.assertRaises(planner.RecordChanged) as cm:
            self.checkin(review=review)
        self.assertEqual(cm.exception.path, self.last)
        self.assertEqual(self.last.read_bytes(), before)
        self.assertFalse((self.dir / "weeks" / "2026-W46.md").exists())

    def test_a_file_deleted_since_counts_as_changed(self):
        review = self.review()
        self.last.unlink()
        with self.assertRaises(planner.RecordChanged):
            self.checkin(review=review)

    def test_a_done_value_that_cannot_be_read_is_refused(self):
        with self.assertRaisesRegex(planner.StateError, "Tue.*great"):
            self.checkin(review=self.review(done={"Tue": "great"}))


class Adjustment(Records):
    def days(self):
        return copy.deepcopy(icu.parse_week(self.last)[1])

    def test_only_changed_rows_and_the_log_change(self):
        before, days = self.text(self.last), self.days()
        days[4].update(session="Recovery", workouts=[])
        days[5].update(session="Endurance", place="gym", workouts=["swim-easy-1500"])
        self.adjust(days, [("2026-11-06", "too tired → rest"), (dt.date(2026, 11, 7), "swim\ninstead")])
        old, new = before.splitlines(), self.text(self.last).splitlines()
        added = ["- 11-06: too tired → rest", "- 11-07: swim instead"]
        self.assertEqual(new[-5:], ["", "## Adjustments", "", *added])
        rest = [l for l in new if l not in added]
        changed = [l[:5] for l in rest if l.startswith("|") and l not in old]
        self.assertEqual(changed, ["| Fri", "| Sat"])
        self.assertEqual(icu.parse_week(self.last)[1], days)

    def test_the_log_is_appended_to(self):
        shutil.copyfile(EXAMPLES / "2026-W44.md", self.last)
        self.last = self.last.rename(self.last.with_name("2026-W44.md"))
        before = self.text(self.last)
        self.adjust(self.days(), [("2026-11-01", "walked")])
        line = "- 10-28: ran instead of riding (sunny) → run-easy-8-10\n"
        self.assertEqual(self.text(self.last), before.replace(line, line + "- 11-01: walked\n"))

    def test_a_day_that_has_passed_or_has_a_done_value_never_changes(self):
        text = self.text(self.last)
        self.last.write_text(re.sub(r"(\| Sat .*\|)[^|]*\|$", r"\1 ✓ |", text, flags=re.M), encoding="utf-8")
        before, friday = self.last.read_bytes(), dt.date(2026, 11, 6)
        for day, change in ((3, dict(session="Quality", workouts=["th-2"])), (5, dict(session="Quality", workouts=["th-2"])),
                            (3, dict(done="✓")), (4, dict(done="✓")), (6, dict(addon=["bird-dog", "dead-bug"], done="✓"))):
            with self.subTest(day=day, change=change):
                days = self.days()
                days[day].update(change)
                with self.assertRaises(planner.DayPassed):
                    self.adjust(days, today=friday)
                self.assertEqual(self.last.read_bytes(), before)
        days = self.days()
        days[4].update(session="Recovery", workouts=[])  # today itself still can
        self.adjust(days, today=friday)
        self.assertEqual(self.days(), days)

    def test_an_error_or_a_changed_file_stops_it(self):
        days, before = self.days(), self.last.read_bytes()
        with self.assertRaises(planner.RecordChanged):
            self.adjust(days, version="something else")
        days[4]["workouts"] = ["no-such-ride"]
        with self.assertRaises(icu.PlanProblems):
            self.adjust(days)
        self.assertEqual(self.last.read_bytes(), before)
        self.assertEqual(self.leftovers(), [])


class Commits(Records):
    def repo(self):
        git(self.dir, "init", "-q")
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-qm", "Setup")

    def test_a_check_in_commits_both_records_and_nothing_else(self):
        self.repo()
        (self.dir / "profile.md").write_text("half-edited", encoding="utf-8")
        (self.dir / "other.md").write_text("mine", encoding="utf-8")
        git(self.dir, "add", "profile.md")
        saved = self.checkin(review=self.review())
        self.assertIsNone(saved["note"])
        self.assertEqual(git(self.dir, "log", "-1", "--format=%s", "--name-only").split("\n"),
                         ["Check-in 2026-W46: Light", "", "weeks/2026-W45.md", "weeks/2026-W46.md", ""])
        self.assertEqual(git(self.dir, "status", "--porcelain"), "M  profile.md\n?? other.md\n")

    def test_an_adjustment_commits_with_its_reason(self):
        self.repo()
        days = icu.parse_week(self.last)[1]
        days[4].update(session="Recovery", workouts=[])
        self.assertIsNone(self.adjust(days, reason="busy\nFriday")["note"])
        self.assertEqual(git(self.dir, "log", "-1", "--format=%B").strip(),
                         "Adjustment 2026-W45: busy Friday")

    def test_a_repo_without_any_commit_yet_works(self):
        git(self.dir, "init", "-q")
        self.assertIsNone(self.checkin()["note"])

    def test_without_git_or_a_repo_the_save_still_counts(self):
        saved = self.checkin()
        self.assertTrue(saved["paths"][0].exists())
        self.assertIn("isn't a git repo", saved["note"])
        self.assertEqual(saved["reason"], "no-repo")
        git(self.dir, "init", "-q")
        with mock.patch.dict(os.environ, {"PATH": str(self.dir)}):
            saved = self.checkin(self.plan(week=47))
        self.assertTrue(saved["paths"][0].exists())
        self.assertIn("git isn't installed", saved["note"])
        self.assertEqual(saved["reason"], "no-git")

    def test_a_repo_further_up_is_not_committed_to(self):
        inner = self.dir / "athlete"
        (inner / "weeks").mkdir(parents=True)
        shutil.copyfile(self.dir / "profile.md", inner / "profile.md")
        self.repo()
        with mock.patch.dict(os.environ, {"ATHLETE_DIR": str(inner)}):
            self.assertIn("isn't a git repo", self.checkin()["note"])
        self.assertEqual(git(self.dir, "log", "--format=%s"), "Setup\n")

    def test_a_failed_commit_is_only_a_note(self):
        self.repo()
        hook = self.dir / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho no commits today >&2\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        saved = self.checkin()
        self.assertTrue(saved["paths"][0].exists())
        self.assertIn("no commits today", saved["note"])
        self.assertEqual(saved["reason"], "failed")


class SavedRecordsPush(Records):
    def test_push_week_accepts_what_was_saved(self):
        saved = self.checkin(review=self.review())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            icu.main(["icu.py", "push-week", str(saved["paths"][1]), "--dry-run"])
        self.assertIn("2026-11-10  WORKOUT", out.getvalue())


if __name__ == "__main__":
    unittest.main()
