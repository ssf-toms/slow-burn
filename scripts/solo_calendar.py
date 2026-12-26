"""The solo page's calendar file: a saved week as iCalendar (RFC 5545), for any calendar app.

Its events are the ones a push would send (icu.prepare_push), so the two can't disagree. Each
keeps its external_id as UID, so an app that supports it updates the event when a newer file is
imported.
"""
import datetime as dt
import re

import icu
import solo_checkin
import solo_week

LINE = 75  # bytes in a line, without its CRLF


def calendar(body, today):
    """A saved week as a file: {name, text}."""
    path = solo_checkin.record(body)
    monday = icu.parse_week(path)[1][0]["date"]
    # A push deletes "Check-in needed" once the next week is planned. A file can't, so it's left out.
    events = [e for e in icu.prepare_push(path, allow_warnings=True, today=today)["events"]
              if not e["external_id"].endswith("-checkin-needed")]
    return dict(name=f"Slow Burn {solo_week.date_text(monday)}.ics",
                text=ics(events, dt.datetime.now(dt.timezone.utc)))


def ics(events, made):
    """intervals.icu events as the text of a calendar file. `made` is when, in UTC."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Slow Burn//Week Plan//EN", "CALSCALE:GREGORIAN"]
    for e in events:
        date = dt.date.fromisoformat(e["start_date_local"][:10])
        lines += ["BEGIN:VEVENT", f"UID:{e['external_id']}", f"DTSTAMP:{made:%Y%m%dT%H%M%SZ}",
                  f"DTSTART;VALUE=DATE:{date:%Y%m%d}", f"DTEND;VALUE=DATE:{date + dt.timedelta(days=1):%Y%m%d}",
                  f"SUMMARY:{escaped(e['name'])}", f"DESCRIPTION:{escaped(readable(e['description']))}",
                  "TRANSP:TRANSPARENT", "END:VEVENT"]
    return "".join(folded(line) + "\r\n" for line in [*lines, "END:VCALENDAR"])


def readable(text):
    """What intervals.icu would format or leave open, in plain words."""
    for pace, feel in solo_week.PACE_BY_FEEL.items():
        text = text.replace(icu.placeholder(pace), feel)
    return re.sub(r"\*\*(.+?)\*\*", r"\1", text)


def escaped(text):
    """A TEXT value: line breaks, and the characters that mean something in the file."""
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text)
    return re.sub(r"([\\;,])", r"\\\1", text).replace("\n", "\\n")


def folded(line):
    """A long line goes on in the next one after a space, never in the middle of a character."""
    out, size = "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > LINE:
            out, size = out + "\r\n ", 1
        out, size = out + ch, size + n
    return out


ROUTES = {"/api/calendar": calendar}
