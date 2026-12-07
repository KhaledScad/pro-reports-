"""A value the viewer may not see (Admin -> Data visibility, "Mask").

RESTRICTED takes the place of a hidden value on the server, so the real
value never reaches a page. It shows as ●●●●, is falsy, compares False with
anything, and any sum or ratio with it is RESTRICTED too — a page can never
work a hidden figure out again from what it is given.
"""
from __future__ import annotations

from markupsafe import Markup

MASK_TEXT = "●●●●"
_MASK_HTML = Markup('<span class="restricted" title="Restricted · محجوب">●●●●</span>')


class Restricted:
    __slots__ = ()

    def __bool__(self) -> bool:
        return False

    def __str__(self) -> str:
        return MASK_TEXT

    def __repr__(self) -> str:
        return "RESTRICTED"

    def __html__(self) -> str:
        return _MASK_HTML

    def __format__(self, spec: str) -> str:
        return MASK_TEXT

    def _absorb(self, *_args):
        return self

    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _absorb
    __truediv__ = __rtruediv__ = __neg__ = __pos__ = __abs__ = __round__ = _absorb

    def _false(self, _other) -> bool:
        return False

    __lt__ = __le__ = __gt__ = __ge__ = _false

    def __eq__(self, other) -> bool:
        return other is self

    def __hash__(self) -> int:
        return id(self)


RESTRICTED = Restricted()


def is_restricted(value) -> bool:
    return isinstance(value, Restricted)
