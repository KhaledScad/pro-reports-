"""Plain text from what someone typed into a form — what the Admin
maintenance notice and the Feedback page store.

Pages escape it again whenever they show it (Jinja autoescape; scripts set
textContent, never innerHTML), so this only keeps HTML tags and invisible
control characters out of what is saved."""
from __future__ import annotations

import re

# A script or style element, contents and all; then any other HTML tag or
# comment: "<" straight followed by a letter, "/", "!" or "?" (as browsers
# read it), so text such as "IC < 0" or "a < b > c" is left alone.
_BLOCK = re.compile(r"<(script|style)\b[^>]*>.*?(</\1\s*>|$)", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[/!?A-Za-z][^<>]*>")
# Control characters (but not tab or newline) and the bidirectional
# override / isolate marks, which can reorder what a reader sees.
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f" + chr(0x202A) + "-" + chr(0x202E) + chr(0x2066) + "-" + chr(0x2069) + "]")


def plain_text(value, multiline: bool = False) -> str:
    """`value` without HTML tags or control characters, trimmed. One line
    with single spaces, or — `multiline` — keeping the line breaks and
    spacing the person typed."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", _TAG.sub("", _BLOCK.sub("", text)))
    if not multiline:
        return " ".join(text.split())
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()
