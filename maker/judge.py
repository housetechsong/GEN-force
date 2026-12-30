"""Decides whether a new version replaces the old one.

A model sees the photo and both versions from one side at a time, and gives each a penalty. The place of a version in
the question can sway the model, so the order changes from question to question. Its remarks go into the next request.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any, NamedTuple

from . import budget, module, outline, pictures, prompts
from . import settings as s
from .calls import SERVICE_DOWN, Call, Desk
from .photo import Photo
from .prompts import text, words
from .rater import AT_ONCE, Rater
from .renderer import Renderer
from .schedule import Worker
from .versions import Version


class Remark(NamedTuple):
    angle: str
    old_first: bool
    gain: float  # by how much the penalty of the new version is smaller
    text: str


class Judge:
    def __init__(self, photo: Photo, desk: Desk, renderer: Renderer, rater: Rater) -> None:
        self.notes = ""  # remarks about the last two versions, for the next request
        self.worker: Worker = s.JUDGE_CAREFUL
        self.waits_to_stand = False  # the first version of the object that stands is kept in any case
        self.last_credits = False  # only the last credits are left, which these questions may use
        self._photo, self._desk, self._renderer, self._rater = photo, desk, renderer, rater

    # ---- questions ----

    def question(self, number: int, first: bytes, second: bytes, angle: str, cap: int, worker: Worker) -> Call:
        content = [
            words("Reference image (target object):"),
            self._photo.target,
            words("3D model 1:"),
            pictures.part(first),
            words("3D model 2:"),
            pictures.part(second),
            words(text("judge").format(angle_desc=angle)),
        ]
        return Call(number, *worker, text("judge_system"), content, cap, prompts.PENALTIES)

    def costs(self, angles: int, cap: int = s.OUTPUT_ASK) -> tuple[float, ...]:
        """What the questions about a new version cost, one for each angle."""
        return tuple(
            self.question(0, b"", b"", angle, cap, self.worker).planned_cost for angle in s.JUDGE_ANGLES[:angles]
        )

    # ---- one version after the other ----

    def keeps(self, old: Version, new: Version, number: int, angles: int, strong: bool = False) -> bool:
        """Whether the new version is good enough. Sets the notes. `strong` says that credits are short, because a
        strong edit was just made."""
        if self._stands_now(new):
            return True
        remarks = self._ask(old, new, number, angles, strong)
        if remarks is None:
            self.notes = ""
            return False
        gains = [remark.gain for remark in remarks]
        if new.unfinished:
            kept = len(gains) >= angles and min(gains) >= 0 and sum(gains) > 0
        else:
            kept = bool(gains) and sum(gains) / len(gains) >= -s.JUDGE_DRAW
        self.notes = _notes(remarks, kept)
        return kept

    def keeps_strong(self, old: Version, new: Version, number: int, angles: int, least: float | None) -> bool:
        """The same after an edit by FINISHER, which is usually good. When `least` is given, the rater must find the new
        version better by more than that."""
        if self._stands_now(new):
            return True
        remarks = self._ask(old, new, number, angles, strong=True)
        gains = [remark.gain for remark in remarks or ()]
        not_bad = not gains or sum(gains) / len(gains) > -s.JUDGE_DRAW_STRONG
        kept = not_bad and (least is None or self._outranks(old, new, least))
        self.notes = _notes(remarks, kept) if least is not None and remarks is not None else ""
        return kept

    def _ask(self, old: Version, new: Version, number: int, angles: int, strong: bool) -> list[Remark] | None:
        """The answers that can be read, None when the credits are too short to ask."""
        cap = s.LAST_STRONG_ASK if self.last_credits else s.OUTPUT_ASK
        pairs = ((old.front[0], new.front[0]), (new.front[1], old.front[1]))
        calls = [
            self.question(number + at, *pairs[at], angle, cap, self.worker)
            for at, angle in enumerate(s.JUDGE_ANGLES[:angles])
        ]
        if not self._affordable(calls, strong):
            return None
        remarks = []
        for at, reply in enumerate(self._desk.send(calls)):
            try:
                marks: Any = json.loads(reply.output_text) if reply is not None else None
                one, two = float(marks["penalty_1"]), float(marks["penalty_2"])
                said = str(marks.get("issues", ""))
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
            remarks.append(Remark(s.JUDGE_ANGLES[at], at == 0, one - two if at == 0 else two - one, said))
        return remarks

    def _affordable(self, calls: Sequence[Call], strong: bool) -> bool:
        allows = self._desk.budget.allows
        if self.last_credits:
            for call in calls:
                call.held, call.limit = call.cap, budget.USABLE_LAST
            return self._desk.fits_last([call.last_cost for call in calls])
        if strong:
            for call in calls:
                call.limit = budget.USABLE_HARD
            if allows([call.full_cost for call in calls], limit=budget.USABLE_HARD):
                return True
            for call in calls:
                call.cap = s.OUTPUT_ASK_LATE
        elif not allows([call.planned_cost for call in calls]):
            return False
        return allows([call.full_cost for call in calls], limit=budget.USABLE_HARD)

    def _outranks(self, old: Version, new: Version, least: float) -> bool:
        with AT_ONCE:
            if least < 0 and self._rater.ratings_left(new.front) < s.RATINGS_UNDO:
                return True
            return self._rater.above("rate", new.front, old.front, least)

    # ---- two lines ----

    def line_costs(self) -> tuple[float, ...]:
        """What the questions about the ends of two lines cost."""
        costs = (self.question(0, b"", b"", angle, s.OUTPUT_ASK, s.JUDGE_QUICK) for angle in s.LINE_ANGLES)
        return tuple(call.planned_cost for call in costs) * 2

    def prefers_second(self, first: Version, second: Version) -> bool:
        """Whether the end of the second line is better, judged from four sides and in both orders."""
        if first.source == second.source:
            return False
        calls = [
            self.question(s.ID_LINES + 2 * at + turn, a.front[at], b.front[at], angle, s.OUTPUT_ASK, s.JUDGE_QUICK)
            for at, angle in enumerate(s.LINE_ANGLES)
            for turn, (a, b) in enumerate(((first, second), (second, first)))
        ]
        allows = self._desk.budget.allows
        if not allows([call.planned_cost for call in calls]):
            return False
        if not allows([call.full_cost for call in calls], limit=budget.USABLE_HARD):
            return False
        gaps = [_gap(reply) for reply in self._desk.send(calls)]
        gains = [
            (straight - turned) / 2
            for straight, turned in zip(gaps[::2], gaps[1::2], strict=True)
            if straight is not None and turned is not None
        ]
        return bool(gains) and sum(gains) / len(gains) > 0

    # ---- flat objects ----

    def should_face_on(self, version: Version) -> bool:
        """Whether the object lies flat although the photo shows the broad face of a thin flat object."""
        if self._photo.slanted or module.TILT not in version.source:
            return False
        try:
            size = self._upright_size(version)
        except Exception:
            return False
        try:
            if size is None or size[0] >= s.FLAT_HEIGHT * size[1]:
                return False
            photo = outline.Photo(self._photo.data)
            masks = (photo.mask(strictness) for strictness in (1.0, 0.75, 0.5))
            mask = next((mask for mask in masks if mask is not None), None)
            if mask is None:
                return False
            height, width = outline.box(mask)
            if 1.0 / float(width / height) < s.FLAT_PHOTO_HEIGHT:
                return False
            content = [words(text("face_on")), self._photo.target]
            system = text("face_on_system")
            call = Call(s.ID_FACE_ON, s.SOL, "high", system, content, s.OUTPUT_FACE_ON, prompts.FACE_ON)
            reply = self._desk.send_one(call)
            return reply is not None and json.loads(reply.output_text).get("answer") == "yes"
        except SERVICE_DOWN:
            raise
        except Exception:
            return False

    def _stands_now(self, new: Version) -> bool:
        if not self.waits_to_stand or not self._stands(new):
            return False
        self.waits_to_stand = False
        self.notes = ""
        return True

    def _stands(self, version: Version) -> bool:
        try:
            size = self._upright_size(version)
            return size is not None and size[0] >= s.STANDING_HEIGHT * size[1]
        except SERVICE_DOWN:
            raise
        except Exception:
            return False

    def _upright_size(self, version: Version) -> tuple[int, int] | None:
        """Height and largest width of the object without its lean, in pixels. None when a render shows nothing."""
        upright = version.source.replace(module.TILT, "", 1)
        sizes = []
        with self._renderer.not_counted():
            for camera in (s.STRAIGHT, s.STRAIGHT_SIDE):
                mask = outline.render_mask(outline.small(self._renderer.render(upright, camera)))
                if mask.sum() <= 20:
                    return None
                sizes.append(outline.box(mask))
        return max(height for height, _ in sizes), max(width for _, width in sizes)


def _gap(reply: Any) -> float | None:
    """By how much the penalty of the first version is larger."""
    try:
        marks: Any = json.loads(reply.output_text) if reply is not None else None
        return float(marks["penalty_1"]) - float(marks["penalty_2"])
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def _notes(remarks: Sequence[Remark], kept: bool) -> str:
    """The remarks for the next request. They call the versions Model 1 and 2, so say which one is current."""
    other = "the version before it" if kept else "a rewrite the judge rejected"
    lines = []
    for remark in remarks:
        said = remark.text.strip()
        if said:
            current = 1 if remark.old_first != kept else 2
            lines.append(
                f"- from {remark.angle}: Model {current} is the current module, "
                f"Model {3 - current} is {other}. {said[:900]}"
            )
    return text("judge_notes").format(notes="\n".join(lines)) if lines else ""
