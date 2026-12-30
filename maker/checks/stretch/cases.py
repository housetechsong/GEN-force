"""What the search for stretching edits finds."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .text import NAME, Function

EDIT_FLAG_RATIO = 1.05

EDIT_ORDER = ("flag", "grey", "unknown", "remap", "region", "partial", "mirror", "uniform")

EDIT_TINY = 1e-6

EDIT_CONDITIONS = 6

EDIT_ALTERNATIVES = 16

FOR_OF = re.compile(r"\bfor\s*\(\s*(?:const|let|var)\s+(" + NAME + r")\s+of\b")

FOR_COUNT = re.compile(
    r"for\s*\(\s*(?:let|var)\s+(" + NAME + r")\s*=\s*([^;,]*?)\s*(?:,[^;]*)?;\s*\1\s*(<=?)\s*([^;]+?)\s*;"
    r"\s*([^)]*?)\s*\)"
)

KEYWORD = re.compile(
    r"(if|for|while|switch|with)\b\s*\(|(do|try|else)\b|(function)\b\s*\*?\s*" + NAME + r"\s*\(|(return|"
    r"continue|break)\b"
)

DECLARATION = re.compile(r"(?:const|let|var)\b\s*")

TRAVERSE = r"\s*\.\s*traverse(?:Visible)?\s*\("

EACH = r"\s*\.\s*children\s*(?:\.\s*(?:slice|concat)\s*\(\s*\)\s*)?\.\s*(?:forEach|map)\s*\("

CHILDREN_COPY = (
    r"(?:{n}\s*\.\s*children(?:\s*\.\s*(?:slice|concat)\s*\(\s*\))?|\[\s*\.\.\.\s*{n}\s*\.\s*children\s*\]"
    r"|Array\s*\.\s*from\s*\(\s*{n}\s*\.\s*children\s*\)|{n}\s*\.\s*children\s*\.\s*filter\s*\((?P<f>.*)\))"
)

SPREAD_EACH = re.compile(
    r"(?:Array\s*\.\s*from\s*\(\s*|\[\s*\.\.\.\s*)(" + NAME + r")\s*\.\s*children\s*[\])]\s*\.\s*"
    r"(?:forEach|map)\s*\("
)

PRESENCE = re.compile(
    r"\.(?:isMesh|isLine|isLineSegments|isLineLoop|isPoints|isSkinnedMesh|isSprite|isObject3D|isGroup|isScene"
    r"|isLight|isCamera|isBufferGeometry|geometry|material|visible|attributes|position|count)$"
)

TERM = re.compile(
    r"\s*(?:(?P<num>0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|(?P<name>"
    + NAME
    + r"(?:\s*\.\s*"
    + NAME
    + r")*)|(?P<op>\*\*|[-+*/%()\[\],?:]))"
)

AXIS_WRITES = {"setX": 0, "setY": 1, "setZ": 2}

AXES = "xyz"

SET_MADE = re.compile(r"new\s+(?:Weak)?(?:Set|Map)\s*\(")

MATRIX_SETS = (
    r"(?=\s*\.\s*(?:make\w*|compose|scale|multiply|premultiply|multiplyMatrices|copy|set|identity|invert|fromArray"
    r"|lookAt|extractRotation|setPosition)\s*\()"
)

VECTOR_READS = frozenset(
    "clone length lengthSq manhattanLength distanceTo distanceToSquared dot equals toArray getComponent "
    "angleTo".split()
)

NO_AXES = {"x": None, "y": None, "z": None}

EDIT_SITES = 16

EDIT_DEPTH = 150

COMPOUND = r"(?:\s*(?:\*\*|<<|>>>?|&&|\|\||\?\?|[-+*/%&|^])=(?!=)|\s*(?:\+\+|--))"

EMPTY_SET = re.compile(r"\s*new\s+(?:Weak)?Set\s*\(\s*(?:\[\s*\]\s*)?\)")

CLEAR = re.compile(r"(?:(?<![\w$])(" + NAME + r")\s*)?\.\s*clear\s*\(\s*\)|\.\s*children\s*\.\s*length\s*=(?!=)")

NOT_NODES = frozenset(
    "position scale rotation quaternion up matrix matrixWorld min max center color emissive offset repeat".split()
)

NOT_NODE_MADE = re.compile(
    r"\s*(?:new\s+(?:THREE\s*\.\s*)?(?:Vector[234]|Color|Euler|Quaternion|Matrix[34]|Box[23]|Sphere"
    r"|Spherical|Plane|Ray)\s*\(|[^;\n]*\.\s*(?:getCenter|getSize|getWorldPosition|getWorldScale"
    r"|getWorldDirection)\s*\()"
)

CHAINED_AXIS = re.compile(r"\s*" + NAME + r"(?:\s*\.\s*" + NAME + r")*\s*\.\s*scale\s*\.\s*[xyz]\s*=(?![=>])")

HAS_KIND = frozenset(
    "isMesh isSkinnedMesh isObject3D isBufferGeometry geometry material attributes position visible count".split()
)

LACKS_KIND = frozenset("isGroup isScene isLight isCamera isLine isLineSegments isLineLoop isPoints isSprite".split())


class TooDeep(Exception):
    pass


def depth_limited(method):

    def bounded(self, *args):
        self._depth += 1
        try:
            if self._depth > EDIT_DEPTH:
                raise TooDeep
            return method(self, *args)
        finally:
            self._depth -= 1

    bounded.__doc__ = method.__doc__
    return bounded


@dataclass
class Edit:
    at: int
    factors: list[tuple[float, float, float]] | None
    note: str = ""
    guards: list[tuple[str, bool]] = field(default_factory=list)
    presence: bool = False


@dataclass
class Loop:
    kind: str
    at: int
    owner: Function
    end: int
    lo: int
    hi: int
    part: str
    callback: bool
    reach: str
    names: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    fill: int | None = None


@dataclass
class Case:

    verdict: str
    kind: str
    line: int
    ratio: float | None = None
    factors: tuple[float, float, float] | None = None
    why: str = ""
    alternatives: tuple = ()

    def text(self) -> str:
        factors = "" if self.factors is None else " (" + ", ".join(f"{v:.4g}" for v in self.factors) + ")"
        ratio = "" if self.ratio is None else f" ratio {self.ratio:.4g}"
        return f"{self.verdict} {self.kind} L{self.line}{factors}{ratio}" + (f": {self.why}" if self.why else "")


MESH_START = re.compile(r"new\s+(?:THREE\s*\.\s*)?(?:Mesh|InstancedMesh|Points|Line|LineSegments|LineLoop)\s*\(")
