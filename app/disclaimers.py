"""Admin -> Disclaimers: messages the admin places at the top of pages.

Each disclaimer has one message box holding the English and the Arabic
together (every line is shown in its own direction), the roles that see it,
the pages it shows on, and an on/off switch. It never blocks a page. Stored
in main.db's disclaimers table (database.list_disclaimers); base.html shows
the ones that fit the signed-in user and the page (visible).
"""
from __future__ import annotations

import re

from .sanitize import plain_text

ROLES = ("ADMIN", "SUPERVISOR", "CONTROLLER", "USER")
# Where a disclaimer shows: every page after sign-in, the Home page, the
# QES and FDI pages (calculation and comparison), or only one survey's.
PLACEMENTS = ("all", "home", "surveys", "qes", "fdi")
MAX_LENGTH = 1000

_SURVEY_PAGE = re.compile(r"^/(survey|compare)/([a-z]+)", re.IGNORECASE)


class DisclaimerError(ValueError):
    """args[0]: the i18n key of why the disclaimer can't be saved."""


def lines(message: str) -> list[str]:
    """The message's lines as shown — each one its own direction (dir=auto)."""
    return message.split("\n") if message else []


def shows_on(placement: str, path: str) -> bool:
    """Whether a disclaimer placed on `placement` shows on the page at `path`."""
    if placement == "all":
        return True
    if placement == "home":
        return path == "/dashboard"
    page = _SURVEY_PAGE.match(path)
    if not page:
        return False
    survey = page.group(2).lower()
    survey = "fdi" if survey == "fisq" else survey  # the old FDI links
    return placement == "surveys" or placement == survey


def visible(entries: list[dict], user: dict | None, path: str) -> list[dict]:
    """The disclaimers `user` sees on the page at `path`: switched on, for
    their role, placed on this page. None before sign-in."""
    if not user:
        return []
    role = str(user.get("authorization") or "").upper()
    return [d for d in entries if d["active"] and role in d["roles"] and shows_on(d["placement"], path)]


def prepare(message: str, roles: list[str], placement: str, active: bool) -> dict:
    """A disclaimer as stored: the message as plain text (no HTML tags or
    control characters; line breaks kept), the roles ticked, the placement.
    Raises DisclaimerError."""
    text = plain_text(message, multiline=True)
    if not text:
        raise DisclaimerError("disclaimer_error_empty")
    if len(text) > MAX_LENGTH:
        raise DisclaimerError("disclaimer_error_too_long")
    picked = [r for r in ROLES if r in {str(x).strip().upper() for x in roles}]
    if not picked:
        raise DisclaimerError("disclaimer_error_roles")
    return {"message": text, "roles": picked, "placement": placement if placement in PLACEMENTS else "all",
            "active": bool(active)}
