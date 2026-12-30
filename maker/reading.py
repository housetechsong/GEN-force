"""Reads the words on the object, so that every request names them in the same way."""

from __future__ import annotations

import json
from typing import Any

from . import prompts
from . import settings as s
from .calls import Call
from .job import Job
from .prompts import text, words

MOST_ITEMS = 12


def read(job: Job) -> tuple[bool, str]:
    """Whether the object is soft or has grown, and the visible words as an addition to the instructions. The words are
    read a second time, and those that differ are left out."""
    photo, system = [job.photo.target, *job.photo.closeup], text("read_text_system")
    content = [words(text("read_text") + text("read_text_kind")), *photo]
    call = Call(
        s.ID_TEXT_READ, s.SOL, "high", system, content, s.OUTPUT_READ_TEXT, prompts.VISIBLE_TEXT_AND_KIND
    )
    organic = False
    try:
        reply = job.desk.send_one(call)
        found: Any = json.loads(reply.output_text) if reply is not None else {"texts": []}
        organic = found.get("kind") == "soft_or_organic"
        items = found["texts"]
    except (ValueError, TypeError, KeyError, AttributeError):
        return organic, ""
    if s.SKIP_BAD_TEXTS:
        items = _well_formed(items)
    items, agreed = items[:MOST_ITEMS], None
    if any(_readable(item.get("text", "")) for item in items):
        content = [words(text("read_text")), *photo]
        call = Call(s.ID_TEXT_CHECK, s.SOL, "max", system, content, s.OUTPUT_READ_TEXT, prompts.VISIBLE_TEXT)
        try:
            reply = job.desk.send_one(call)
            if reply is not None:
                again = json.loads(reply.output_text)["texts"]
                again = _well_formed(again) if s.SKIP_BAD_TEXTS else again
                agreed = {_letters(item.get("text", "")) for item in again}
        except (ValueError, TypeError, KeyError, AttributeError):
            agreed = None
    lines = []
    for item in items:
        what = str(item.get("text", "")).strip()
        if _readable(what) and (agreed is None or _letters(what) in agreed):
            where, colour, style, size = (item.get(name, "") for name in ("where", "colour", "style", "size"))
            lines.append(f'- "{what}" on {where}; colour: {colour}; style: {style}; size: {size}')
    return organic, prompts.visible_text(lines, library=not organic)


def _well_formed(items: Any) -> list[dict[str, Any]]:
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _readable(what: object) -> bool:
    what = str(what).strip()
    return bool(what) and "illegible" not in what.lower() and not (what.startswith("[") and what.endswith("]"))


def _letters(what: object) -> str:
    return "".join(str(what).split()).casefold()
