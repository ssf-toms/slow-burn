"""Tests for the solo page's calendar file (solo_calendar.py), over HTTP like test_solo.py. Run with:
python3 -m unittest discover -s scripts (on Windows: py -m unittest discover -s scripts)

The file is read back here by the rules of RFC 5545, without the code that wrote it."""
import datetime as dt
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import icu  # noqa: E402
import test_solo  # noqa: E402  (as a module: imported by name, its tests would run twice)


def read_ics(text):
    """The events of a calendar file, as {property: value}, after checking its lines and frame."""
    raw = text.encode("utf-8")
    assert raw.endswith(b"\r\n") and not re.search(rb"(?<!\r)\n|\r(?!\n)", raw), "lines end in CRLF"
    for line in raw.split(b"\r\n"):
        assert len(line) <= 75, line
        line.decode("utf-8")  # a fold never splits a character
    assert not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text), "no control characters"
    lines = text.replace("\r\n ", "").split("\r\n")[:-1]
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
    events, head = [], {}
    into = head
    for line in lines[1:-1]:
        name, value = re.fullmatch(r"([A-Z-]+(?:;[A-Z]+=[A-Z]+)*):(.*)", line).groups()
        if (name, value) == ("BEGIN", "VEVENT"):
            into = {}
        elif (name, value) == ("END", "VEVENT"):
            events.append(into)
            into = head
        else:
            assert name not in into, f"{name} is there twice"
            into[name] = value
    assert head.get("VERSION") == "2.0" and head.get("PRODID")
    return events


def plain(value):
    """A TEXT value as it was before escaping. Anything left unescaped is a mistake."""
    assert not re.search(r"(?<!\\)(?:\\\\)*[;,]", value), value
    assert not re.search(r"(?<!\\)(?:\\\\)*\\(?![\\;,nN])", value), value
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], value)


class CalendarFile(test_solo.Page):
    """The triathlete's examples/2026-W44.md, saved and running."""
    week = "2026-W44"

    def file(self, week=None):
        return self.post("/api/calendar", {"week": week or self.week})

    def events(self):
        return {e["UID"]: e for e in read_ics(self.file()["text"])}

    def test_it_has_the_events_of_the_push_except_check_in_needed(self):
        push = icu.prepare_push(self.last, allow_warnings=True)["events"]
        got = self.events()
        self.assertEqual(list(got), [
            "tp-2026-W44-Tue",
            "tp-2026-W44-Wed", "tp-2026-W44-Wed-addon", "tp-2026-W44-Thu", "tp-2026-W44-Sat", "tp-2026-W44-Sun",
            "tp-2026-W44-checkin"])
        for e in push:
            if e["external_id"] in got:
                self.assertEqual(plain(got[e["external_id"]]["SUMMARY"]), e["name"])
        ride = next(e for e in push if e["external_id"] == "tp-2026-W44-Tue")
        self.assertEqual(plain(got["tp-2026-W44-Tue"]["DESCRIPTION"]), ride["description"])

    def test_a_mobility_add_on_has_its_two_rounds(self):
        text = self.last.read_text(encoding="utf-8")
        self.last.write_text(text.replace("bear-crawl, glute-bridge-march, band-pull-apart", "cat-cow, couch-stretch"),
                             encoding="utf-8")
        e = self.events()["tp-2026-W44-Wed-addon"]
        self.assertEqual(plain(e["SUMMARY"]), "Add-on (2 rounds)")
        self.assertTrue(plain(e["DESCRIPTION"]).startswith("2 rounds, moving slowly"))

    def test_each_event_takes_the_whole_day_and_does_not_block_it(self):
        e = self.events()["tp-2026-W44-Sat"]
        self.assertEqual((e["DTSTART;VALUE=DATE"], e["DTEND;VALUE=DATE"], e["TRANSP"]),
                         ("20261031", "20261101", "TRANSPARENT"))
        self.assertRegex(e["DTSTAMP"], r"^\d{8}T\d{6}Z$")

    def test_the_file_is_named_after_its_monday(self):
        self.assertEqual(self.file()["name"], "Slow Burn 26 October.ics")

    def test_markdown_and_unknown_paces_are_put_in_plain_words(self):
        path = self.dir / "profile.md"
        path.write_text(re.sub(r".*_run_pace:.*\n", "", path.read_text(encoding="utf-8")), encoding="utf-8")
        text = "\n".join(plain(e["DESCRIPTION"]) for e in self.events().values())
        self.assertNotRegex(text, r"\*\*|_run_pace")
        self.assertIn("a pace you could race for about an hour", text)
        self.assertIn("- Warm-up: 400 m easy", text)

    def test_special_characters_and_long_text_survive(self):
        said = "Ünïcode 🚴‍♀️ → ′ ½; one, two: \\n isn't a break\\\n\n- 日本語" + "é🚴" * 60 + "\x07"
        push = {"week": self.week, "stale": [], "warnings": [], "events": [icu.note_event(
            "A, b; c\\d\r\nEND:VEVENT", said, dt.date(2026, 10, 27), "tp-2026-W44-Tue")]}
        with mock.patch.object(icu, "prepare_push", return_value=push):
            e = self.events()["tp-2026-W44-Tue"]
        self.assertEqual(plain(e["SUMMARY"]), "A, b; c\\d\nEND:VEVENT")
        self.assertEqual(plain(e["DESCRIPTION"]), said[:-1])

    def test_uids_stay_the_same_when_the_week_changes(self):
        before = self.events()
        self.last.write_text(self.last.read_text(encoding="utf-8").replace("th-2  ", "ss-2  "), encoding="utf-8")
        after = self.events()
        self.assertEqual(list(before), list(after))
        self.assertNotEqual(before["tp-2026-W44-Tue"]["SUMMARY"], after["tp-2026-W44-Tue"]["SUMMARY"])

    def test_only_a_saved_week_can_be_named(self):
        for week in ("../profile", "2026-W99", 5):
            self.post("/api/calendar", {"week": week}, status=422)


if __name__ == "__main__":
    unittest.main()
