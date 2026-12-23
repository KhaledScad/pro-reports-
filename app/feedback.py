"""The Feedback page (every signed-in user) and Admin -> Feedback.

Each submission is one row of feedback.db's feedback table plus one
feedback_files row per attachment (database.add_feedback). Attachments are
kept under uploads/feedback/ with generated names — never under /static —
and are served only through /feedback/files/..., to an admin or to the
person who sent them.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from . import tempstore
from .config import FEEDBACK_MAX_FILE_BYTES, FEEDBACK_MAX_FILES, FEEDBACK_MAX_PER_HOUR, FEEDBACK_TEXT_MAX
from .sanitize import plain_text

# The form's questions, in order, and the feedback column each answer is
# stored in. The Feedback page and the Admin card both draw from this list,
# with the same i18n label keys, so the two never disagree. `area`: the
# area dropdown sits right above this question; `after_files`: the form
# shows it after the Attachments box.
QUESTIONS = (
    {"key": "improve", "label": "feedback_q_improve", "field": "improve_text", "area": True, "after_files": False},
    {"key": "ux", "label": "feedback_q_ux", "field": "ux_text", "area": False, "after_files": False},
    {"key": "suggest", "label": "feedback_q_suggest", "field": "suggestion_text", "area": False, "after_files": True},
)
AREAS = ("QES", "FDI", "BOTH", "OTHER")  # BOTH: one note about QES and FDI together

# Admin -> Feedback can close the page: main.db settings, "1" open (the default) / "0" closed.
KEY_OPEN = "feedback_page"
# The limits are set in config.py.
TEXT_MAX = FEEDBACK_TEXT_MAX            # characters per answer
MAX_FILES = FEEDBACK_MAX_FILES          # attachments per submission
MAX_FILE_BYTES = FEEDBACK_MAX_FILE_BYTES
MAX_PER_HOUR = FEEDBACK_MAX_PER_HOUR    # submissions per user
PAGE_SIZE = 10                     # Admin -> Feedback rows per page
PREVIEW_CHARS = 160

ATTACHMENT_DIR = tempstore.UPLOAD_DIR / "feedback"

# A file's extension -> the type it must really be; that type's Content-Type.
EXTENSIONS = {"png": "png", "jpg": "jpg", "jpeg": "jpg", "gif": "gif", "webp": "webp", "pdf": "pdf", "txt": "txt"}
CONTENT_TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp",
                 "pdf": "application/pdf"}
STORED_NAME = re.compile(r"^[0-9a-f]{32}\.(png|jpg|gif|webp|pdf|txt)$")


class FileRejected(ValueError):
    """args[0]: the i18n key of why the attachment was refused."""


def area_of(value) -> str | None:
    area = str(value or "").strip().upper()
    return area if area in AREAS else None


def is_open(settings: dict) -> bool:
    """Whether users, supervisors and controllers can open the Feedback page
    (admins always can, to check it)."""
    return settings.get(KEY_OPEN, "1") == "1"


def clean_answer(value) -> str:
    """An answer as stored: no HTML tags or control characters, the person's
    line breaks kept."""
    return plain_text(value, multiline=True)


def sniff(head: bytes) -> str | None:
    """The type a file's first bytes show (png, jpg, gif, webp, pdf), else None."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head.startswith(b"%PDF-"):
        return "pdf"
    return None


def text_charset(data: bytes) -> str | None:
    """utf-8 or utf-16 when `data` is plain text in it, else None."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            data.decode("utf-16")
            return "utf-16"
        except UnicodeDecodeError:
            return None
    if b"\x00" in data:
        return None
    try:
        data.decode("utf-8")  # a UTF-8 byte-order mark decodes too
        return "utf-8"
    except UnicodeDecodeError:
        return None


def check_file(filename: str, data: bytes) -> tuple[str, str]:
    """(extension, Content-Type) of an attachment that may be kept: an
    allowed extension whose content really is that type. Raises FileRejected."""
    ext = EXTENSIONS.get(Path(str(filename or "")).suffix.lower().lstrip("."))
    if not ext:
        raise FileRejected("feedback_file_bad_type")
    if not data:
        raise FileRejected("feedback_file_empty")
    if len(data) > MAX_FILE_BYTES:
        raise FileRejected("feedback_file_too_big")
    if ext == "txt":
        charset = text_charset(data)
        if not charset or sniff(data[:16]):
            raise FileRejected("feedback_file_mismatch")
        return ext, f"text/plain; charset={charset}"
    if sniff(data[:16]) != ext:
        raise FileRejected("feedback_file_mismatch")
    return ext, CONTENT_TYPES[ext]


def safe_name(filename) -> str:
    """A file's own name to keep and show: no folder part, control
    characters or characters Windows forbids, at most 120 characters with
    its extension kept."""
    name = re.split(r"[\\/]", str(filename or ""))[-1]
    name = re.sub(r'[<>:"|?*;]', "_", plain_text(name)).strip(" .")
    if len(name) > 120:
        stem, dot, ext = name.rpartition(".")
        name = f"{stem[:119 - len(ext)]}.{ext}" if dot and len(ext) <= 10 else name[:120]
    return name or "attachment"


def store(data: bytes, ext: str) -> str:
    """Save an attachment under a new random name; that name."""
    ATTACHMENT_DIR.mkdir(parents=True, exist_ok=True)
    stored = f"{uuid.uuid4().hex}.{ext}"
    (ATTACHMENT_DIR / stored).write_bytes(data)
    return stored


def stored_path(stored: str) -> Path | None:
    """The saved file of a stored name made by store(), else None."""
    if not STORED_NAME.match(stored or ""):
        return None
    path = ATTACHMENT_DIR / stored
    return path if path.is_file() else None


def discard(stored_names: list[str]) -> None:
    for stored in stored_names:
        path = stored_path(stored)
        if path:
            path.unlink(missing_ok=True)


def size_label(size: int) -> str:
    """348 B / 348 KB / 2.4 MB."""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{round(size / 1024)} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def preview(entry: dict) -> str:
    """The first answer given, on one line, for the Admin list's row."""
    for q in QUESTIONS:
        text = " ".join(str(entry.get(q["field"]) or "").split())
        if text:
            return text if len(text) <= PREVIEW_CHARS else text[:PREVIEW_CHARS - 1].rstrip() + "…"
    return ""


def download_name(name: str) -> str:
    """`name` for a Content-Disposition header: ASCII without quotes, or
    the header's own UTF-8 form for the rest (Starlette adds filename*)."""
    return re.sub(r'["\\\r\n]', "_", name)
