"""Finds a module in a reply and makes the complete file that is rendered and delivered."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import settings as s
from .checks.powers import fix_unary_pow

HERE = Path(__file__).parent / "js"


def _script(name: str) -> str:
    return (HERE / name).read_text(encoding="utf-8").removesuffix("\n")


def _wrapper(name: str) -> str:
    """The wrapper with the lean of low objects and, if wanted, the repair of broken points."""
    code = "\n" + _script(name).replace("/*TILT*/\n", TILT) + "\n"
    if s.HEAL_POINTS:
        code = code.replace(_WRAPPER_ENTRY, _script("heal.js") + "\n\n" + _WRAPPER_ENTRY, 1)
        code = code.replace(_ASSET, _ASSET + "  __heal404(THREE, root);\n", 1)
    return code


_WRAPPER_ENTRY = "export default function generate(THREE) {\n"
_ASSET = "  root.add(__asset404(THREE));\n"
LIBRARY = _script("library.js") + "\n\n"  # ready made parts, materials and letters, put before the module
TILT = _script("tilt.js") + "\n"  # leans low objects toward the viewer
WRAPPER = _wrapper("wrapper.js")  # centres and scales the object
WRAPPER_FINAL = _wrapper("wrapper_final.js")  # measures the object exactly
_WRAPPER_START = "\nfunction __drawCalls404(root) {\n"

EXPORT = re.compile(r"export\s+default\s+function\s*(?:[A-Za-z_$][\w$]*\s*)?\(")
_ENTRY, _INNER = "export default function generate(", "function __asset404("
_FENCED = re.compile(r"```(?:javascript|js|mjs)?[^\n]*\n([\s\S]*?)```")
_LINE_NUMBER = re.compile(r"\bline (\d+)(?![\d.])|\((\d+)(?=:\d+\))")
_LIBRARY_LINES = LIBRARY.count("\n")

_OPERAND = r"(?:\d+(?:\.\d+)?|[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*|\[[^\[\]\n]*\])*(?:\([^()\n]*\))?|\([^()\n]*\))"
_NEGATIVE_POWER = re.compile(rf"-\s*({_OPERAND})\s*\*\*\s*(-?\s*{_OPERAND})")
_WORD_AT_END = re.compile(r"[A-Za-z_$][\w$]*$")
_WORDS_BEFORE_VALUE = ("return", "typeof", "case", "yield", "void", "in", "of", "else", "do")

_ARGUMENT = r"([^,()]+(?:\([^()]*\))?[^,()]*)"
_SCALE_CALL = re.compile(rf"\.scale(?:\.set)?\(\s*{_ARGUMENT}\s*,\s*{_ARGUMENT}\s*,\s*{_ARGUMENT}\s*\)")
_SCALE_AXIS = re.compile(r"\.scale\.[xyz]\s*\*?=")


def find_module(reply: str) -> str | None:
    """The last code block with a module, or the whole reply when it is one."""
    reply = reply.strip()
    blocks = [block for block in _FENCED.findall(reply) if EXPORT.search(block)]
    if blocks:
        reply = blocks[-1].strip()
    return reply if EXPORT.search(reply) else None


def complete(code: str, wrapper: str = WRAPPER, *, library: bool = True) -> str:
    """The module with the library in front and the wrapper as its new entry point."""
    head, code = LIBRARY if library else "", _legal_powers(code)
    entry = EXPORT.search(code)
    if entry is None:
        return head + code
    return head + code[: entry.start()] + _INNER + code[entry.end() :] + "\n" + wrapper


def taken_apart(source: str, *, library: bool = True) -> tuple[str, str] | None:
    """The module and the wrapper of a complete file. None when they would not give the same file again."""
    at = source.rfind(_WRAPPER_START)
    if at <= 0:
        return None
    code, wrapper = source[len(LIBRARY) if library else 0 : at - 1].replace(_INNER, _ENTRY, 1), source[at:]
    return (code, wrapper) if complete(code, wrapper, library=library) == source else None


def _legal_powers(code: str) -> str:
    """JavaScript rejects -x ** 2, so write -(x ** 2)."""
    parts, done = [], 0
    for found in _NEGATIVE_POWER.finditer(code):
        before = code[: found.start()].rstrip()
        word = _WORD_AT_END.search(before)
        subtracts = before and (before[-1].isalnum() or before[-1] in "_$)]}\"'`")
        if subtracts and not (word and word.group() in _WORDS_BEFORE_VALUE):
            continue
        parts += [code[done : found.start()], f"-({found[1]} ** {found[2]})"]
        done = found.end()
    code = "".join(parts) + code[done:]
    try:
        return fix_unary_pow(code)
    except Exception:
        return code


def uneven_scales(code: str) -> int:
    """How many scale calls use different values for the axes."""
    calls = sum(len({part.strip() for part in found.groups()}) > 1 for found in _SCALE_CALL.finditer(code or ""))
    return calls + len(_SCALE_AXIS.findall(code or ""))


def own_line_numbers(errors: str) -> str:
    """The errors with line numbers of the module itself, without the library in front."""

    def shift(found: re.Match[str]) -> str:
        line = int(found[1] or found[2]) - _LIBRARY_LINES
        if line <= 0:
            return found[0]
        return f"line {line}" if found[1] else f"({line}"

    return _LINE_NUMBER.sub(shift, errors)


def too_many_vertices(errors: str) -> int:
    """The number of vertices when that is the only thing wrong, otherwise 0."""
    try:
        found = json.loads(errors)
        rules = {str(failure["rule"]) for failure in found["failures"]}
        count = (found.get("metrics") or {}).get("vertices")
        if not isinstance(count, int):
            count = int(str(found["failures"][0]["detail"]).split(">")[0].strip())
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        return 0
    return count if rules == {"VERTEX_LIMIT_EXCEEDED"} and count > s.VERTEX_LIMIT else 0
