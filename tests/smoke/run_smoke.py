"""Smoke run through a real HTTP server — the checks of the old smoke_test.py
and verify_dummy.py in one place, made safe: it starts its own server
(tests/smoke/serve.py) on a free local port, with temporary folders and no
database server, signs in, uploads made-up accounts and the dummy QES / FDI
files, and opens the calculation and comparison pages. It never talks to the
live server or touches real data. The server takes a few minutes to start
when the app runs from the network share.

    .venv\\Scripts\\python.exe -m tests.smoke.run_smoke
"""
from __future__ import annotations

import http.cookiejar
import io
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import tests  # the isolation: this run's temporary folder, shared with its server
from app.dummy_data import dummy_rows
from openpyxl import Workbook

PROJECT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = PROJECT / "sample_data"
START_TIMEOUT_SECONDS = 600
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # the redirect comes back as an HTTPError carrying its Location


class Browser:
    """Cookies kept between requests; redirects followed like a browser.
    Each request gives (status, html, the URL it ended on)."""

    def __init__(self, base: str):
        self.base = base
        cookies = urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        self.opener = urllib.request.build_opener(cookies)
        self.no_redirect = urllib.request.build_opener(cookies, _NoRedirect)

    def get(self, path: str) -> tuple[int, str, str]:
        return self._open(urllib.request.Request(self.base + path))

    def post_form(self, path: str, fields: dict) -> tuple[int, str, str]:
        data = urllib.parse.urlencode(fields).encode()
        return self._open(urllib.request.Request(self.base + path, data=data, method="POST"))

    def post_file(self, path: str, filename: str, content: bytes) -> tuple[int, str, str]:
        boundary = uuid.uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                f"Content-Type: {XLSX}\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
        return self._open(urllib.request.Request(self.base + path, data=body, method="POST", headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}"}))

    def sign_in(self, username: str, password: str) -> bool:
        """Whether the sign-in worked: it ends on Home, not back on the sign-in page."""
        _, _, url = self.post_form("/login", {"username": username, "password": password})
        return urllib.parse.urlsplit(url).path == "/dashboard"

    def upload(self, kind: str, filename: str, content: bytes) -> bool:
        """The two-step Admin upload (preview, then confirm every sheet);
        whether the confirm step answered with a message, not an error. Its
        own redirect is read, not followed: an Account upload can replace
        the signed-in account, and the next page would be the sign-in page."""
        _, html, _ = self.post_file(f"/admin/upload/{kind}/preview", filename, content)
        token = re.search(r'name="token" value="([a-f0-9]+)"', html)
        if not token:
            return False
        data = urllib.parse.urlencode({"token": token.group(1), "sheet": "__ALL__"}).encode()
        request = urllib.request.Request(f"{self.base}/admin/upload/{kind}/confirm", data=data, method="POST")
        try:
            self.no_redirect.open(request, timeout=60)
            return False  # the confirm step always answers with a redirect
        except urllib.error.HTTPError as exc:
            location = exc.headers.get("Location", "")
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
        return "message" in query and "error" not in query

    def _open(self, request: urllib.request.Request) -> tuple[int, str, str]:
        try:
            with self.opener.open(request, timeout=60) as r:
                return r.status, r.read().decode("utf-8", errors="replace"), r.geturl()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", errors="replace"), exc.geturl()


def workbook(title: str, headers: list, rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(headers)
    for row in rows:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


ACCOUNTS = workbook("Account", ["Username", "Password", "Authorization", "Name", "Job", "Location"], [
    ["admin", "pw-admin", "ADMIN", "Admin Person", "Administrator", "Test City"],
    ["auditor1", "pw-auditor1", "USER", "Fatima Auditor", "Auditor", "Test City"],
    ["sup1", "pw-sup1", "SUPERVISOR", "Sara Supervisor", "Project Supervisor", "Test City"],
])


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(port: int) -> subprocess.Popen:
    env = {**os.environ, "PR_TEST_ROOT": str(tests.ROOT)}
    server = subprocess.Popen([sys.executable, "-m", "tests.smoke.serve", str(port)], cwd=PROJECT, env=env)
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise SystemExit(f"The smoke server stopped (exit code {server.returncode}).")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                return server
        except OSError:
            time.sleep(2)
    server.kill()
    raise SystemExit("The smoke server did not start in time.")


class Checks:
    def __init__(self):
        self.failed = 0

    def check(self, label: str, ok: bool) -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {label}")
        self.failed += not ok


def run(browser: Browser, c: Checks) -> None:
    print("Sign-in and uploads")
    c.check("bootstrap admin signs in", browser.sign_in("bootstrap", "bootstrap-pass"))
    c.check("accounts uploaded", browser.upload("ACCOUNTS", "accounts.xlsx", ACCOUNTS))
    c.check("admin signs in with the uploaded account", browser.sign_in("admin", "pw-admin"))
    for survey in ("QES", "FDI"):
        name = f"{survey}_sample.xlsx"
        c.check(f"{survey} sample uploaded", browser.upload(survey, name, (SAMPLE_DIR / name).read_bytes()))

    print("Sample records (F001)")
    status, html, _ = browser.get("/survey/qes?frame_id=F001&mode=single")
    c.check("QES single view opens F001", status == 200 and "formula-box" in html)
    status, html, _ = browser.get("/survey/qes?frame_id=F001&mode=compare&quarters=Q1_2026&quarters=Q2_2026")
    c.check("QES compare view shows two quarters", status == 200 and html.count("formula-box") >= 2)
    status, html, _ = browser.get("/compare/qes?frame_id=F001&periods=Q1_2026&periods=Q2_2026")
    c.check("QES comparison page shows the change", status == 200 and "&rarr;" in html)
    status, html, _ = browser.get("/survey/fdi?frame_id=F001&mode=single")
    c.check("FDI single view opens F001", status == 200 and "formula-box" in html)
    status, html, _ = browser.get("/compare/fdi?frame_id=F001&periods=Q1_2026&periods=Q2_2026")
    c.check("FDI comparison page shows the change", status == 200 and "&rarr;" in html)
    status, html, _ = browser.get("/admin")
    c.check("admin page lists users and sign-ins", status == 200 and "auditor1" in html and "LOGIN_SUCCESS" in html)

    print("Dummy records, 20 Frame IDs x 4 quarters")
    for survey in ("QES", "FDI"):
        headers, rows = dummy_rows(survey, 20)
        c.check(f"{survey} dummy uploaded", browser.upload(survey, f"{survey}_dummy.xlsx",
                                                           workbook(survey, headers, rows)))
    status, html, _ = browser.get("/survey/qes?frame_id=F106")
    c.check("F106 shows its 4 quarters", status == 200 and html.count("formula-box") >= 4)
    status, html, _ = browser.get("/compare/qes?frame_id=F106")
    c.check("F106 comparison colours its trends", "trend-up" in html or "trend-down" in html)
    c.check("F106 inventory mismatch shown", "Mismatch" in html)
    status, html, _ = browser.get("/survey/fdi?frame_id=F104")
    c.check("F104 FDI not balanced shown", "not balanced" in html)


def main() -> int:
    port = free_port()
    print(f"Starting the smoke server on 127.0.0.1:{port} (temporary folders: {tests.ROOT}) ...")
    server = start_server(port)
    checks = Checks()
    try:
        run(Browser(f"http://127.0.0.1:{port}"), checks)
    finally:
        server.terminate()
        server.wait(timeout=30)
    print("\nALL SMOKE CHECKS PASSED" if not checks.failed else f"\n{checks.failed} SMOKE CHECK(S) FAILED")
    return 1 if checks.failed else 0


if __name__ == "__main__":
    sys.exit(main())
