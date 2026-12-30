"""Finds modules whose object turns, moves or changes with the camera. The judge sees such an object from several sides
at once, so it would look wrong.

three.js offers two ways to do that: functions that run before or after each render, and changes of the shaders.
"""

from __future__ import annotations

import re
from functools import lru_cache

from . import shader
from .stretch.text import STRINGS, bracket_pairs, template_end, without_text

_SHADER_HOOK = re.compile(r"(?<![\w$])onBeforeCompile(?![\w$])")
_RENDER_HOOK = re.compile(r"(?<![\w$])on(?:Before|After)Render(?![\w$])")
_ANY_HOOK = re.compile(r"(?<![\w$])on(BeforeCompile|BeforeRender|AfterRender)(?![\w$])")
_HOOK_BY_TEXT = re.compile(r"\[\s*['\"`]on(?:Before|After)Render['\"`]\s*\]")
_FUNCTION_VALUE = re.compile(
    r"\s*[=:]\s*(?:async\s+)?"
    r"(?:function\b[^(]*\(|\(|(?P<name>[A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*))"
)
_LOOKS = (
    r"\.\s*(?:opacity|emissiveIntensity|envMapIntensity|roughness|metalness|clearcoat|clearcoatRoughness)\s*=(?!=)"
)
_CHANGES_LOOK = re.compile(_LOOKS)
_MOVES = re.compile(
    r"\.\s*(?:offset|center|repeat|rotation|quaternion|position|scale|matrix(?!World)\w*|uniforms|value|visible"
    r"|needsUpdate|map|geometry)\b(?:\s*\.\s*\w+)*\s*(?:[-+*/]?=(?!=)|\.\s*\w+\s*\()"
    r"|\.\s*(?:lookAt|setXYZW?|setXY|set[XYZ]|rotate\w+|translate\w+)\s*\("
)
_QUOTE = re.compile(r"['\"`]")
_SHADER_CODE = re.compile(r"[;{}=]|\b(?:float|vec[234]|mat[34]|varying|uniform)\b")
_SHADER_REMARK = re.compile(r"//[^\n]*|/\*.*?\*/|^[ \t]*#[^\n]*", re.S | re.M)
_NUMBER_IN_PLACE = " 1.0 "  # stands for a value that JavaScript fills into the shader


@lru_cache(maxsize=256)
def follows_camera(source: str) -> bool:
    if not _ANY_HOOK.search(source):
        return False
    try:
        code = without_text(source)
        if _HOOK_BY_TEXT.search(source) or _moved_by_function(code):
            return True
        return shader.follows_camera("\n".join(_shaders(source, code)) if _SHADER_HOOK.search(source) else "")
    except Exception:
        return True


def without_hooks(source: str) -> str:
    """The module with names for these functions that three.js does not know, so they never run."""
    return _ANY_HOOK.sub(r"unused\1", source)


# ---- functions that run at each render ----


def _moved_by_function(code: str) -> bool:
    """Whether a function at a render does more than change how strong a material shines, reflects or shows."""
    pairs = None
    for found in _RENDER_HOOK.finditer(code):
        pairs = pairs or bracket_pairs(code)
        body = _function_after(code, found.end(), pairs)
        if body is None or _MOVES.search(body) or not _CHANGES_LOOK.search(body):
            return True
    return False


def _function_after(code: str, start: int, pairs: dict[int, int]) -> str | None:
    """The body of the function that is assigned at `start`, None when it cannot be found."""
    if re.match(r"\s*\(", code[start:]):
        return _body_after_arguments(code, code.index("(", start), pairs)
    found = _FUNCTION_VALUE.match(code, start)
    if found is None:
        return None
    if not found["name"]:
        return _body_after_arguments(code, found.end() - 1, pairs)
    if re.match(r"\s*=>", code[found.end() :]):
        return _body(code, code.index("=>", found.end()) + 2, pairs)
    name = re.escape(re.split(r"\s*\.\s*", found["name"])[-1])
    declared = (
        rf"\bfunction\s+{name}\s*\("
        rf"|(?<![\w$.]){name}\s*[=:]\s*(?:function\b[^(]*)?\("
        rf"|(?<![\w$.]){name}\s*\((?=[^()]*\)\s*\{{)"
    )
    bodies = (_body_after_arguments(code, spot.end() - 1, pairs) for spot in re.finditer(declared, code))
    return next((body for body in bodies if body is not None), None)


def _body_after_arguments(code: str, opened: int, pairs: dict[int, int]) -> str | None:
    closed = pairs.get(opened)
    if closed is None:
        return None
    arrow = re.match(r"\s*(?:=>)?\s*", code[closed + 1 :])
    return _body(code, closed + 1 + (arrow.end() if arrow else 0), pairs)


def _body(code: str, start: int, pairs: dict[int, int]) -> str | None:
    rest = code[start:]
    start += len(rest) - len(rest.lstrip())
    if code[start : start + 1] == "{":
        return code[start : pairs[start]] if start in pairs else None
    end = code.find(";", start)
    return code[start : end if end > 0 else len(code)]


# ---- shaders ----


def _shaders(source: str, code: str) -> list[str]:
    """The texts in the module that look like shader code."""
    found_texts = []
    for found in _QUOTE.finditer(code):
        start, quote = found.start(), found.group()
        if quote == "`":
            text, filled_in = _without_values(source[start + 1 : template_end(source, start) - 1])
            for piece in filled_in:
                found_texts += _shaders(piece, without_text(piece))
        else:
            match = STRINGS[quote].match(source, start)
            text = source[start + 1 : match.end() - 1].replace("\\n", "\n").replace("\\t", " ") if match else ""
        if _SHADER_CODE.search(text):
            found_texts.append(_SHADER_REMARK.sub(" ", text))
    return found_texts


def _without_values(template: str) -> tuple[str, list[str]]:
    """The template with a number in place of each `${...}`, and what stood there."""
    kept, filled_in, at = [], [], 0
    while (start := template.find("${", at)) >= 0:
        end, depth = start + 2, 1
        while end < len(template) and depth:
            depth += {"{": 1, "}": -1}.get(template[end], 0)
            end += 1
        kept += [template[at:start], _NUMBER_IN_PLACE]
        filled_in.append(template[start + 2 : end - 1])
        at = end
    return "".join(kept) + template[at:], filled_in
