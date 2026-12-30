"""The texts in prompts/ and the answer formats. The line break at the end of a text file is not part of the text."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
Schema = dict[str, Any]


@cache
def text(name: str) -> str:
    return (HERE / "prompts" / f"{name}.md").read_text(encoding="utf-8").removesuffix("\n")


def words(content: str) -> dict[str, Any]:
    """A text as part of a request."""
    return {"type": "input_text", "text": content}


def builder(
    reply: str = "module", *, slanted: bool = False, face_on: bool = False, library: bool = True, visible_text: str = ""
) -> str:
    """The standing instructions for every request that writes code. `reply` is module, edits or lines."""
    return (
        text("builder")
        .replace("<<REPLY>>", text(f"builder_reply_{reply}"))
        .replace("<<SLANT>>", text("builder_slant") if slanted else "")
        .replace("<<LOW OBJECT>>", text("builder_face_on" if face_on else "builder_low_object"))
        + (text("builder_library") if library else "")
        + visible_text
    )


def rewrite(reply: str, focus: str, source: str) -> str:
    """The request to improve a module. `reply` is full, edits or lines."""
    return text("rewrite").format(reply=text(f"rewrite_reply_{reply}"), focus=focus, source=source)


def visible_text(lines: list[str], *, library: bool) -> str:
    """The words on the object as an addition to the instructions, with the letters of the library if it is used."""
    if not lines:
        return ""
    how = text("visible_text_library") + "\n" + text("lettering") if library else ""
    return text("visible_text") + how + "\n" + "\n".join(lines)


def repair_vertices(count: int, limit: int, goal: int, source: str) -> str:
    cut = (100 * (count - goal) + count - 1) // count
    return text("repair_vertices").format(count=count, limit=limit, goal=goal, cut=cut, source=source)


def repair_speed(loops: list[tuple[str | None, int]], source: str) -> str:
    lines = [f"- the loop in {name or 'the main function'}: about {pixels:,} pixel passes" for name, pixels in loops]
    return text("repair_speed").format(
        loops="\n".join(lines) if lines else "- (see the texture functions)", source=source
    )


STRING: Schema = {"type": "string"}
NUMBER: Schema = {"type": "number"}
WHOLE: Schema = {"type": "integer"}
YES_OR_NO: Schema = {"type": "boolean"}


def one_of(*values: str) -> Schema:
    return {"type": "string", "enum": list(values)}


def many(item: Schema) -> Schema:
    return {"type": "array", "items": item}


def record(**fields: Schema) -> Schema:
    return {"type": "object", "additionalProperties": False, "required": list(fields), "properties": fields}


def answer(name: str, **fields: Schema) -> Schema:
    return {"format": {"type": "json_schema", "name": name, "strict": True, "schema": record(**fields)}}


_TEXTS = many(record(text=STRING, where=STRING, colour=STRING, style=STRING, size=STRING))
VISIBLE_TEXT = answer("visible_text", texts=_TEXTS)
VISIBLE_TEXT_AND_KIND = answer("visible_text", texts=_TEXTS, kind=one_of("manufactured", "soft_or_organic"))
REVIEW = answer("draft_notes", strengths=many(STRING), weaknesses=many(STRING))
PENALTIES = answer("penalties", penalty_1=WHOLE, penalty_2=WHOLE, issues=STRING)
FACE_ON = answer("face_on", answer=one_of("yes", "no"))
CAMERA = answer(
    "camera",
    measurements=many(STRING),
    elevation=NUMBER,
    least=NUMBER,
    most=NUMBER,
    top=one_of("hidden", "sliver", "clear", "wide"),
)
CAMERA_SIDE = answer("direction", evidence=STRING, angle=NUMBER, sure=WHOLE, same_all_round=YES_OR_NO)
CAMERA_HEIGHT = answer("height", evidence=STRING, elevation=NUMBER, sure=WHOLE)


def lean_choice(letters: str, views: tuple[str, ...]) -> Schema:
    marks = record(**dict.fromkeys(views, NUMBER))
    return answer(
        "lean_choice",
        photo_camera=STRING,
        penalties=record(**dict.fromkeys(letters, marks)),
        best=one_of(*letters),
        sure=YES_OR_NO,
    )
