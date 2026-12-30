"""Splits JavaScript into tokens and describes the values in it."""

from __future__ import annotations

import re

PIXELS_MIN = 16384

DEFAULT_TRIPS = 8

UNROLL = 16

STEP_BUDGET = 400000

CALL_DEPTH = 24

BLOCK_DEPTH = 90

EXPR_DEPTH = 30

IF_SHARE = 0.5

WEIGHTS = {
    "trans": 14.0,
    "pint": 3.0,
    "mcheap": 2.0,
    "lcall": 4.0,
    "meth": 12.0,
    "alloc": 25.0,
    "tstore": 40.0,
    "gstore": 40.0,
    "astore": 20.0,
    "arith": 0.8,
    "iters": 3.0,
}

TRANS = {
    "exp",
    "sin",
    "cos",
    "tan",
    "pow",
    "log",
    "atan",
    "atan2",
    "asin",
    "acos",
    "hypot",
    "cbrt",
    "log2",
    "log10",
    "sinh",
    "cosh",
    "tanh",
    "expm1",
    "log1p",
    "asinh",
    "acosh",
    "atanh",
}

TYPED = {
    "Uint8Array",
    "Uint8ClampedArray",
    "Int8Array",
    "Uint16Array",
    "Int16Array",
    "Uint32Array",
    "Int32Array",
    "Float32Array",
    "Float64Array",
}

PUNCT = sorted(
    [
        ">>>=",
        "...",
        "===",
        "!==",
        "**=",
        "<<=",
        ">>=",
        ">>>",
        "&&=",
        "||=",
        "??=",
        "=>",
        "==",
        "!=",
        "<=",
        ">=",
        "&&",
        "||",
        "??",
        "?.",
        "++",
        "--",
        "+=",
        "-=",
        "*=",
        "/=",
        "%=",
        "&=",
        "|=",
        "^=",
        "**",
        "<<",
        ">>",
    ],
    key=len,
    reverse=True,
)

STORE_OPS = {"=", "+=", "-=", "*=", "/=", "%=", "|=", "&=", "^=", "<<=", ">>=", ">>>=", "**="}

ARITH = {"+", "-", "*", "/", "%", "+=", "-=", "*=", "/=", "%=", "++", "--", "|", "&", "^", "<<", ">>", ">>>"}

KEYWORDS = {
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "function",
    "return",
    "typeof",
    "new",
    "do",
    "else",
    "with",
    "in",
    "of",
    "const",
    "let",
    "var",
    "case",
    "throw",
    "delete",
    "void",
    "yield",
    "await",
    "class",
    "super",
    "this",
}

REGEX_PREV_WORDS = {
    "return",
    "typeof",
    "case",
    "do",
    "else",
    "in",
    "of",
    "new",
    "delete",
    "void",
    "throw",
    "yield",
    "await",
}

NUM_RE = re.compile(
    r"0[xX][0-9a-fA-F_]+n?|0[bB][01_]+n?|0[oO][0-7_]+n?|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?n?"
)

ID_RE = re.compile(r"[A-Za-z_$][\w$]*")

SPACE = " \t\r\n\f\v\u00a0\ufeff\u2028\u2029"

KEYS = tuple(WEIGHTS)

PIXEL_KEYS = tuple("p_" + k for k in KEYS)


def tokens_of(src: str) -> list[tuple[str, str, int]]:
    toks: list[tuple[str, str, int]] = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c in SPACE:
            i += 1
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            toks.append(("str", src[i : j + 1], i))
            i = j + 1
            continue
        if c == "`":
            j, depth = i + 1, 0
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if depth == 0 and src[j] == "`":
                    break
                if src.startswith("${", j):
                    depth += 1
                    j += 2
                    continue
                if depth and src[j] == "{":
                    depth += 1
                elif depth and src[j] == "}":
                    depth -= 1
                j += 1
            toks.append(("str", src[i : j + 1], i))
            i = j + 1
            continue
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            m = NUM_RE.match(src, i)
            toks.append(("num", m.group(0), i))
            i = m.end()
            continue
        if c.isalpha() or c in "_$":
            m = ID_RE.match(src, i)
            if m is None:
                i += 1
                continue
            toks.append(("id", m.group(0), i))
            i = m.end()
            continue
        if c == "/":
            p = toks[-1] if toks else None
            if (
                p is None
                or (p[0] == "p" and p[1] not in (")", "]", "}"))
                or (p[0] == "id" and p[1] in REGEX_PREV_WORDS)
            ):
                j, in_class = i + 1, False
                while j < n and src[j] != "\n":
                    if src[j] == "\\":
                        j += 2
                        continue
                    if src[j] == "[":
                        in_class = True
                    elif src[j] == "]":
                        in_class = False
                    elif src[j] == "/" and not in_class:
                        break
                    j += 1
                j += 1
                while j < n and src[j].isalnum():
                    j += 1
                toks.append(("re", src[i:j], i))
                i = j
                continue
        for p in PUNCT:
            if src.startswith(p, i):
                toks.append(("p", p, i))
                i += len(p)
                break
        else:
            toks.append(("p", c, i))
            i += 1
    return toks


def number(text: str) -> float | None:
    t = text.replace("_", "").rstrip("n")
    try:
        if t[:2].lower() == "0x":
            return float(int(t, 16))
        if t[:2].lower() == "0b":
            return float(int(t[2:], 2))
        if t[:2].lower() == "0o":
            return float(int(t[2:], 8))
        return float(t)
    except (ValueError, OverflowError):
        return None


class Array:

    __slots__ = ("n", "items")

    def __init__(self, n: int, items: list | None = None) -> None:
        self.n = n
        self.items = items


class Record:

    __slots__ = ("props",)

    def __init__(self, props: dict) -> None:
        self.props = props


class TypedArray:

    __slots__ = ("n", "site")

    def __init__(self, n: float | None, site: int) -> None:
        self.n = n
        self.site = site


class Unknown(Exception):
    pass


class Function:
    __slots__ = ("fid", "name", "params", "start", "end", "body", "expr", "parent")

    def __init__(self, fid, name, params, start, end, body, expr):
        self.fid, self.name, self.params, self.start, self.end, self.body, self.expr = (
            fid,
            name,
            params,
            start,
            end,
            body,
            expr,
        )
        self.parent = None


def zero() -> dict[str, float]:
    return {k: 0.0 for k in KEYS + PIXEL_KEYS} | {"px": 0.0}


def add(into: dict[str, float], other: dict[str, float], times: float = 1.0) -> None:
    for k in into:
        into[k] += other[k] * times


def weighted(c: dict[str, float]) -> float:
    return sum(WEIGHTS[k] * c[k] for k in KEYS)
