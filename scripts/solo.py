#!/usr/bin/env python3
"""Plan your week without Claude, on a page in your own browser (ADR 0006).

Usage:
  solo.py [--port N] [--no-browser]

Opens the page and keeps running until you press Ctrl+C. It reads and writes athlete/, or
$ATHLETE_DIR when that is set. The page can only be reached from this computer.

This file is the server: which requests are allowed, the page's files, and errors. The page's
files are in scripts/solo/. (That folder must have no __init__.py, or `import solo` would find
it instead of this file.) What the page asks for is answered by the modules in MODULES. Each has
ROUTES, {path: function(request body, today) -> dict}: to add one, write the module and list it.
"""
import datetime as dt
import errno
import hmac
import json
import os
import secrets
import sys
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import icu
import planner
import solo_adjust
import solo_calendar
import solo_checkin
import solo_profile
import solo_setup

MODULES = (solo_checkin, solo_adjust, solo_calendar, solo_setup)
HOST = "127.0.0.1"
PORT = 8765
PAGE = Path(__file__).resolve().parent / "solo"
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}
MAX_BODY = 512 * 1024  # bytes: a week with its reasons is a few KB
TOKEN_HEADER = "X-Slow-Burn-Token"
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                               "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
                               "form-action 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class Refused(Exception):
    """A request that isn't the page's own, or can't be read."""
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def page_files():
    """{URL path: file} for everything the server may send. Nothing else is ever opened."""
    files = {f"/{p.relative_to(PAGE).as_posix()}": p for p in PAGE.rglob("*") if p.suffix in TYPES}
    return {**files, "/": PAGE / "index.html"}


def routes():
    return {path: answer for m in MODULES for path, answer in m.ROUTES.items()}


def problem(e):
    """(status, code, message) for an error the page can explain. The page acts on some codes."""
    if isinstance(e, planner.RecordExists):
        return 409, "exists", "This week already has a plan, saved from somewhere else."
    if isinstance(e, planner.RecordChanged):
        return 409, "changed", "A saved week was changed somewhere else after you opened this page."
    if isinstance(e, planner.DayPassed):
        return 409, "passed", str(e)
    if isinstance(e, solo_profile.ProfileChanged):
        return 409, "profile-changed", str(e)
    if isinstance(e, icu.ApiError):
        return 502, "intervals", str(e)
    if isinstance(e, icu.ProfileError):
        return 422, "profile", f"There's a problem in your Athlete Profile: {e}"
    if isinstance(e, icu.BankError):
        return 422, "bank", f"There's a problem in the Workout Bank: {e}"
    if isinstance(e, icu.PlanError):
        return 422, "plan", str(e)
    return None


def without_key(text):
    """The API key never goes to the page, whatever an error may hold."""
    try:
        key = icu.api_key()
    except (icu.ApiError, OSError, ValueError):
        return text
    return text.replace(json.dumps(key, ensure_ascii=False)[1:-1], "***").replace(key, "***")


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "SlowBurn", ""
    timeout = 30  # seconds: a connection that sends nothing doesn't keep its thread

    def do_GET(self):
        self.answer(self.get)

    def do_POST(self):
        self.answer(self.post)

    def answer(self, make):
        try:
            status, kind, body = make()
        except Refused as e:
            status, kind, body = self.json(e.status, dict(error=str(e), code="refused"))
        except Exception as e:
            known = problem(e)
            if not known:  # a bug: the details are for the terminal
                traceback.print_exc()
                known = 500, "bug", ("Something went wrong in Slow Burn. The window where you started it "
                                     "says more.")
            status, kind, body = self.json(known[0], dict(error=known[2], code=known[1]))
        self.reply(status, kind, body)

    def get(self):
        self.check_sender()
        path = self.path.split("?")[0]
        file = self.server.files.get(path)
        if not file:
            raise Refused(404, "There's no such page.")
        body = file.read_bytes()
        if path in ("/", "/index.html"):
            body = body.replace(b"{{token}}", self.server.token.encode())
        return 200, TYPES[file.suffix], body

    def post(self):
        raw = self.read_body()  # before refusing, so the browser gets to read the answer
        self.check_sender(changes=True)
        answer = self.server.routes.get(self.path)
        if not answer:
            raise Refused(404, "There's no such page.")
        if self.headers.get_content_type() != "application/json":
            raise Refused(415, "Only JSON can be sent here.")
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            raise Refused(400, "That request can't be read.")
        return self.json(200, answer(body, self.server.today()))

    def read_body(self):
        length = self.headers.get("Content-Length")
        if length is None or self.headers.get("Transfer-Encoding"):
            raise Refused(411, "The request must say how long it is.")
        if not (length.isascii() and length.isdigit()):
            raise Refused(400, "That request can't be read.")
        if int(length) > MAX_BODY:
            raise Refused(413, "That's more than Slow Burn can take at once.")
        return self.rfile.read(int(length))

    def check_sender(self, changes=False):
        """Only the page itself may ask, because it can write files and push. The Host check stops
        another website pointing its own name at this server, Origin and the token stop other
        pages from sending requests here."""
        port = self.server.server_address[1]
        host = self.headers.get("Host")
        if host not in (f"{HOST}:{port}", f"localhost:{port}"):
            raise Refused(403, "This page can only be opened on the computer it runs on.")
        origin = self.headers.get("Origin")
        if origin != f"http://{host}" and (changes or origin is not None):
            raise Refused(403, "That request didn't come from the Slow Burn page.")
        token = self.headers.get(TOKEN_HEADER) or ""
        if changes and not hmac.compare_digest(token.encode(), self.server.token.encode()):
            raise Refused(403, "Slow Burn was started again since you opened this page. Reload the page.")

    @staticmethod
    def json(status, data):
        text = json.dumps(data, ensure_ascii=False)
        return status, "application/json", without_key(text).encode("utf-8")

    def reply(self, status, kind, body):
        try:
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            for name, value in HEADERS.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            pass  # the page was closed or reloaded meanwhile

    def send_error(self, code, message=None, explain=None):
        """What http.server refuses by itself, such as another method."""
        self.close_connection = True
        self.reply(*self.json(code, dict(error="That request can't be read.", code="refused")))

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let two programs share a port.
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):  # a dropped connection isn't worth a word
            super().handle_error(request, client_address)


def make_server(port=PORT, today=dt.date.today):
    """The server, listening but not yet answering: on `port`, or any free one if it's taken."""
    try:
        server = Server((HOST, port), Handler)
    except OSError as e:
        if e.errno not in (errno.EADDRINUSE, errno.EACCES):
            raise
        server = Server((HOST, 0), Handler)
    server.token, server.today = secrets.token_urlsafe(32), today
    server.files, server.routes = page_files(), routes()
    return server


def main(argv):
    args = argv[1:]
    if "--help" in args or "-h" in args:
        print(__doc__.split("\n\nThis file")[0])
        return
    browser = "--no-browser" not in args
    args = [a for a in args if a != "--no-browser"]
    port = PORT
    if args[:1] == ["--port"] and len(args) == 2 and args[1].isdigit() and int(args[1]) < 65536:
        port = int(args[1])
    elif args:
        sys.exit(__doc__.split("\n\nThis file")[0])
    server = make_server(port)
    url = f"http://{HOST}:{server.server_address[1]}/"
    print(f"Slow Burn is running at {url}\nKeep this window open. Press Ctrl+C here to stop.", flush=True)
    if browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # as icu.py does, for a Windows pipe
        stream.reconfigure(encoding="utf-8")
    main(sys.argv)
