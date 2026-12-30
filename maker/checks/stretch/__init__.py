"""Finds modules that stretch the whole object with different factors per axis. The competition rejects those."""

from __future__ import annotations

from .objects import Objects
from .verdicts import Edits


def stretches_whole_object(code: str) -> bool:
    """Whether a scale on the whole object, or on a group that holds it, differs between the axes."""
    if not code:
        return False
    try:
        return Objects(code).stretched()
    except Exception:
        return False


def stretches_by_edits(code: str) -> bool:
    """Whether a loop over all parts changes them so that together they stretch the whole object."""
    if not code:
        return False
    try:
        return any(case.verdict == "flag" for case in Edits(code).cases())
    except Exception:
        return False
