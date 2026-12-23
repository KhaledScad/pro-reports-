"""clock.py (Phase 3): one helper for the stored times, in place of the
repeated datetime.utcnow() expressions. The text is exactly what they wrote."""
import re
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tests import support  # noqa: F401  (the test isolation comes first)
from app import clock


class Clock(unittest.TestCase):
    def test_the_stored_form(self):
        self.assertEqual(clock.iso_z(datetime(2026, 12, 1, 8, 30, 5, 987654)), "2026-12-01T08:30:05Z")
        self.assertRegex(clock.utc_now_iso(), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_now_in_utc_without_a_time_zone(self):
        now = clock.utc_now()
        self.assertIsNone(now.tzinfo)
        self.assertLess(abs(now - datetime.now(timezone.utc).replace(tzinfo=None)), timedelta(seconds=5))
        stored = datetime.strptime(clock.utc_now_iso(), "%Y-%m-%dT%H:%M:%SZ")
        self.assertLess(abs(stored - now), timedelta(seconds=5))

    def test_no_utcnow_left(self):
        app_dir = Path(clock.__file__).resolve().parent
        left = [f"{p.relative_to(app_dir)}:{n}" for p in sorted(app_dir.rglob("*.py"))
                for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if re.search(r"\butcnow\(", line)]
        self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main()
