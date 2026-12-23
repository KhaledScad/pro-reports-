"""Times as the app stores them: UTC, without a time zone, written to the
second as 2026-12-23T10:15:00Z. The pages show them in UAE time
(database.uae_time / uae_clock).

utc_now() gives what datetime's utcnow gave, which is deprecated since
Python 3.12."""
from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    """Now, in UTC, without a time zone."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso_z(moment: datetime) -> str:
    """A UTC time as the app stores it: 2026-12-23T10:15:00Z."""
    return moment.isoformat(timespec="seconds") + "Z"


def utc_now_iso() -> str:
    """Now, as the app stores it: 2026-12-23T10:15:00Z."""
    return iso_z(utc_now())
