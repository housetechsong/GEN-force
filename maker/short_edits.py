"""Reads the short edits of the last requests.

The models cannot see line numbers exactly there, so each edit also quotes the lines that it replaces. An edit counts
when the quote is found near its number, when it does not change how the brackets match, and when it does not declare
the same name twice.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import NamedTuple

_EDIT = re.compile(
    r"^<{5,9}[ \t]*LINES?[ \t]+(\d+)(?:[ \t]*[-–:][ \t]*(\d+))?([^\n]*)\n(.*?)^={5,9}[^\n]*\n(.*?)^>{5,9}",
    re.S | re.M,
)
_LINE_NUMBER = re.compile(r"^ *\d+\| ?")
_TEXT_OR_REMARK = re.compile(
    r"/\*.*?\*/|//[^\n]*|'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`", re.S
)
_DECLARED = re.compile(r"^(\s*)(?:const|let|class|function)\s+([A-Za-z_$][\w$]*)")

_REACH = 10  # how many lines away from its number a quoted line is searched
_SURE = 0.7  # least likeness of a quote that decides where an edit goes
_GOOD_ENOUGH = 0.6  # least likeness of the last line when it is where the numbers say


class Replacement(NamedTuple):
    start: int
    stop: int
    lines: list[str]


def replacements(source: str, reply: str) -> list[Replacement]:
    """The edits of a reply that can be used, in the order of the lines. When two overlap, the first one counts."""
    lines, usable = source.split("\n"), []
    for found in _EDIT.finditer(reply):
        first, last, beside_numbers, quoted, new = found.groups()
        quotes = [_quoted_line(line) for line in quoted.rstrip("\n").split("\n")]
        if not any(quotes) and beside_numbers.strip():
            quotes = [_quoted_line(beside_numbers)]
        span = _span(lines, int(first), int(last or first), quotes)
        if span is None:
            continue
        edit = Replacement(*span, _new_lines(new))
        apart = all(edit.stop <= other.start or edit.start >= other.stop for other in usable)
        if apart and _is_sound(lines, edit):
            usable.append(edit)
    return sorted(usable)


def applied(source: str, edits: list[Replacement], without: int = -1) -> str:
    """The source with all edits, except the one at `without`."""
    lines = source.split("\n")
    for at, edit in reversed(list(enumerate(edits))):
        if at != without:
            lines[edit.start : edit.stop] = edit.lines
    return "\n".join(lines)


def _quoted_line(text: str) -> str:
    text = _LINE_NUMBER.sub("", text).strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'`":
        return _LINE_NUMBER.sub("", text[1:-1]).strip()
    return text


def _new_lines(text: str) -> list[str]:
    lines = text[:-1].split("\n") if text.strip() else []
    if all(_LINE_NUMBER.match(line) for line in lines if line.strip()):
        return [_LINE_NUMBER.sub("", line, count=1) for line in lines]
    return lines


# ---- where an edit goes ----


def _likeness(quote: str, line: str) -> float:
    line = line.strip()
    if not quote:
        return 0.0 if line else 1.0
    if line.startswith(quote):
        return 1.0
    return SequenceMatcher(None, quote, line[: len(quote)], autojunk=False).ratio()


def _nearest(lines: list[str], number: int, quote: str) -> tuple[float, int]:
    """The line around `number` that is most like the quote, and how much."""
    goal = number - 1
    places = range(max(0, goal - _REACH), min(len(lines), goal + _REACH + 1))
    return max(((_likeness(quote, lines[at]) - 0.01 * abs(at - goal), at) for at in places), default=(0.0, -1))


def _span(lines: list[str], first: int, last: int, quotes: list[str]) -> tuple[int, int] | None:
    likeness, start = _nearest(lines, first, quotes[0])
    if likeness < _SURE or last < first:
        return None
    if last == first:
        return start, start + 1
    by_number = start + last - first
    likeness, end = _nearest(lines, last, quotes[-1]) if len(quotes) > 1 else (0.0, -1)
    if by_number < len(lines) and (
        len(quotes) < 2 or _likeness(quotes[-1], lines[by_number]) >= min(_GOOD_ENOUGH, likeness)
    ):
        return start, by_number + 1
    return (start, end + 1) if likeness >= _SURE else None


# ---- whether an edit can be trusted ----


def _is_sound(lines: list[str], edit: Replacement) -> bool:
    if edit.stop <= edit.start:
        return False
    old = lines[edit.start : edit.stop]
    changes = [line.strip() for line in old] != [line.strip() for line in edit.lines]
    return changes and _open_brackets(old) == _open_brackets(edit.lines) and not _declares_twice(lines, edit)


def _open_brackets(lines: list[str]) -> list[int]:
    code = _TEXT_OR_REMARK.sub("", "\n".join(lines))
    return [code.count(opens) - code.count(closes) for opens, closes in ("()", "[]", "{}")]


def _declares_twice(lines: list[str], edit: Replacement) -> bool:
    new = [found.groups() for line in edit.lines if (found := _DECLARED.match(line))]
    if len(set(new)) < len(new):
        return True
    old = {found.groups() for line in lines[edit.start : edit.stop] if (found := _DECLARED.match(line))}
    above, below = range(edit.start - 1, -1, -1), range(edit.stop, len(lines))
    return any(_is_declared(lines, walk, *one) for one in new if one not in old for walk in (above, below))


def _is_declared(lines: list[str], walk: range, indent: str, name: str) -> bool:
    """Whether the name is declared on the way, before the block around it ends."""
    for at in walk:
        line = lines[at]
        if line.strip() and len(line) - len(line.lstrip()) < len(indent):
            return False
        found = _DECLARED.match(line)
        if found and found.groups() == (indent, name):
            return True
    return False
