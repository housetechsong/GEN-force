"""Follows values through shader code (GLSL) to find colours, patterns or positions that depend on the camera's side.

Light and reflections naturally depend on the camera, so using its direction is fine by itself. What is not fine is a
direction of the camera that enters a pattern, an angle or the position of a point. Every value gets a `Kind` that tells
how it relates to the camera, and each operation gives the kind of its result.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from enum import IntEnum


class Kind(IntEnum):
    """From harmless to closest to the camera. When values are joined, the strongest kind wins."""

    EVEN = 1  # the same everywhere, such as a number
    FREE = 2  # depends on the place, but not on the camera
    PLACE = 3  # a point of the object before the view is applied
    CENTRE = 4  # the object's origin as the camera sees it
    GAZE = 5  # a point as the camera sees it
    OFFSET = 6  # a point relative to the origin as the camera sees it
    EDGE = 7  # a direction of the object in the world
    SIDE = 8  # a direction of the object as the camera sees it
    WORLD = 9  # a matrix from the object to the world
    BACK = 10  # a matrix from the camera to the object or the world
    TURN = 11  # a matrix to the camera
    STEP = 12  # a part of the way from the camera to a point
    RAY_PART = 13
    EYE_PART = 14
    AXIS_PART = 15
    SPAN = 16  # an axis of the camera times something that depends on the place
    AXIS = 17  # an axis of the camera
    EYE = 18  # the camera's position
    RAY = 19  # the direction from the camera to a point
    # Points with a fourth coordinate of 1, and the sum of two axes. They count as EVEN or FREE except in some products.
    ORIGIN = 101
    POINT = 102
    FRAMED = 103


# These names are used all over this file.
EVEN, FREE, PLACE, CENTRE, GAZE, OFFSET = Kind.EVEN, Kind.FREE, Kind.PLACE, Kind.CENTRE, Kind.GAZE, Kind.OFFSET
EDGE, SIDE, WORLD, BACK, TURN = Kind.EDGE, Kind.SIDE, Kind.WORLD, Kind.BACK, Kind.TURN
STEP, RAY, RAY_PART = Kind.STEP, Kind.RAY, Kind.RAY_PART
EYE, AXIS, SPAN, EYE_PART, AXIS_PART = Kind.EYE, Kind.AXIS, Kind.SPAN, Kind.EYE_PART, Kind.AXIS_PART
ORIGIN, POINT, FRAMED = Kind.ORIGIN, Kind.POINT, Kind.FRAMED

_OF_AXES = frozenset((EYE, AXIS, SPAN, EYE_PART, AXIS_PART))  # the same for the whole object
_OF_RAYS = frozenset((RAY, STEP, RAY_PART))  # different for each point
_OF_CAMERA = _OF_AXES | _OF_RAYS
_PARTS = frozenset((EYE_PART, AXIS_PART, RAY_PART))
_MATRICES = frozenset((TURN, BACK, WORLD))
_COUNTS_AS = {ORIGIN: EVEN, POINT: FREE, FRAMED: FREE}

_KNOWN = {
    "viewMatrix": TURN, "modelViewMatrix": TURN, "normalMatrix": TURN, "modelMatrix": WORLD, "cameraPosition": EYE,
    "vViewPosition": GAZE, "mvPosition": GAZE, "geometryViewDir": GAZE, "geometryPosition": GAZE,
    "isOrthographic": EVEN, "position": PLACE, "transformed": PLACE, "true": EVEN, "false": EVEN,
}  # fmt: skip
_POSITIONS = frozenset(("transformed", "gl_Position"))

_WORD = re.compile(
    r"[A-Za-z_]\w*|(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?[fFuU]?|[-+*/%]=|[=!<>]=|&&|\|\||\^\^|\+\+|--|\S"
)
# A point is placed relative to the object's origin on the screen, which turns a flat picture toward the camera.
_BILLBOARD = re.compile(
    r"\b(?:gl_Position|mvPosition)\s*\+?=[^;]*?modelViewMatrix\s*"
    r"(?:\[\s*3\s*\]|\*\s*vec4\s*\(\s*(?:vec3\s*\(\s*)?0?\.?0*\s*[,)])"
)
_TYPES = frozenset(
    (
        "float int uint bool void vec2 vec3 vec4 ivec2 ivec3 ivec4 mat2 mat3 mat4 sampler2D samplerCube"
    ).split()
)  # fmt: skip
_BEFORE_TYPES = frozenset(
    "varying uniform attribute const in out inout flat smooth highp mediump lowp precision invariant centroid".split()
)
_NOTHING_TO_DO = frozenset("{ } ; ) , else do break continue discard default".split())
_ASSIGNS = frozenset("= += -= *= /= %=".split())
_BINDS = {
    "?": 1, "||": 2, "^^": 2, "&&": 3, "==": 4, "!=": 4, "<": 5, ">": 5, "<=": 5, ">=": 5, "+": 6, "-": 6,
    "*": 7, "/": 7, "%": 7,
}  # fmt: skip

_ANGLE_CALLS = frozenset("sin cos tan asin acos atan radians".split())
_WEIGHT_CALLS = frozenset(
    (
        "smoothstep step exp exp2 lessThan greaterThan lessThanEqual greaterThanEqual equal notEqual any all not "
        "length distance"
    ).split()
)
_SIZE_CALLS = frozenset("abs sign min max clamp saturate sqrt inversesqrt pow pow2 pow3 pow4 log log2".split())
_PATTERN_CALLS = frozenset(
    (
        "floor fract mod ceil texture2D texture textureLod texture2DLodEXT textureGrad texture2DGradEXT texture2DProj"
    ).split()
)  # fmt: skip

_MOST_PASSES = 4
_DEEPEST_CALL = 12


def follows_camera(code: str) -> bool:
    return bool(_BILLBOARD.search(code)) or _Program(code).follows


def _plain(kind: Kind) -> Kind:
    return _COUNTS_AS.get(kind, kind)


def _no_place(kind: Kind) -> Kind:
    return FREE if kind == PLACE else _plain(kind)


def _strongest(*kinds: Kind) -> Kind:
    return max(map(_plain, kinds))


class _Program:
    """The code of all shaders of a module, read as one program."""

    def __init__(self, code: str) -> None:
        self.shared: dict[str, Kind] = {}  # variables that go from one shader to the next
        self.follows = False
        self._functions: dict[str, tuple[list[str], list[str]]] = {}  # names of the arguments, and the body
        main = self._without_functions(_WORD.findall(code))
        for _ in range(_MOST_PASSES):  # until the shared variables do not change any more
            before = dict(self.shared)
            self.follows = False
            self._known: dict[tuple[str, tuple[Kind, ...]], Kind] = {}
            self._run(main, {}, 0)
            if self.shared == before:
                break

    def _without_functions(self, words: list[str]) -> list[str]:
        """Sets the functions aside and returns the rest, together with the content of `main`."""
        rest, at = [], 0
        while at < len(words):
            if words[at] in _TYPES and words[at + 2 : at + 3] == ["("] and words[at + 1].isidentifier():
                closed = _closing(words, at + 2)
                if closed is not None and words[closed + 1 : closed + 2] == ["{"]:
                    if words[at + 1] == "main":
                        at = closed + 2
                        continue
                    end = _closing(words, closed + 1)
                    if end is not None:
                        arguments, body = _argument_names(words[at + 3 : closed]), words[closed + 2 : end]
                        self._functions[words[at + 1]] = arguments, body
                        at = end + 1
                        continue
            rest.append(words[at])
            at += 1
        return rest

    def _run(self, words: list[str], known: dict[str, Kind], depth: int) -> Kind:
        reader = _Reader(self, words, known, depth)
        while reader.at < len(words):
            before = reader.at
            reader.statement()
            if reader.at == before:
                reader.at += 1
        return reader.returned

    def note(self) -> Kind:
        """Something depends on the camera that must not."""
        self.follows = True
        return FREE

    # ---- calls ----

    def call(self, name: str, kinds: list[Kind], depth: int) -> Kind:
        only_place = PLACE in kinds and all(_plain(kind) in (PLACE, EVEN) for kind in kinds)
        if only_place and name in ("vec2", "vec3", "vec4", "normalize", "abs"):
            return PLACE
        if name in self._functions and depth < _DEEPEST_CALL:
            return self._own_function(name, tuple(kinds), depth + 1)
        kinds = [_no_place(kind) for kind in kinds]
        held = set(kinds)
        if name in ("vec2", "vec3", "vec4", "float", "int"):
            return self._vector(name, kinds)
        if name in ("mat2", "mat3", "mat4"):
            if len(kinds) == 1:
                return kinds[0]
            if held & _PARTS:
                return self.note()
            return TURN if held == {SIDE} else BACK if held == {AXIS} else FREE
        if name in ("transpose", "inverse") and kinds:
            return {TURN: BACK, BACK: TURN}.get(kinds[0], kinds[0])
        if name == "normalize" and kinds:
            return {STEP: RAY, EYE: AXIS}.get(kinds[0], kinds[0])
        if name == "dot" and len(kinds) == 2:
            return _dot(*kinds)
        if name == "cross" and len(kinds) == 2:
            only_rays = held & _OF_RAYS and held <= _OF_RAYS | {EVEN}
            return self.note() if held & _OF_AXES or only_rays else FREE
        if name == "mix" and len(kinds) == 3:
            return self._mix(*kinds[:2])
        if name in _ANGLE_CALLS:
            return self.note() if held & (_OF_AXES | {RAY_PART}) else weight(*kinds)
        if name in _PATTERN_CALLS:
            return self.note() if held & _OF_AXES else weight(*kinds)
        if name in _WEIGHT_CALLS:
            return weight(*kinds)
        if name in _SIZE_CALLS:
            return _strongest(*kinds) if held <= _PARTS | {EVEN} else weight(*kinds)
        if name == "inverseTransformDirection" and len(kinds) == 2:
            return self.times(kinds[0], kinds[1])
        if name == "transformDirection" and len(kinds) == 2:
            return self.times(kinds[1], kinds[0])
        return FREE

    def _own_function(self, name: str, kinds: tuple[Kind, ...], depth: int) -> Kind:
        if (name, kinds) not in self._known:
            self._known[name, kinds] = FREE  # for a function that calls itself
            names, body = self._functions[name]
            self._known[name, kinds] = self._run(body, dict(zip(names, kinds, strict=False)), depth)
        return self._known[name, kinds]

    def _vector(self, name: str, kinds: list[Kind]) -> Kind:
        held = set(kinds)
        if held & _PARTS:
            if not held <= _PARTS | {EVEN}:
                return self.note() if held & _OF_AXES else FREE
            if len(kinds) == 1 or name == "vec2":
                return _strongest(*kinds)
            return RAY if RAY_PART in held else EYE if EYE_PART in held else AXIS
        if name == "vec4" and len(kinds) == 2 and kinds[1] == EVEN:
            return kinds[0]
        return _strongest(*kinds) if kinds else EVEN

    def _mix(self, a: Kind, b: Kind) -> Kind:
        pair = {a, b}
        if pair & _OF_AXES and not pair & _OF_RAYS and not pair <= _OF_AXES | {EVEN}:
            return self.note()
        if pair & _OF_RAYS and not pair <= _OF_CAMERA | {EVEN}:
            return FREE
        return _strongest(a, b)

    # ---- parts of a value ----

    def field(self, kind: Kind, name: str) -> Kind:
        kind = _plain(kind)
        if name in ("xyz", "rgb", "stp", "xyzw", "rgba", "stpq"):
            return kind
        if name in ("w", "a", "q"):
            return FREE if kind == FREE else EVEN
        if kind in _OF_AXES or kind == SIDE:
            return AXIS_PART
        if kind in _OF_RAYS:
            return RAY_PART
        if kind == OFFSET:
            return FREE if name in ("z", "b") else self.note()
        return EVEN if kind == EDGE else kind

    def element(self, kind: Kind, index: str) -> Kind:
        """One element of a vector or one column of a matrix."""
        last = index == "3"
        if kind == TURN:
            return CENTRE if last else SIDE
        if kind == BACK:
            return EYE if last else AXIS
        if kind == WORLD:
            return EVEN if last else EDGE
        return self.field(kind, "w" if last else "z")

    # ---- arithmetic ----

    def plus(self, a: Kind, b: Kind, minus: bool = False) -> Kind:
        if {a, b} <= {SPAN, FRAMED}:
            return FRAMED
        if PLACE in (a, b) and {_plain(a), _plain(b)} <= {PLACE, EVEN, FREE}:
            return PLACE
        a, b = _no_place(a), _no_place(b)
        pair = {a, b}
        if pair == {GAZE, CENTRE} or OFFSET in pair and pair <= {OFFSET, GAZE, EVEN, FREE}:
            return OFFSET
        if pair & _OF_RAYS:
            return _strongest(a, b) if pair <= _OF_CAMERA | {EVEN} else RAY if RAY in pair else FREE
        if pair & _OF_AXES:
            if pair <= _OF_AXES | {EVEN}:
                return _strongest(a, b)
            return RAY if minus and a in (EYE, AXIS) or EYE in pair else self.note()
        if CENTRE in pair and FREE in pair:
            return GAZE
        if pair & {SIDE, EDGE} and FREE in pair:
            return FREE
        return _strongest(a, b)

    def times(self, a: Kind, b: Kind) -> Kind:
        if a in _MATRICES and b in _MATRICES:
            return TURN if TURN in (a, b) else BACK if BACK in (a, b) else WORLD
        if a in _MATRICES:
            return _transformed(a, b, to_object=a == BACK)
        if b in _MATRICES:
            return _transformed(b, a, to_object=b == TURN)
        return scaled(a, b)


def _transformed(matrix: Kind, vector: Kind, to_object: bool) -> Kind:
    if matrix == WORLD:
        return vector if vector in _OF_CAMERA else {EVEN: EDGE, ORIGIN: EVEN}.get(vector, FREE)
    if to_object:
        known = {GAZE: RAY, CENTRE: EYE, ORIGIN: EYE, EVEN: AXIS}
        return vector if vector in _OF_CAMERA else known.get(vector, FREE)
    known = {EVEN: SIDE, ORIGIN: CENTRE, POINT: GAZE, PLACE: OFFSET}
    return GAZE if vector in _OF_CAMERA else known.get(vector, FREE)


def scaled(a: Kind, b: Kind, divided: bool = False) -> Kind:
    if PLACE in (a, b) and {_plain(a), _plain(b)} <= {PLACE, EVEN}:
        return PLACE
    a, b = _no_place(a), _no_place(b)
    pair = {a, b}
    if pair & _OF_RAYS or pair & _OF_AXES and GAZE in pair:
        if pair & _PARTS and not pair & (_OF_CAMERA - _PARTS):
            return RAY_PART
        return STEP if FREE in pair and not divided else RAY
    if pair & _OF_AXES:
        if pair <= _PARTS | {EVEN}:
            return _strongest(a, b)
        if pair & _PARTS and not pair & {EYE, AXIS, SPAN}:
            return AXIS_PART
        if divided:
            return a
        return AXIS if pair <= {EYE, AXIS, EYE_PART, AXIS_PART, EVEN} else SPAN
    if pair & {SIDE, EDGE}:
        if divided or len(pair) > 1 and pair <= {SIDE, EDGE, EVEN}:
            return a if a in (SIDE, EDGE) else b
        return FREE
    return _strongest(a, b)


def weight(*kinds: Kind) -> Kind:
    """The kind of a number that says how much of something there is."""
    return EVEN if all(kind == EVEN or kind in _OF_AXES for kind in kinds) else FREE


def _dot(a: Kind, b: Kind) -> Kind:
    for one, other in ((a, b), (b, a)):
        if one == SIDE:
            return {GAZE: RAY_PART, CENTRE: EYE_PART, EVEN: AXIS_PART, SIDE: EVEN}.get(other, FREE)
        if other in (EVEN, EDGE) and one in _OF_CAMERA:
            return RAY_PART if one in _OF_RAYS else AXIS_PART
    return EVEN if a == b == EVEN else FREE


def _closing(words: list[str], opened: int) -> int | None:
    opens = words[opened]
    closes, depth = {"(": ")", "{": "}"}[opens], 0
    for at in range(opened, len(words)):
        depth += (words[at] == opens) - (words[at] == closes)
        if depth == 0:
            return at
    return None


def _argument_names(words: list[str]) -> list[str]:
    arguments: list[list[str]] = [[]]
    for word in words:
        if word == ",":
            arguments.append([])
        elif word not in ("[", "]") and not word[0].isdigit():
            arguments[-1].append(word)
    return [argument[-1] for argument in arguments if argument]


class _Reader:
    """Reads the words of one function from left to right, each branch as if it always runs."""

    def __init__(self, program: _Program, words: Sequence[str], known: dict[str, Kind], depth: int) -> None:
        self.at = 0
        self.returned = EVEN
        self._program, self._words, self._known, self._depth = program, words, known, depth
        self._target = self._part = ""  # the variable that was read last, and which part of it

    def _word(self, ahead: int = 0) -> str:
        at = self.at + ahead
        return self._words[at] if at < len(self._words) else ""

    def _next(self) -> str:
        word = self._word()
        self.at += 1
        return word

    def _skip(self, word: str) -> None:
        if self._word() == word:
            self.at += 1

    def _lookup(self, name: str) -> Kind:
        return self._known.get(name) or self._program.shared.get(name) or _KNOWN.get(name, FREE)

    def _store(self, name: str, kind: Kind) -> None:
        shared = self._program.shared
        if name in shared:
            shared[name] = _strongest(shared[name], kind)
        else:
            self._known[name] = kind

    # ---- statements ----

    def statement(self) -> None:
        word = self._word()
        if word in _NOTHING_TO_DO:
            self.at += 1
        elif word in ("if", "while", "switch"):
            self.at += 1
            self._skip("(")
            self._expression()
            self._skip(")")
        elif word == "for":
            self.at += 1
            self._skip("(")
        elif word == "return":
            self.at += 1
            if self._word() != ";":
                self.returned = _strongest(self.returned, self._expression())
        else:
            lead = ""
            while self._word() in _BEFORE_TYPES:
                lead = lead if lead in ("varying", "uniform", "in", "out") else self._word()
                self.at += 1
            if self._word() in _TYPES and self._word(1).isidentifier():
                self.at += 1
                self._declaration(shared=lead in ("varying", "in", "out"))
            else:
                self._expression()

    def _declaration(self, shared: bool) -> None:
        while self._word().isidentifier():
            name = self._next()
            while self._word() == "[":
                while self.at < len(self._words) and self._next() != "]":
                    pass
            if shared:
                if name not in _KNOWN:
                    self._program.shared.setdefault(name, EVEN)
            elif self._word() == "=":
                self.at += 1
                self._known.pop(name, None)
                self._store(name, self._expression())
            elif name not in _KNOWN:
                self._known[name] = EVEN
            if self._word() != ",":
                break
            self.at += 1

    # ---- expressions ----

    def _expression(self, least: int = 0) -> Kind:
        kind = self._value()
        while True:
            sign = self._word()
            if sign in _ASSIGNS and least <= 1:
                kind = self._assignment(kind, sign)
                continue
            binds = _BINDS.get(sign)
            if binds is None or binds < least:
                return kind
            self.at += 1
            if sign == "?":
                one = self._expression()
                self._skip(":")
                kind = _strongest(one, self._expression(1))
                continue
            other = self._expression(binds + 1)
            if sign in "+-":
                kind = self._program.plus(kind, other, minus=sign == "-")
            elif sign == "*":
                kind = self._program.times(kind, other)
            elif sign in "/%":
                kind = kind if kind in _MATRICES else scaled(kind, other, divided=True)
            else:
                kind = weight(kind, other)

    def _assignment(self, held: Kind, sign: str) -> Kind:
        name, part = self._target, self._part
        self.at += 1
        kind = self._expression(1)
        if not name:
            return kind
        if name in _POSITIONS and kind in _OF_CAMERA:
            self._program.note()
        if sign in ("+=", "-="):
            kind = self._program.plus(held, kind, minus=sign == "-=")
        elif sign == "*=":
            kind = self._program.times(held, kind)
        elif sign != "=":
            kind = scaled(held, kind, divided=True)
        if part:
            whole = self._lookup(name)
            if kind in _PARTS:
                if whole in _OF_CAMERA | {EVEN}:
                    kind = RAY if kind == RAY_PART or whole in _OF_RAYS else AXIS
                else:
                    kind = self._program.note() if kind in _OF_AXES else FREE
            kind = _strongest(whole, kind)
        self._store(name, kind)
        return kind

    def _value(self) -> Kind:
        word = self._next()
        if word in ("-", "+", "!", "++", "--"):
            return self._value()
        name = part = ""
        if word == "(":
            kind = self._expression()
            self._skip(")")
        elif word[:1].isdigit() or word[:1] == "." and word[1:2].isdigit():
            kind = EVEN
        elif word.isidentifier():
            if self._word() == "(":
                kind = self._called(word)
            else:
                name, kind = word, self._lookup(word)
        else:
            if word in (")", ";", "}", ",", "]", ":"):
                self.at -= 1
            return FREE
        while self._word() in (".", "[", "++", "--"):
            sign = self._next()
            if sign == ".":
                field = self._next()
                kind = self._program.field(kind, field)
                part = part or field
            elif sign == "[":
                index = self._word()
                self._expression()
                self._skip("]")
                kind = self._program.element(kind, index)
                part = part or index
        self._target, self._part = name, part
        return kind

    def _called(self, name: str) -> Kind:
        self.at += 1
        kinds = []
        while self._word() not in (")", ""):
            before = self.at
            kinds.append(self._expression())
            self._skip(",")
            if self.at == before:
                self.at += 1
        self.at += 1
        kind = self._program.call(name, kinds, self._depth)
        if name == "vec4" and kind in (EVEN, FREE, PLACE) and self._word(-2) in ("1.0", "1.", "1"):
            return ORIGIN if kind == EVEN else POINT
        return kind
