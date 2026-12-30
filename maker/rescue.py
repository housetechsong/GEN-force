"""Finds out which line edits of a reply break a module, so that the others can be kept.

The validator's errors point at some of them. When that does not help, the edits are tried in halves.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Sequence

from . import edits
from . import settings as s

_PLACE = re.compile(r"\((\d+):\d+\)|at line (\d+)")
_TOO_COMMON = {"", "}", "{", ");", "});", "};"}
_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_QUIET = re.compile(r"//[^\n]*|'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`")
_STRINGS = re.compile(r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|//[^\n]*")
_FUNCTION_HEAD = re.compile(r"function\s*[\w$]*\s*\((?:[^()]|\([^()]*\))*\)$")


def sound_edits(
    base: str,
    reply: str,
    errors: str,
    source_with: Callable[[Collection[int]], str],
    errors_with: Callable[[Collection[int]], str],
    may_render: Callable[[], bool],
) -> list[int] | None:
    """The places of the edits in the reply that can be kept, None when nothing is left.

    `source_with` gives the finished source with only these edits, `errors_with` renders it and gives the validator's
    errors, "" when there are none."""
    total = edits.count_line_edits(reply)
    if total < 2 or "RENDER_TIMEOUT:" in errors or "RENDER_CAP" in errors:
        return None
    tries = 0

    def breaks(keep: Sequence[int]) -> str:
        nonlocal tries
        tries += 1
        return errors_with(keep)

    keep, found = list(range(total)), errors
    for _ in range(s.RESCUE_POINTED):
        bad = _suspects(base, reply, keep, source_with(keep), found)
        if not bad or len(bad) >= len(keep):
            break
        keep = [at for at in keep if at not in bad]
        found = breaks(keep)
        if not found:
            break
    if found:
        keep = []

        def add(part: list[int]) -> None:
            nonlocal keep
            if tries >= s.RESCUE_TRIES or not may_render():
                return
            if not breaks(keep + part):
                keep = keep + part
            elif len(part) > 1:
                half = len(part) // 2
                add(part[:half])
                add(part[half:])

        add(list(range(total // 2)))
        add(list(range(total // 2, total)))
        if not keep:
            return None
    # An edit may need another one in the same function, so none is kept beside one that is dropped.
    dropped = _in_same_functions(base, reply, set(range(total)) - set(keep))
    return [at for at in range(total) if at not in dropped] or None


def _suspects(base: str, reply: str, keep: Sequence[int], source: str, errors: str) -> set[int]:
    """The edits that wrote the lines which the errors name, or those that open more brackets than they close."""
    found, lines, rows = edits.line_edits(reply), base.split("\n"), source.split("\n")
    places = {int(a or b) for a, b in _PLACE.findall(errors)}
    named = {rows[place - 1].strip() for place in places if 0 < place <= len(rows)} - _TOO_COMMON
    writers = {at for at in keep if any(row.strip() in named for row in found[at].replacement.split("\n"))}
    if writers and "outside of function" not in errors:
        return writers
    if "PARSE_ERROR" not in errors:
        return set()
    uneven = set()
    for at in keep:
        span = found[at].span(lines)
        if span and _balance("\n".join(lines[span[0] : span[1] + 1])) != _balance(found[at].replacement):
            uneven.add(at)
    return uneven or writers


def _balance(text: str) -> tuple[int, ...]:
    text = _QUIET.sub("", _COMMENT.sub("", text))
    return tuple(text.count(opening) - text.count(closing) for opening, closing in ("{}", "()", "[]"))


def _in_same_functions(base: str, reply: str, dropped: set[int]) -> set[int]:
    """These edits and all others in the outermost functions around them."""
    lines, functions, out = base.split("\n"), _inner_functions(base), set(dropped)
    starts = [edit.start(lines) for edit in edits.line_edits(reply)]
    for at in dropped:
        place = starts[at]
        around = [span for span in functions if place is not None and span[0] <= place <= span[1]]
        if around:
            low, high = max(around, key=lambda span: span[1] - span[0])
            out |= {n for n, start in enumerate(starts) if start is not None and low <= start <= high}
    return out


def _inner_functions(code: str) -> list[tuple[int, int]]:
    """First and last line of every function inside another one."""
    text = _STRINGS.sub(lambda found: " " * len(found.group()), code)
    spans, stack, line = [], [], 0
    for at, sign in enumerate(text):
        if sign == "\n":
            line += 1
        elif sign == "{":
            head = text[max(0, at - 240) : at].rstrip()
            stack.append((line, head.endswith("=>") or _FUNCTION_HEAD.search(head) is not None))
        elif sign == "}" and stack:
            first, is_function = stack.pop()
            if is_function and any(kind for _, kind in stack):
                spans.append((first, line))
    return spans
