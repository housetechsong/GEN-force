"""Finds out from how high the photo looks at the object, and how far the object must lean to look like that.

The cameras of the competition look at an object almost level. An object that the photo shows from above therefore leans
toward the viewer.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, Literal

import numpy as np
from PIL import Image

from . import budget, outline, pictures, prompts
from . import settings as s
from .calls import TRY_LATER, Call, Desk
from .photo import Photo
from .renderer import Renderer

Shape = Literal["low", "middle", "tall"]
PHOTO_SIDE = 768
SIDE_TRIM = 70 / 512  # the object does not reach the edges of these renders
LEANS: dict[Shape, tuple[int, ...]] = {"low": (15, 22, 30, 38), "middle": (8, 15, 22), "tall": (0, 8, 15)}
# Leaning by the full height of the camera would hide the front of an object that is not low.
LESS: dict[Shape, int] = {"low": 0, "middle": -8, "tall": -8}
# With two estimates of the height: this much less than their mean, nothing below LEAST
LESS_MEASURED, LEAST_LEAN, MOST_LEAN = 9, 3, 38


def shape_of(pair: bytes) -> tuple[Shape, float] | None:
    """How tall the object is, and its height divided by its width, from renders of the front and the right side.
    None when nothing is visible or when it is much thinner in one direction than in the other."""
    pixels = np.asarray(pictures.load(pair))
    half = pixels.shape[1] // 2
    masks = [(view < 245).any(-1) for view in (pixels[:, :half], pixels[:, half:])]
    if not all(mask.any() for mask in masks):
        return None
    sizes = [outline.box(mask) for mask in masks]
    wide, narrow = max(width for _, width in sizes), min(width for _, width in sizes)
    if narrow < 0.25 * wide:
        return None
    ratio = max(height for height, _ in sizes) / wide
    return "tall" if ratio >= 0.65 else "low" if ratio < 0.5 else "middle", ratio


def lean_for(shape: Shape, above: float, measured: float | None) -> int:
    """The lean for a photo that looks down by `above` degrees, or by `measured` degrees according to the renders."""
    if shape == "tall" and measured is not None:
        goal = (above + measured) / 2 - LESS_MEASURED
        return round(min(MOST_LEAN, goal)) if goal >= LEAST_LEAN else 0
    goal = above + LESS[shape]
    return min(LEANS[shape], key=lambda lean: (abs(lean - goal), lean))


class Camera:
    """The questions about the camera of one photo. Each is asked at most once."""

    def __init__(self, photo: Photo, desk: Desk, renderer: Renderer) -> None:
        self.asked = False
        self.lean: int | None = None  # the lean that the object already has because of the photo's camera
        self.kept: tuple[float, ...] = ()  # costs that the questions with sheets must leave room for
        self._photo, self._desk, self._renderer = photo, desk, renderer
        self._above: float | None = None
        self._measured: float | None = None
        self._sheets_asked = False

    def question(self) -> Call:
        """How high is the camera, judged by the photo alone?"""
        return self._call(s.ID_CAMERA, "camera", s.OUTPUT_CAMERA, prompts.CAMERA)

    def above(self) -> float | None:
        """By how many degrees the photo looks down on the object."""
        if not self.asked:
            self.asked = True
            reply = self._desk.send_one(self.question())
            self._above = _number(reply.output_text, "elevation") if reply is not None else None
        return self._above

    def lean_like_photo(self, upright: str) -> int | None:
        """The lean that shows the object as the photo does. None when that cannot be told."""
        if self.lean is not None:
            return self.lean
        found = shape_of(self._renderer.render(upright, s.FAR_PAIR))
        above = self.above() if found else None
        if found is None or above is None:
            return None
        return lean_for(found[0], above, self._measured_above(upright, above) if found[0] == "tall" else None)

    def _measured_above(self, upright: str, above: float) -> float | None:
        if not self._sheets_asked:
            self._sheets_asked = True
            try:
                self._measured = self._compare_with_renders(upright, above)
            except TRY_LATER:
                raise
            except Exception:
                self._measured = None
        return self._measured

    def _compare_with_renders(self, upright: str, above: float) -> float | None:
        """Lets a model find the photo's direction among renders from all sides, and then its height among renders from
        that side."""
        around = self._renderer.render(upright, replace(s.ROUND, phis=(0.0 - above,) * len(s.SHEET_SIDES)))
        marks = [f"{side:+d}" if side else "0" for side in s.SHEET_SIDES]
        page = pictures.marked_sheet(around, marks, s.SHEET_PAPER, SIDE_TRIM)
        call = self._call(s.ID_CAMERA_SIDE, "side", s.OUTPUT_SHEET, prompts.CAMERA_SIDE, page)
        if not self._desk.budget.allows([2 * call.planned_cost, *self.kept], keep_calls=1, limit=call.limit):
            return None
        reply = self._desk.send_one(call)
        side = _number(reply.output_text, "angle") if reply is not None else None
        if side is None:
            return None
        if json.loads(reply.output_text).get("same_all_round"):
            side = 0.0
        upward = self._renderer.render(upright, replace(s.UPWARD, thetas=(side % 360,) * len(s.SHEET_HEIGHTS)))
        page = pictures.marked_sheet(upward, [str(height) for height in s.SHEET_HEIGHTS], s.SHEET_PAPER)
        reply = self._desk.send_one(
            self._call(s.ID_CAMERA_HEIGHT, "height", s.OUTPUT_SHEET, prompts.CAMERA_HEIGHT, page)
        )
        return _number(reply.output_text, "elevation") if reply is not None else None

    def _call(self, number: int, name: str, cap: int, answer: dict[str, Any], page: Image.Image | None = None) -> Call:
        picture = pictures.load(self._photo.data)
        picture.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
        shown = [picture] if page is None else [picture, page]
        content = [prompts.words(prompts.text(name)), *(pictures.part(pictures.png(image)) for image in shown)]
        system = prompts.text(f"{name}_system")
        return Call(number, s.SOL, "high", system, content, cap, answer, limit=budget.USABLE_HARD)


def _number(answer: str, name: str) -> float | None:
    """An angle from the answer, None when it is missing or not possible."""
    try:
        value = float(json.loads(answer)[name])
    except (ValueError, TypeError, KeyError):
        return None
    return value if -90 <= value <= 90 else None
