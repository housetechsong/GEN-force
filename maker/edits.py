"""Applies the edits of a reply to a module: SEARCH/REPLACE blocks or line ranges.

The formats and their matching rules come from a project under the MIT License, see NOTICE.md.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass

from .module import find_module

_HEAD, _MIDDLE, _END = r"^<{5,9} ?", r"^={5,9}[ \t]*\n", r"^>{5,9} ?REPLACE[ \t]*$"
_SEARCH = re.compile(rf"{_HEAD}SEARCH[ \t]*\n(.*?){_MIDDLE}(.*?){_END}", re.DOTALL | re.MULTILINE)
_LINES = re.compile(rf"{_HEAD}LINES (\d+)(?: ?- ?(\d+))?[ \t]*\n(.*?){_MIDDLE}(.*?){_END}", re.DOTALL | re.MULTILINE)
_NUMBER = re.compile(r"^ *\d+\| ?")
_NEAR = 8  # how far a quoted line may be from its number


@dataclass(frozen=True)
class Edited:
    code: str | None  # None when nothing could be applied
    whole: bool = False  # the reply held a whole module instead of edits


@dataclass(frozen=True)
class LineEdit:
    first: str
    last: str
    quoted: str
    replacement: str

    @property
    def quotes(self) -> list[str]:
        return self.quoted.rstrip("\n").split("\n")

    def start(self, lines: list[str]) -> int | None:
        return _locate(lines, int(self.first), self.quotes[0])

    def span(self, lines: list[str]) -> tuple[int, int] | None:
        """The first and the last line that this edit replaces. None when the code does not hold the quoted lines."""
        start = stop = self.start(lines)
        if self.last and self.last != self.first:
            stop = _locate(lines, int(self.last), self.quotes[-1]) if len(self.quotes) > 1 else None
        return None if start is None or stop is None or stop < start else (start, stop)

    @property
    def new_lines(self) -> list[str]:
        new = self.replacement[:-1].split("\n") if self.replacement.strip() else []
        if new and all(_NUMBER.match(line) for line in new if line.strip()):
            new = [_NUMBER.sub("", line, count=1) for line in new]  # the numbers were copied along
        return new


def numbered(code: str) -> str:
    return "\n".join(f"{number}|{line}" for number, line in enumerate(code.split("\n"), 1))


def line_edits(reply: str) -> list[LineEdit]:
    return [LineEdit(*found) for found in _LINES.findall(reply or "")]


def count_line_edits(reply: str) -> int:
    return len(_LINES.findall(reply or ""))


def by_search(code: str, reply: str) -> Edited:
    """Applies the blocks one after another and leaves out those whose SEARCH text is missing or not unique."""
    found = _SEARCH.findall(reply or "")
    if not found:
        module = find_module(reply)
        return Edited(module, whole=module is not None)
    result = None
    for search, replacement in found:
        changed = _replace_once(code, search, replacement)
        if changed is not None:
            code = result = changed
    return Edited(result)


def by_lines(code: str, reply: str, only: Collection[int] | None = None) -> Edited:
    """All line numbers refer to `code` as it was sent. A reply without line ranges is read as SEARCH/REPLACE blocks.
    `only` picks some of the edits by their place in the reply."""
    found = line_edits(reply)
    if not found:
        return by_search(code, reply)
    lines = code.split("\n")
    spans: list[tuple[int, int, list[str]]] = []
    for at, edit in enumerate(found):
        span = edit.span(lines) if only is None or at in only else None
        if span and not any(span[0] <= stop and start <= span[1] for start, stop, _ in spans):
            spans.append((*span, edit.new_lines))
    for start, stop, new in sorted(spans, key=lambda span: span[0], reverse=True):
        lines[start : stop + 1] = new
    return Edited("\n".join(lines) if spans else None)


def _replace_once(code: str, search: str, replacement: str) -> str | None:
    if not search.strip():
        return None
    times = code.count(search)
    if times:
        return code.replace(search, replacement, 1) if times == 1 else None
    # Try again without the spaces at the ends of the lines.
    lines = code.split("\n")
    bare = [line.rstrip() for line in lines]
    wanted = "\n".join(line.rstrip() for line in search.split("\n")).rstrip("\n").split("\n")
    hits = [at for at in range(len(lines) - len(wanted) + 1) if bare[at : at + len(wanted)] == wanted]
    if len(hits) != 1:
        return None
    new = replacement.rstrip("\n").split("\n") if replacement.strip() else []
    return "\n".join(lines[: hits[0]] + new + lines[hits[0] + len(wanted) :])


def _locate(lines: list[str], number: int, quote: str) -> int | None:
    """The line with this number, or else the nearest line close by, that starts as quoted, with or without the
    quotation marks that some replies put around it."""
    wanted = _NUMBER.sub("", quote).strip()
    hits = _starting(lines, number - 1, wanted)
    if not hits:
        bare = wanted[1:-1] if len(wanted) > 1 and wanted[0] == wanted[-1] and wanted[0] in "\"'`" else wanted
        bare = _NUMBER.sub("", bare).strip()
        hits = _starting(lines, number - 1, bare) if bare != wanted else set()
    return hits.pop() if len(hits) == 1 else None


def _starting(lines: list[str], at: int, wanted: str) -> set[int]:
    if not wanted:
        return {at} if 0 <= at < len(lines) and not lines[at].strip() else set()
    for step in range(_NEAR + 1):
        hits = {n for n in (at - step, at + step) if 0 <= n < len(lines) and lines[n].strip().startswith(wanted)}
        if hits:
            return hits
    return set()
