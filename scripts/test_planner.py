"""Tests for planner.py. Run with: python3 -m unittest discover -s scripts
(on Windows: py -m unittest discover -s scripts)

Every Record and profile here is invented, or comes from examples/."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import planner  # noqa: E402
from test_icu import EXAMPLE_WEEK, athlete_dir, example_profile  # noqa: E402

RIDER = {"tiers": {"ride": "primary", "strength": "secondary"}, "experience": "some"}
RUNNER = {"tiers": {"run": "primary"}, "experience": "some"}
BOTH = {"tiers": {"ride": "primary", "run": "primary"}, "experience": "some"}
RIDE_NEXT = "- Ladders: ride: ss-2 · th-3 · vo2-2 · Tue → vo2max"


def record(test, rows=None, next_lines="", level="normal", week=45):
    """A Week Record read back from disk. `rows` maps day to (Session, Workout, Done)."""
    start = icu.dt.date.fromisocalendar(2026, week, 1)
    lines = []
    for i, day in enumerate(icu.DAYS):
        session, workouts, done = (rows or {}).get(day, ("Recovery", "", ""))
        date = start + icu.dt.timedelta(days=i)
        lines.append(f"| {day} | {date:%m-%d} | {session} | {workouts} | | {done} |")
    d = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, d)
    path = Path(d, "week.md")
    path.write_text(f"---\nweek: 2026-W{week}\nstart: {start}\nlevel: {level}\nload_warning: none\n"
                    "---\n\n## Plan\n\n| Day | Date | Session | Workout | Add-on | Done |\n"
                    "|---|---|---|---|---|---|\n" + "\n".join(lines)
                    + f"\n\n## Review\n\n## Next\n\n{next_lines}\n", encoding="utf-8")
    return planner.read_record(path)


class Planner(unittest.TestCase):
    def setUp(self):
        athlete_dir(self, None)  # the Core Bank alone
        self.bank = icu.load_bank()

    def read(self, next_lines, profile=RIDER):
        return planner.read_state([record(self, next_lines=next_lines)], profile, self.bank)


class ReadState(Planner):
    def test_steps_by_sport_and_the_rotating_slot(self):
        s = self.read(RIDE_NEXT)
        self.assertEqual(s["ride"]["steps"], {"sweet-spot": 2, "threshold": 3, "vo2max": 2})
        self.assertEqual(s["ride"]["rotating"], "vo2max")

    def test_the_example_record_holds_both_sports(self):
        profile = icu.split_frontmatter(example_profile())[0]
        s = planner.read_state([planner.read_record(EXAMPLE_WEEK)], profile, self.bank)
        self.assertEqual(s["ride"]["steps"], {"sweet-spot": 2, "threshold": 3, "vo2max": 2})
        self.assertEqual(s["ride"]["rotating"], "vo2max")
        self.assertEqual(s["run"]["steps"], {"run-tempo": 2, "run-threshold": 2, "run-vo2max": 2})
        self.assertEqual(s["run"]["rotating"], "run-threshold")

    def test_the_older_form_means_ride_and_its_other_lines_are_ignored(self):
        s = self.read("- Ladders: ss-2 · th-2 · vo2-2 · Tue → threshold\n"
                      "- Strength → str-b · Add-on → addon-upper\n"
                      "- Last FTP test: 2026-10-20\n- Last run test: 2026-10-03")
        self.assertEqual(s["ride"]["steps"], {"sweet-spot": 2, "threshold": 2, "vo2max": 2})
        self.assertEqual(s["ride"]["rotating"], "threshold")

    def test_a_line_it_cannot_read_is_quoted(self):
        for line, why in (
                ("- Ladders: ride: ss-2 · th-9 · vo2-2 · Tue → vo2max", "th-9"),
                ("- Ladders: ride: ss-2 · th-3 · Tue → vo2max", "no vo2max step"),
                ("- Ladders: ride: ss-2 · ss-3 · th-3 · vo2-2 · Tue → vo2max", "sweet-spot twice"),
                ("- Ladders: ride: ss-2 · th-3 · vo2-2 · Tue → hills", "hills"),
                ("- Ladders: ride: ss-2 · th-3 · vo2-2", "rotating"),
                ("- Tuesday's ride: th-3 again", "th-3")):
            with self.subTest(line=line):
                with self.assertRaises(planner.StateError) as cm:
                    self.read(line)
                self.assertIn(line[2:], str(cm.exception))
                self.assertIn(why, str(cm.exception))
                self.assertIn("2026-W45", str(cm.exception))

    def test_a_rotating_ladder_the_new_slots_leave_out_becomes_the_first_of_the_new_ones(self):
        line = "- Ladders: ride: ss-2 · th-3 · vo2-2 · ride → sweet-spot"
        both = self.read(line + " · run: run-tempo-1 · run-th-1 · run-vo2-1 · run → tempo", BOTH)
        self.assertEqual(both["ride"]["rotating"], "sweet-spot")
        self.assertNotIn("changed", both["ride"])
        alone = self.read(line)["ride"]  # run isn't Primary any more, so ride has both slots
        self.assertEqual((alone["rotating"], alone["changed"]), ("threshold", "rotation"))
        self.assertEqual(alone["steps"], {"sweet-spot": 2, "threshold": 3, "vo2max": 2})

    def test_without_a_ladders_line_a_sport_no_record_has_had_starts_fresh(self):
        rows = {"Tue": ("Strength", "kb-row, kb-swing, push-up", "✓"), "Thu": ("Endurance", "end-ride-60", "✓")}
        ride = planner.read_state([record(self, rows)], RIDER, self.bank)["ride"]
        self.assertEqual((ride["steps"]["threshold"], ride["rotating"], ride["changed"]), (2, "threshold", "new"))

    def test_a_missing_ladders_line_is_not_a_fresh_start_when_the_sport_was_there_before(self):
        easy = record(self, {"Tue": ("Endurance", "end-ride-60", "✓")})
        hard = record(self, {"Tue": ("Quality", "th-3", "✓ 6")}, week=44)
        for records in ([record(self, {"Tue": ("Quality", "th-3", "✓ 6")})], [hard, easy],
                        [record(self, {"Tue": ("Test", "ftp-ramp-test, test-spin", "✓")})],
                        [record(self, next_lines=RIDE_NEXT, week=44), easy]):
            with self.assertRaisesRegex(planner.StepsUnclear, "2026-W45.*ride") as cm:
                planner.read_state(records, RIDER, self.bank)
            self.assertEqual(cm.exception.sports, ["ride"])
        run = {"Thu": ("Quality", "run-tempo-2", "✓ 6")}  # a line that leaves out a sport the week had
        with self.assertRaises(planner.StepsUnclear) as cm:
            planner.read_state([record(self, run, RIDE_NEXT)], BOTH, self.bank)
        self.assertEqual(cm.exception.sports, ["run"])

    def test_the_athlete_chooses_where_an_unclear_sport_starts(self):
        records = [record(self, {"Tue": ("Quality", "th-3", "✓ 6")})]
        ride = planner.read_state(records, RIDER, self.bank, {"ride": "experienced", "run": "new"})["ride"]
        self.assertEqual((ride["steps"]["threshold"], ride["rotating"], ride["changed"]), (3, "threshold", "chosen"))
        self.assertEqual(planner.read_state([record(self, next_lines=RIDE_NEXT)], RIDER, self.bank,
                                            {"ride": "new"})["ride"]["steps"]["threshold"], 3)  # it's clear: no choice

    def test_a_sport_that_became_primary_since_starts_from_its_experience(self):
        s = self.read("- Ladders: ride: ss-3 · th-3 · vo2-3 · ride → vo2max", BOTH)
        self.assertEqual(s["ride"]["steps"]["sweet-spot"], 3)
        self.assertEqual(s["run"]["steps"], {"run-tempo": 2, "run-threshold": 2, "run-vo2max": 2})

    def test_no_primary_sport_with_ladders_has_no_state(self):
        self.assertEqual(self.read("", {"tiers": {"strength": "primary", "run": "secondary"}}), {})


class StartingState(Planner):
    def start(self, profile, experience="some"):
        return planner.read_state([], {**profile, "experience": experience}, self.bank)

    def test_the_step_comes_from_experience(self):
        for experience, step in (("new", 1), ("some", 2), ("experienced", 3)):
            with self.subTest(experience=experience):
                steps = self.start(RIDER, experience)["ride"]["steps"]
                self.assertEqual(steps, {"sweet-spot": step, "threshold": step, "vo2max": step})

    def test_the_rotating_slot_starts_on_its_first_ladder(self):
        self.assertEqual(self.start(RIDER)["ride"]["rotating"], "threshold")  # two slots
        both = self.start(BOTH)                                               # one slot each
        self.assertEqual(both["ride"]["rotating"], "sweet-spot")
        self.assertEqual(both["run"]["rotating"], "run-tempo")

    def test_missing_experience_is_a_profile_problem(self):
        with self.assertRaisesRegex(icu.ProfileError, "experience"):
            planner.read_state([], {"tiers": {"ride": "primary"}}, self.bank)


class ReadDone(unittest.TestCase):
    def test_every_done_value(self):
        for text, mark, effort, sport, cut in (
                ("✓", "done", None, None, None), ("✓ 6", "done", 6, None, None),
                ("✓ 10", "done", 10, None, None), ("~", "partly", None, None, None),
                ("✗", "missed", None, None, None), ("↔ run", "swapped", None, "run", None),
                ("", None, None, None, None),
                ("✓ 8 (2 cut)", "done", 8, None, 2), ("~ (1 cut)", "partly", None, None, 1)):
            with self.subTest(done=text):
                done = {"mark": mark, "effort": effort, "sport": sport, "cut": cut}
                self.assertEqual(planner.read_done(text), done)
                self.assertEqual(planner.done_text(done), text)

    def test_no_reps_cut_is_left_out(self):
        self.assertEqual(planner.done_text({"mark": "done", "effort": 7, "cut": 0}), "✓ 7")

    def test_anything_else_is_an_error(self):
        for text in ("yes", "✓ 11", "✓ 0", "↔", "↔ chess", "✓ 8 (0 cut)", "✗ (2 cut)",
                     "✓ (2 cut)", "✓ 8 (two cut)", "✓ 8 2 cut"):
            with self.subTest(done=text), self.assertRaisesRegex(planner.StateError, "Done"):
                planner.read_done(text)


class NextState(Planner):
    """Ladders go in at ss-2, th-3, vo2-2, with VO2max next in the rotating slot."""
    def after(self, rows, state=None, level="normal", profile=RIDER):
        r = record(self, rows, level=level)
        return planner.next_state(r, state or self.read(RIDE_NEXT, profile), self.bank)

    def step(self, done, state=None, level="normal"):
        """Sweet Spot's step after ss-2 on a Thursday."""
        s = self.after({"Thu": ("Quality", "ss-2", done)}, state, level)
        return s["ride"]["steps"]["sweet-spot"]

    def test_the_example_week_gives_the_next_block_it_records(self):
        profile = icu.split_frontmatter(example_profile())[0]
        before = self.read("- Ladders: ride: ss-2 · th-2 · vo2-2 · ride → threshold · "
                           "run: run-tempo-2 · run-th-2 · run-vo2-2 · run → tempo", profile)
        example = planner.read_record(EXAMPLE_WEEK)
        self.assertEqual(planner.next_state(example, before, self.bank),
                         planner.read_state([example], profile, self.bank))

    def test_seven_or_below_climbs(self):
        self.assertEqual(self.step("✓ 7"), 3)
        self.assertEqual(self.step("✓ 4"), 3)

    def test_eight_or_one_rep_cut_short_repeats(self):
        self.assertEqual(self.step("✓ 8"), 2)
        self.assertEqual(self.step("✓ 6 (1 cut)"), 2)
        self.assertEqual(self.step("~ (1 cut)"), 2)

    def test_partly_done_with_nothing_more_known_repeats_and_is_not_a_failure(self):
        s = self.after({"Thu": ("Quality", "ss-2", "~")})["ride"]
        self.assertEqual((s["steps"]["sweet-spot"], s["failed"]), (2, {}))

    def test_two_failed_attempts_in_a_row_drop_a_step(self):
        for done in ("✓ 9", "✓ 7 (2 cut)", "~ (3 cut)"):
            with self.subTest(done=done):
                once = self.after({"Thu": ("Quality", "ss-2", done)})
                self.assertEqual(once["ride"]["steps"]["sweet-spot"], 2)
                self.assertEqual(once["ride"]["failed"], {"sweet-spot": 1})
                twice = self.after({"Thu": ("Quality", "ss-2", done)}, once)
                self.assertEqual(twice["ride"]["steps"]["sweet-spot"], 1)
                self.assertEqual(twice["ride"]["failed"], {})

    def test_a_missed_session_between_failures_is_not_an_attempt(self):
        failed = self.after({"Thu": ("Quality", "ss-2", "✓ 9")})
        missed = self.after({"Thu": ("Quality", "ss-2", "✗")}, failed)
        self.assertEqual(missed["ride"]["steps"]["sweet-spot"], 2)
        self.assertEqual(self.step("✓ 9", state=missed), 1)

    def test_a_repeat_between_failures_breaks_the_row(self):
        failed = self.after({"Thu": ("Quality", "ss-2", "✓ 9")})
        repeated = self.after({"Thu": ("Quality", "ss-2", "✓ 8")}, failed)
        self.assertEqual(self.step("✓ 9", state=repeated), 2)

    def test_the_bottom_step_does_not_drop(self):
        low = self.read("- Ladders: ride: ss-1 · th-1 · vo2-1 · Tue → vo2max")
        for _ in range(2):
            low = self.after({"Thu": ("Quality", "ss-1", "✓ 10")}, low)
        self.assertEqual(low["ride"]["steps"]["sweet-spot"], 1)

    def test_the_top_step_holds(self):
        top = self.read("- Ladders: ride: ss-5 · th-4 · vo2-4 · Tue → vo2max")
        s = self.after({"Tue": ("Quality", "vo2-4", "✓ 6"), "Thu": ("Quality", "ss-5", "✓ 5")}, top)
        self.assertEqual(s["ride"]["steps"], {"sweet-spot": 5, "threshold": 4, "vo2max": 4})

    def test_a_step_above_done_well_moves_to_one_past_it(self):
        for wid, done, step in (("ss-3", "✓ 7", 4), ("ss-4", "✓ 5", 5), ("ss-5", "✓ 7", 5)):  # held at the top
            with self.subTest(wid):
                s = self.after({"Thu": ("Quality", wid, done)})["ride"]
                self.assertEqual((s["steps"]["sweet-spot"], s["failed"]), (step, {}))

    def test_a_step_above_that_was_too_hard_changes_nothing(self):
        failed = self.after({"Thu": ("Quality", "ss-2", "✓ 9")})
        for before in (self.read(RIDE_NEXT), failed):
            for done in ("✓ 8", "✓ 6 (1 cut)", "~", "✓ 10", "✓ 7 (2 cut)", "✗"):
                with self.subTest(done=done, failed=before["ride"]["failed"]):
                    self.assertEqual(self.after({"Thu": ("Quality", "ss-4", done)}, before), before)

    def test_a_step_below_changes_nothing_and_does_not_break_a_run_of_failures(self):
        failed = self.after({"Thu": ("Quality", "ss-2", "✓ 9")})
        for before in (self.read(RIDE_NEXT), failed):
            for done in ("✓ 3", "✓ 8", "~", "✓ 10", "✗"):
                with self.subTest(done=done, failed=before["ride"]["failed"]):
                    self.assertEqual(self.after({"Thu": ("Quality", "ss-1", done)}, before), before)

    def test_a_light_week_counts_like_any_other(self):
        self.assertEqual(self.step("✓ 6", level="light"), 3)
        once = self.after({"Thu": ("Quality", "ss-2", "✓ 9")}, level="light")
        self.assertEqual(self.step("✓ 9", once, "light"), 1)
        s = self.after({"Tue": ("Quality", "vo2-2", "✓ 6")}, level="light")
        self.assertEqual(s["ride"]["rotating"], "threshold")

    def test_the_sweet_spot_a_light_week_is_given_changes_nothing(self):
        before = self.read(RIDE_NEXT)
        self.assertEqual(self.after({"Tue": ("Quality", "ss-1", "✓ 4")}, before, "light"), before)

    def test_two_sessions_of_one_ladder_count_in_day_order(self):
        for first, second, step, failed in (
                (("ss-2", "✓ 6"), ("ss-3", "✓ 6"), 4, {}),                 # up, then up from there
                (("ss-2", "✓ 6"), ("ss-2", "✓ 9"), 3, {}),                 # by then it's a step below
                (("ss-2", "✓ 9"), ("ss-2", "✓ 9"), 1, {}),
                (("ss-4", "✓ 9"), ("ss-2", "✓ 9"), 2, {"sweet-spot": 1}),
                (("ss-2", "✓ 9"), ("ss-4", "✓ 6"), 5, {})):
            with self.subTest(first=first, second=second):
                s = self.after({"Tue": ("Quality", *first), "Thu": ("Quality", *second)})["ride"]
                self.assertEqual((s["steps"]["sweet-spot"], s["failed"]), (step, failed))

    def test_a_retest_drops_every_ladder_of_its_sport_only(self):
        both = self.read("- Ladders: ride: ss-2 · th-3 · vo2-1 · ride → vo2max · "
                         "run: run-tempo-3 · run-th-2 · run-vo2-2 · run → threshold", BOTH)
        ftp = self.after({"Tue": ("Test", "ftp-ramp-test, test-spin", "✓")}, both)
        self.assertEqual(ftp["ride"]["steps"], {"sweet-spot": 1, "threshold": 2, "vo2max": 1})
        self.assertEqual(ftp["run"], both["run"])
        run = self.after({"Thu": ("Test", "run-test-20", "✓")}, both)
        self.assertEqual(run["run"]["steps"], {"run-tempo": 2, "run-threshold": 1, "run-vo2max": 1})
        self.assertEqual(run["ride"], both["ride"])

    def test_a_missed_test_drops_nothing(self):
        before = self.read(RIDE_NEXT)
        self.assertEqual(self.after({"Tue": ("Test", "ftp-ramp-test, test-spin", "✗")}, before), before)

    def test_two_slots_alternate_threshold_and_vo2max(self):
        s = self.after({"Tue": ("Quality", "vo2-2", "✓ 7"), "Thu": ("Quality", "ss-2", "✓ 7")})
        self.assertEqual(s["ride"]["rotating"], "threshold")
        s = self.after({"Tue": ("Quality", "th-3", "✓ 9"), "Thu": ("Quality", "ss-3", "✓ 7")}, s)
        self.assertEqual(s["ride"]["rotating"], "vo2max")

    def test_run_alone_rotates_the_same_way_and_climbs(self):
        s = self.read("- Ladders: run: run-tempo-2 · run-th-2 · run-vo2-2 · Tue → threshold", RUNNER)
        s = self.after({"Tue": ("Quality", "run-th-2", "✓ 7"),
                        "Thu": ("Quality", "run-tempo-2", "✓ 8")}, s)
        self.assertEqual(s["run"]["steps"], {"run-tempo": 2, "run-threshold": 3, "run-vo2max": 2})
        self.assertEqual(s["run"]["rotating"], "run-vo2max")

    def test_one_slot_goes_through_all_three_ladders(self):
        for sport, ids in (("ride", ("ss-2", "th-2", "vo2-2")),
                           ("run", ("run-tempo-2", "run-th-2", "run-vo2-2"))):
            state, seen = planner.read_state([], BOTH, self.bank), []
            for wid in ids:
                state = self.after({"Tue": ("Quality", wid, "✓ 8")}, state)
                seen.append(state[sport]["rotating"])
            with self.subTest(sport=sport):
                ladders = planner.LADDERS[sport]
                self.assertEqual(seen, [ladders[1], ladders[2], ladders[0]])

    def test_the_rotation_waits_until_its_session_is_done(self):
        for done in ("✗", "~"):
            with self.subTest(done=done):
                s = self.after({"Tue": ("Quality", "vo2-2", done), "Thu": ("Quality", "ss-2", "✓ 7")})
                self.assertEqual(s["ride"]["rotating"], "vo2max")

    def test_the_rotation_moves_on_for_the_athletes_step_or_one_above(self):
        for wid, done, then in (("vo2-1", "✓ 5", "vo2max"), ("vo2-2", "✓ 9", "threshold"), ("vo2-4", "✓ 6", "threshold"),
                                ("vo2-4", "✓ 10", "threshold"), ("vo2-4", "~", "vo2max"), ("th-4", "✓ 6", "vo2max")):
            with self.subTest(wid=wid, done=done):
                self.assertEqual(self.after({"Tue": ("Quality", wid, done)})["ride"]["rotating"], then)

    def test_two_sessions_of_the_rotating_ladder_move_it_on_once(self):
        s = self.after({"Tue": ("Quality", "vo2-2", "✓ 6"), "Thu": ("Quality", "vo2-3", "✓ 6")})
        self.assertEqual(s["ride"]["rotating"], "threshold")

    def test_a_missing_or_unreadable_answer_is_asked_for(self):
        for done, why in (("", "no Done value"), ("✓", "effort"), ("↔ run", "swapped"), ("ok", "'ok'")):
            with self.subTest(done=done):
                with self.assertRaises(planner.StateError) as cm:
                    self.after({"Thu": ("Quality", "ss-2", done)})
                self.assertIn("2026-W45, Thu", str(cm.exception))
                self.assertIn(why, str(cm.exception))

    def test_the_state_passed_in_is_not_changed(self):
        before = self.read(RIDE_NEXT)
        self.after({"Tue": ("Quality", "vo2-2", "✓ 9")}, before)
        self.assertEqual(before, self.read(RIDE_NEXT))


class FailuresFromRecords(Planner):
    """The Next block doesn't hold failed attempts, so read_state looks back for them."""
    NEXT = "- Ladders: ride: ss-2 · th-3 · vo2-2 · Tue → vo2max"

    def failed(self, *weeks):
        records = [record(self, {"Thu": ("Quality", wid, done)}, self.NEXT, level, 40 + i)
                   for i, (wid, done, level) in enumerate(weeks)]
        return planner.read_state(records, RIDER, self.bank)["ride"]["failed"]

    def test_a_failure_is_found_past_weeks_without_an_attempt(self):
        self.assertEqual(self.failed(("ss-2", "✓ 9", "normal"), ("ss-2", "✗", "normal"),
                                     ("ss-1", "✓ 3", "light"), ("th-3", "✓ 8", "normal")),
                         {"sweet-spot": 1})

    def test_reps_cut_short_count_from_the_done_cell(self):
        self.assertEqual(self.failed(("ss-2", "~ (2 cut)", "normal")), {"sweet-spot": 1})
        self.assertEqual(self.failed(("ss-2", "✓ 7 (2 cut)", "normal"), ("ss-2", "✓ 7 (1 cut)", "normal")), {})

    def test_a_later_attempt_ends_the_row(self):
        self.assertEqual(self.failed(("ss-2", "✓ 9", "normal"), ("ss-2", "✓ 8", "normal")), {})

    def test_a_light_week_counts(self):
        self.assertEqual(self.failed(("ss-2", "✓ 9", "light")), {"sweet-spot": 1})
        self.assertEqual(self.failed(("ss-2", "✓ 9", "normal"), ("ss-2", "✓ 8", "light")), {})

    def test_other_steps_are_no_failures_and_do_not_end_the_row(self):
        self.assertEqual(self.failed(("ss-3", "✓ 9", "normal"), ("ss-1", "✓ 9", "normal")), {})
        self.assertEqual(self.failed(("ss-2", "✓ 9", "normal"), ("ss-1", "✓ 4", "normal"), ("ss-4", "✓ 9", "normal")),
                         {"sweet-spot": 1})

    def test_failures_from_before_the_ladder_moved_do_not_count(self):
        def weeks(*rows):
            return planner.read_state([
                record(self, {"Thu": ("Quality", wid, done)}, f"- Ladders: ride: ss-{step} · th-3 · vo2-2 · Tue → vo2max",
                       week=40 + i) for i, (wid, done, step) in enumerate(rows)], RIDER, self.bank)["ride"]["failed"]
        self.assertEqual(weeks(("ss-2", "✓ 9", 2), ("ss-3", "✓ 6", 4), ("ss-4", "✓ 9", 4), ("ss-4", "✓ 9", 3),
                               ("ss-3", "✓ 9", 3), ("ss-3", "✓ 9", 2)), {})
        self.assertEqual(weeks(("ss-2", "✓ 9", 2), ("ss-3", "✗", 1), ("ss-1", "✓ 6", 2)), {})  # eased back in between
        self.assertEqual(weeks(("ss-3", "✓ 8", 3), ("ss-2", "✓ 9", 2)), {})  # it was below their step then


def wellness(days=60, ctl=50.0, atl=55.0, ramp=2.0, before=0):
    """intervals.icu wellness rows, oldest first: `before` days with no rides yet, then `days`
    with some, the last one at these numbers."""
    first = icu.dt.date(2026, 9, 1)
    rows = [dict(id=str(first + icu.dt.timedelta(days=i)), ctl=0 if i < before else 30.0,
                 atl=0 if i < before else 30.0, rampRate=0.5) for i in range(before + days)]
    rows[-1].update(ctl=ctl, atl=atl, rampRate=ramp)
    return rows


class LoadWarnings(unittest.TestCase):
    def warn(self, levels=("normal",), fitness=None, tier="primary"):
        records = [dict(week=f"2026-W{40 + i}", level=l) for i, l in enumerate(levels)]
        found = planner.load_warnings(records, fitness, {"tiers": {"ride": tier}})
        self.assertEqual([w["rule"] for w in found],
                         ["2 push weeks", "3 normal+ weeks", "form <= -20", "ramp > 6"])
        return [w["status"] for w in found]

    def test_two_push_weeks(self):
        self.assertEqual(self.warn(("light", "push", "push"))[0], "triggered")
        for levels in (("push", "push", "normal"), ("push", "light", "push"), ("push",), ()):
            with self.subTest(levels=levels):
                self.assertEqual(self.warn(levels)[0], "clear")

    def test_three_normal_or_push_weeks(self):
        self.assertEqual(self.warn(("normal", "push", "normal"))[1], "triggered")
        for levels in (("normal", "light", "normal"), ("normal", "normal"), ("push",) * 3 + ("light",)):
            with self.subTest(levels=levels):
                self.assertEqual(self.warn(levels)[1], "clear")

    def test_form_on_the_latest_day(self):
        for atl, status in ((70.0, "triggered"), (69.9, "clear")):
            with self.subTest(atl=atl):
                self.assertEqual(self.warn(fitness=wellness(atl=atl))[2:], [status, "clear"])

    def test_ramp_on_the_latest_day(self):
        for ramp, status in ((6.1, "triggered"), (6, "clear")):
            with self.subTest(ramp=ramp):
                self.assertEqual(self.warn(fitness=wellness(ramp=ramp))[2:], ["clear", status])

    def test_the_latest_day_is_the_newest_one_with_numbers_whatever_the_order(self):
        rows = wellness(atl=80.0, ramp=8)
        rows.append(dict(id="2026-12-01", ctl=None, atl=None))
        self.assertEqual(self.warn(fitness=rows[::-1])[2:], ["triggered", "triggered"])

    def test_six_weeks_of_ride_history_are_needed(self):
        stretched = dict(atl=90.0, ramp=9)
        self.assertEqual(self.warn(fitness=wellness(days=42, before=20, **stretched))[2:],
                         ["triggered", "triggered"])
        for fitness in (wellness(days=41, before=20, **stretched), [], None):
            with self.subTest(days=len(fitness or [])):
                self.assertEqual(self.warn(fitness=fitness)[2:], ["not enough data yet"] * 2)

    def test_fitness_rules_need_ride_primary_or_secondary(self):
        rows = wellness(atl=90.0, ramp=9)
        self.assertEqual(self.warn(fitness=rows, tier="secondary")[2:], ["triggered"] * 2)
        for tier in ("occasional", None):
            with self.subTest(tier=tier):
                self.assertEqual(self.warn(("push", "push"), rows, tier), ["triggered", "clear", "n/a", "n/a"])


if __name__ == "__main__":
    unittest.main()
