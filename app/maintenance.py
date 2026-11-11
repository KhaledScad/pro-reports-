"""Admin -> Maintenance notice: the admin picks what is under maintenance,
and the sign-in page and every page show the matching notice to everyone,
in English and Arabic at once (base.html). It never blocks a page.

Kept in main.db's settings table, next to the on/off flag:

  maintenance_notice     "1" on / "0" off (on until an admin turns it off)
  maintenance_mode       fdi | qes | both | other
  maintenance_text_en    Others: the admin's English text
  maintenance_text_ar    Others: its Arabic — machine-translated, or written
                         or corrected by the admin
  maintenance_ar_for     Others: the English text that Arabic was made for
  maintenance_ar_manual  Others: "1" when the admin wrote or corrected the Arabic
"""
from __future__ import annotations

from . import i18n
from .sanitize import plain_text

MODES = ("fdi", "qes", "both", "other")
DEFAULT_MODE = "fdi"  # what the notice said before the admin could choose
MAX_LENGTH = 500      # characters, per language, of the Others text
LANGS = ("en", "ar")

KEY_ON = "maintenance_notice"
KEY_MODE = "maintenance_mode"
KEY_EN = "maintenance_text_en"
KEY_AR = "maintenance_text_ar"
KEY_AR_FOR = "maintenance_ar_for"
KEY_AR_MANUAL = "maintenance_ar_manual"


class NoticeError(Exception):
    """A notice that can't be saved; args[0] is the i18n key of the reason."""


def mode_of(settings: dict) -> str:
    mode = settings.get(KEY_MODE, "")
    return mode if mode in MODES else DEFAULT_MODE


def is_on(settings: dict) -> bool:
    return settings.get(KEY_ON, "1") == "1"


def lines(mode: str, text_en: str = "", text_ar: str = "") -> dict[str, dict[str, str]]:
    """{lang: {heading, text}} of the notice for `mode`. Others shows the
    admin's own text and then, like the other choices, that everyone will be
    notified once it is back up. Without both texts (never saved that way)
    it falls back to a general line, so no language is ever left empty."""
    out = {}
    for lang in LANGS:
        if mode == "other":
            own = text_en if lang == "en" else text_ar
            body = own if text_en and text_ar else i18n.t("maintenance_text_other_missing", lang)
            text = f"{body} {i18n.t('maintenance_notify_other', lang)}"
        else:
            text = i18n.t(f"maintenance_text_{mode}", lang)
        out[lang] = {"heading": i18n.t(f"maintenance_heading_{mode}", lang), "text": text}
    return out


def notice(settings: dict) -> dict:
    """What base.html shows: {on, mode, lines}."""
    mode = mode_of(settings)
    return {"on": is_on(settings), "mode": mode,
            "lines": lines(mode, settings.get(KEY_EN, ""), settings.get(KEY_AR, ""))}


def form_state(settings: dict) -> dict:
    """The Admin card's fields, as saved."""
    return {
        "on": is_on(settings), "mode": mode_of(settings), "modes": MODES, "max_length": MAX_LENGTH,
        "text_en": settings.get(KEY_EN, ""), "text_ar": settings.get(KEY_AR, ""),
        "ar_for": settings.get(KEY_AR_FOR, ""), "ar_manual": settings.get(KEY_AR_MANUAL) == "1",
    }


def presets() -> dict:
    """The notice of every choice, for the Admin card's live preview."""
    out = {mode: lines(mode) for mode in MODES if mode != "other"}
    out["other"] = {key: {lang: i18n.t(f"maintenance_{key}_other", lang) for lang in LANGS}
                    for key in ("heading", "notify")}
    return out


def prepare(mode: str, text_en: str, text_ar: str, ar_for: str, ar_manual: str, translate) -> dict[str, str]:
    """The settings to save for the admin's choice (not the on/off flag).

    Others needs the English text and an Arabic one: the admin's own when
    they wrote or corrected it, the one already made for this exact English
    text, or else `translate(english)` now — so the Arabic follows whenever
    the English changed since it was last translated. Raises NoticeError,
    or whatever `translate` raises. The other choices keep the saved
    Others text, for the next time Others is picked."""
    mode = mode if mode in MODES else DEFAULT_MODE
    values = {KEY_MODE: mode}
    if mode != "other":
        return values
    en, ar = plain_text(text_en), plain_text(text_ar)
    if not en:
        raise NoticeError("maintenance_error_no_english")
    if len(en) > MAX_LENGTH or len(ar) > MAX_LENGTH:
        raise NoticeError("maintenance_error_too_long")
    manual = ar_manual == "1" and bool(ar)
    made_for = plain_text(ar_for)
    if not manual and (not ar or made_for != en):
        ar, made_for = plain_text(translate(en)), en
        if not ar:
            raise NoticeError("maintenance_error_no_arabic")
        if len(ar) > MAX_LENGTH:
            raise NoticeError("maintenance_error_arabic_too_long")
    values.update({KEY_EN: en, KEY_AR: ar, KEY_AR_FOR: made_for, KEY_AR_MANUAL: "1" if manual else "0"})
    return values
