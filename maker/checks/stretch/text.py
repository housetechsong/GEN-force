"""Reads JavaScript as text: comments and strings, brackets, names and patterns."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache

NAME = r"[A-Za-z_$][\w$]*"

IDENTIFIER = re.compile(NAME)

LEVELS = 3

NAMES_CAP = 64

KEYWORDS = frozenset(
    (
        "await async break case catch class const continue debugger default delete do else export extends finally for "
        "function if import in instanceof let new of return super switch this throw try typeof var void while with yield"
    ).split()
)

GLOBALS = frozenset("Array BigInt Boolean Number Object String Symbol isFinite isNaN parseFloat parseInt".split())

REGEX_AFTER = frozenset("(,=:[!&|?{};+-*%<>~^")

REGEX_WORDS = frozenset("return typeof case do else in of new delete void throw yield await instanceof".split())

CONTINUES = frozenset("+-*/%=&|^!?:<>,.")

LEADS = frozenset(".?:+-*/%=&|^<>,")

TOKEN = re.compile(r"//|/\*|['\"`/]")

STRINGS = {"'": re.compile(r"'(?:[^'\\\n]|\\[\s\S])*'"), '"': re.compile(r'"(?:[^"\\\n]|\\[\s\S])*"')}

TEXT = re.compile(r"[^\n]")

BRACKETS = re.compile(r"[()\[\]{}]")

FUNCTION = re.compile(r"\bfunction\b\s*\*?\s*(" + NAME + r")?\s*\(")

ARROW = re.compile(r"=>")

METHOD = re.compile(r"(?<![\w$.])(" + NAME + r")\s*\(")

BOUND = re.compile(r"(?<![\w$.])(" + NAME + r")\s*(?::|=(?![=>]))\s*(?:async\s+)?$")

DECLARED_FUNCTION = re.compile(r"\bfunction\s*\*?\s*$")

LOOP = re.compile(r"\b(?:for|while)\s*\(|\bdo\b")

RETURN = re.compile(r"\breturn\b")

ARGUMENTS = re.compile(r"(?<![\w$.])arguments\b")

MAIN = re.compile(r"\bfunction\s+__asset\w*\s*\(")

EXPORT = re.compile(r"\bexport\s+default\s+function\b\s*\*?\s*(?:" + NAME + r"\s*)?\(")

CALLEE = re.compile(r"(\.\s*)?(" + NAME + r")\s*$")

CALL = re.compile(r"(" + NAME + r")\s*\(")

DEFAULT = re.compile(r"\s*=(?![=>])")

MESH = re.compile(r"new\s+(?:THREE\s*\.\s*)?(?:Mesh|InstancedMesh|Points|Line|LineSegments|LineLoop)\s*\(")

VECTOR = re.compile(r"new\s+(?:THREE\s*\.\s*)?Vector3\s*\(")

KEEPS_RATIO = re.compile(r"\.\s*(setScalar|multiplyScalar|divideScalar)\s*\(")

MATRIX_OPS = re.compile(r"\.\s*(makeScale|compose|scale)\s*\(")

GEOMETRY_OPS = re.compile(r"\.\s*(scale|applyMatrix4)\s*\(")

CHILDREN_WRITE = re.compile(r"\s*(?:\.\s*(?:push|unshift|splice)\s*\(|=(?![=>])|\[[^\]\n]*\]\s*=(?![=>]))")

ASSIGN = re.compile(r"\s*(=|\*=|/=|\+=|-=)(?![=>])")

COMPARED = re.compile(r"[=!<>]\s*=\s*$")

ASSIGNED = r"\s*=(?![=>])"

VECTOR_CHANGE = (
    r"\s*\.\s*(?:[xyz]\s*[-+*/]?=(?![=>])|(?:set\w*|copy|from\w+|multiply\w*|divide\w*|add\w*|sub\w*"
    r"|apply\w*|lerp\w*|normalize|negate|clamp\w*|max|min|round|floor|ceil|cross\w*|project\w*|reflect)\s*\()"
)

NUMBER = re.compile(
    r"\s*(?:(0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|(\*\*|[-+*/%(),])|("
    + NAME
    + r"(?:\s*\.\s*"
    + NAME
    + r")*))\s*"
)

MATH = {
    "Math.PI": math.pi,
    "Math.E": math.e,
    "Math.SQRT2": math.sqrt(2.0),
    "Math.SQRT1_2": math.sqrt(0.5),
    "Math.LN2": math.log(2.0),
    "Math.LN10": math.log(10.0),
}

MATH_CALLS = {
    "Math.sqrt": math.sqrt,
    "Math.abs": abs,
    "Math.cbrt": lambda x: math.copysign(abs(x) ** (1 / 3), x),
    "THREE.MathUtils.degToRad": math.radians,
    "MathUtils.degToRad": math.radians,
}

AXIS_SETTERS = {"setX": "x", "setY": "y", "setZ": "z"}

VECTOR_WRITES = frozenset("copy fromArray multiply divide add sub".split())

RATIO_WRITES = frozenset(
    (
        "setScalar multiplyScalar divideScalar addScalar subScalar negate normalize setLength round floor ceil roundToZero "
        "clampScalar clampLength"
    ).split()
)

OTHER_WRITES = frozenset(
    (
        "applyMatrix3 applyMatrix4 applyNormalMatrix applyQuaternion applyEuler applyAxisAngle lerp lerpVectors max min clamp "
        "multiplyVectors addVectors subVectors addScaledVector setFromMatrixScale setFromMatrixPosition setFromMatrixColumn "
        "setFromMatrix3Column setFromSpherical setFromSphericalCoords setFromCylindrical setFromCylindricalCoords setFromEuler "
        "setFromColor cross crossVectors projectOnVector projectOnPlane reflect transformDirection project unproject random "
        "randomDirection"
    ).split()
)

ONE = ("n", 1.0)

ZERO = ("n", 0.0)

FACTORY_ADDS = frozenset("add repeat ring group seam".split())

RECEIVER = re.compile(r"(?<![\w$.])(" + NAME + r")\s*$")

Span = tuple[int, int]


@lru_cache(maxsize=4096)
def name_pattern(name: str, suffix: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w$.])" + re.escape(name) + r"(?![\w$])" + suffix)


def blanked(text: str) -> str:
    return TEXT.sub(" ", text)


def template_end(text: str, start: int) -> int:

    n, j, stack = len(text), start + 1, [0]
    while j < n:
        c = text[j]
        if stack[-1] == 0:
            if c == "\\":
                j += 2
                continue
            if c == "`":
                stack.pop()
                if not stack:
                    return j + 1
            elif c == "$" and text.startswith("{", j + 1):
                stack.append(1)
                j += 1
        elif c == "`":
            stack.append(0)
        elif c in "'\"":
            found = STRINGS[c].match(text, j)
            j = found.end() if found else j + 1
            continue
        elif c == "{":
            stack[-1] += 1
        elif c == "}":
            stack[-1] -= 1
            if stack[-1] == 0:
                stack.pop()
        j += 1
    return n


def end_of_regex(text: str, start: int) -> int | None:

    n, j, in_class = len(text), start + 1, False
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "\n":
            return None
        if in_class:
            in_class = c != "]"
        elif c == "[":
            in_class = True
        elif c == "/":
            j += 1
            while j < n and (text[j].isalnum() or text[j] in "_$"):
                j += 1
            return j
        j += 1
    return None


def without_text(text: str) -> str:

    pieces: list[str] = []
    i, n, last = 0, len(text), ""
    while i < n:
        found = TOKEN.search(text, i)
        if found is None:
            break
        start, token = found.start(), found.group()
        code = text[i:start]
        pieces.append(code)
        if code.strip():
            last = code.rstrip()[-24:]
        if token in ("//", "/*"):
            end = text.find("\n" if token == "//" else "*/", start + 2)
            end = n if end < 0 else end + (0 if token == "//" else 2)
            pieces.append(blanked(text[start:end]))
        elif token in "'\"":
            match = STRINGS[token].match(text, start)
            line = text.find("\n", start)
            end = match.end() if match else (n if line < 0 else line)
            pieces.append(token + blanked(text[start + 1 : end]))
            last = '"'
        elif token == "`":
            end = template_end(text, start)
            pieces.append(token + blanked(text[start + 1 : end]))
            last = '"'
        else:
            word = re.search(NAME + "$", last)
            regex = not last or last[-1] in REGEX_AFTER or bool(word and word.group() in REGEX_WORDS)
            regex_end = end_of_regex(text, start) if regex else None
            if regex_end is None:
                pieces.append("/")
                last += "/"
                i = start + 1
                continue
            end = regex_end
            pieces.append(token + blanked(text[start + 1 : end]))
            last = '"'
        i = end
    pieces.append(text[i:])
    return "".join(pieces)


def bracket_pairs(code: str) -> dict[int, int]:
    pairs: dict[int, int] = {}
    stack: list[int] = []
    for found in BRACKETS.finditer(code):
        k = found.start()
        if code[k] in "([{":
            stack.append(k)
        elif stack:
            opened = stack.pop()
            pairs[opened] = k
            pairs[k] = opened
    return pairs


@dataclass(eq=False)
class Function:
    name: str
    params: tuple[str, ...]
    defaults: tuple[Span | None, ...]
    start: int
    end: int
    method: bool = False
    expression: bool = False
    parent: Function | None = None
    loose: bool = False


@dataclass
class Traced:
    names: list[tuple[Function, str, int]] = field(default_factory=list)
    made: list[tuple[Function, int, int]] = field(default_factory=list)
    meshes: list[tuple[Function, int, int]] = field(default_factory=list)
    open: bool = False
    calls: dict[int, list[tuple[Function, list[Span]]]] = field(default_factory=dict)
    followed: set[tuple[int, int, int]] = field(default_factory=set)
    weak: list[tuple[Function, str]] = field(default_factory=list)
