"""Writes the requests for code and turns the replies into versions that the validator accepts."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from typing import Any

from witness_client import RenderRejected

from . import budget, edits, module, pictures, prompts, rescue
from . import settings as s
from .calls import SERVICE_DOWN, Call, Content, Desk
from .checks.facing import follows_camera
from .checks.syntax import fix_module
from .photo import Photo
from .prompts import text, words
from .renderer import Renderer, rejection
from .schedule import Worker
from .versions import Version, newly_follows

CLOSEUPS = (
    "Current module, in order: 30 degrees left, 30 degrees right, from slightly below, from above; "
    "then the second-stage grid."
)
PAINTED = (
    " These four close-ups are drawn on the photo's own background colour so that tones and pale parts compare "
    "directly with the photo; the judge's first stage shows the same views on white."
)
PAIRED = (
    " In each of the four close-ups the target photo, cropped to the object, is on the left and the module from that "
    "camera is on the right at the same size, so compare them part by part."
)
NOTHING_VISIBLE = rejection(
    "EMPTY_RENDER: the module runs, but nothing of the object is visible from any camera. A size, position or "
    "vertex is usually NaN or infinite (a division by zero, the root of a negative number, an undefined field), "
    "or the object is scaled to zero. Find that place and fix it."
).detail_json


class Workshop:
    def __init__(self, photo: Photo, desk: Desk, renderer: Renderer) -> None:
        self.photo, self.desk, self.renderer = photo, desk, renderer
        self.organic = False  # the library's parts do not help with a soft or grown object
        self.face_on = False  # a flat object must stand and show its broad side
        self.visible_text = ""  # what is written on the object, as an addition to the instructions
        self.wrapper = module.WRAPPER
        self.edit_shares: list[float] = []  # length of the edits so far, compared with the module
        self._camera_repairs = 0

    def complete(self, code: str, wrapper: str | None = None) -> str:
        return module.complete(code, wrapper or self.wrapper, library=not self.organic)

    # ---- requests ----

    def instructions(self, reply: str = "module") -> str:
        return prompts.builder(
            reply,
            slanted=self.photo.slanted,
            face_on=self.face_on,
            library=not self.organic,
            visible_text=self.visible_text,
        )

    def request(self, number: int, worker: Worker, extra: Content, reply: str = "module") -> Call:
        """A request for code. `reply` is module, edits or lines."""
        model, effort = worker
        cap = s.OUTPUT_BY_EFFORT.get(effort, s.OUTPUT_USUAL)
        if model == s.CAREFUL:
            if effort == "high":
                cap = s.OUTPUT_CAREFUL
            if s.FINISHER not in self.desk.lost:  # it costs the same and does better
                model = s.FINISHER
                if effort == "high" and number < s.ID_DRAFT_AGAIN:
                    cap = s.OUTPUT_FINISHER
        content = [words(text("target")), self.photo.target, *self.photo.closeup, *extra]
        return Call(number, model, effort, self.instructions(reply), content, cap)

    def rewrite(
        self,
        number: int,
        worker: Worker,
        version: Version,
        reply: str = "full",
        *,
        focus: str = "",
        extra: str = "",
        close: bool = False,
    ) -> Call:
        """A request to improve a version. `reply` is full, edits or lines, `extra` says what to look at, `close` adds
        the photo in four enlarged quarters."""
        numbered, edit = reply == "lines", reply != "full"
        shown, paired = self.photo.beside(list(version.painted or version.views))
        title = CLOSEUPS + (PAINTED if version.painted else "") + (PAIRED if paired else "")
        near = self.photo.quarters if close else []
        if near:
            extra += text("quarters_focus")
        if focus == "materials" and self.photo.hard_to_outline:
            focus = "materials_plain_photo"
        order = prompts.rewrite(
            reply,
            (text(f"focus_{focus}") if focus else "") + extra,
            edits.numbered(version.code) if numbered else version.code,
        )
        pages = [*near, words(title), *map(pictures.part, shown), pictures.part(version.around), words(order)]
        call = self.request(number, worker, pages, reply if edit else "module")
        call.kind, call.numbered = "edit" if edit else "whole", numbered
        model, effort = worker
        size = len(version.code) / s.CHARS_PER_TOKEN_OF_CODE
        if model == s.CAREFUL and effort == "high" and not edit:
            call.cap = s.OUTPUT_CAREFUL_REWRITE
        if call.model == s.FINISHER and effort in ("low", "medium", "high"):
            call.cap = _finisher_cap(number, edit, size)
        if model == s.SOL and effort != "max":
            call.cap = self.desk.capped(call.kind, call.cap)
        call.held = held_output(model, effort, edit, size, call.cap)
        return call

    # ---- versions ----

    def build(self, call: Call, parent: Version | None = None) -> Version | None:
        """Sends the request, renders the module of its reply and has it repaired once when something is wrong."""
        reply = self.desk.send_one(call)
        if reply is None:
            return None
        if parent is not None and call.kind == "edit":
            apply = edits.by_lines if call.numbered else edits.by_search
            result = apply(parent.code, reply.output_text)
            code = _usable(result)
            if code is not None:
                usual = max(1.0, len(parent.code) / s.CHARS_PER_TOKEN_OF_CODE)
                self.edit_shares.append(1.0 if result.whole else _visible_output(reply) / usual)
        else:
            code = module.find_module(reply.output_text)
        if code is None:
            return None
        code = fix_module(code)
        made = self.render(code)
        if isinstance(made, Version):
            made.unfinished = call.id in self.desk.cut_off
            made = self._facing_repaired(call, made, parent)
        else:
            made = self._repaired(call, code, made, parent, reply.output_text)
        if made is not None:
            made.parent = parent
        return made

    def render(self, code: str, source: str | None = None) -> Version | str:
        """The version with its pictures, or the validator's errors."""
        source = source or self.complete(code)
        try:
            front = self.renderer.render(source, s.FRONT)
            if pictures.is_blank(front):
                return NOTHING_VISIBLE
            views = pictures.close_views(front)
            around = pictures.jpeg(pictures.load(self.renderer.render(source, s.AROUND)))
        except RenderRejected as refused:
            return refused.detail_json
        painted: list[bytes] = []
        if self.photo.background and not self.renderer.short_of(s.ROOM_PAINTED):
            try:
                on_colour = self.renderer.render(source, replace(s.FRONT, bg_color=self.photo.background))
                painted = pictures.close_views(front, on_colour)
            except Exception:
                painted = []
        return Version(code, source, views, painted, around, pictures.four_views(front))

    # ---- repairs ----

    def _facing_repaired(self, call: Call, made: Version, parent: Version | None) -> Version:
        """The version, or a repaired one when its object follows the camera."""
        if self._camera_repairs >= s.CAMERA_REPAIRS or not newly_follows(made.code, parent):
            return made
        self._camera_repairs += 1
        order = text("repair_follows_camera").format(source=made.code)
        repair = self.request(call.id + s.ID_FOLLOWS_CAMERA, (s.SOL, "high"), [words(order)], "edits")
        code = self._repair(call, repair, made.code)
        if code is None or follows_camera(code):
            return made
        fixed = self.render(code)
        return fixed if isinstance(fixed, Version) else made

    def _repaired(self, call: Call, code: str, errors: str, parent: Version | None, reply: str) -> Version | None:
        if call.numbered and parent is not None and not self.renderer.short_of(s.ROOM_STEPS):
            made = self._rescued(parent.code, reply, errors)
            if made is not None:
                made.unfinished = call.id in self.desk.cut_off
                return made
        number, vertices = call.id + s.ID_REPAIR, module.too_many_vertices(errors)
        if vertices:
            order = prompts.repair_vertices(vertices, s.VERTEX_LIMIT, s.VERTEX_GOAL, code)
            repair = self.request(number, (s.SOL, "high"), [words(order)], "edits")
        else:
            shown = errors if self.organic else module.own_line_numbers(errors)
            order = text("repair").format(errors=shown, source=code)
            repair = self.request(number, (s.SOL, call.effort), [words(order)])
        fixed = self._repair(call, repair, code, by_edits=bool(vertices))
        made_again = self.render(fixed) if fixed is not None else None
        return made_again if isinstance(made_again, Version) else None

    def _repair(self, call: Call, repair: Call, code: str, by_edits: bool = True) -> str | None:
        """The code after the repair, None when there is no room for it or no usable reply."""
        if self.renderer.short_of(s.ROOM_STEPS):
            return None
        size = len(code) / s.CHARS_PER_TOKEN_OF_CODE
        repair.held = held_output(repair.model, repair.effort, by_edits, size, repair.cap)
        if not self.desk.fits(repair, call.after):
            return None
        reply = self.desk.send_one(repair)
        if reply is None:
            return None
        if by_edits:
            fixed = _usable(edits.by_search(code, reply.output_text))
        else:
            fixed = module.find_module(reply.output_text)
        return fix_module(fixed) if fixed is not None else None

    def _rescued(self, base: str, reply: str, errors: str) -> Version | None:
        """A version with only those line edits of the reply that work."""

        def edited(keep: Collection[int]) -> str:
            return fix_module(edits.by_lines(base, reply, only=set(keep)).code or "")

        def errors_with(keep: Collection[int]) -> str:
            code = edited(keep)
            if not module.EXPORT.search(code):
                return "none"
            try:
                self.renderer.render(self.complete(code), s.FRONT)
                return ""
            except RenderRejected as refused:
                return refused.detail_json

        try:
            sound = rescue.sound_edits(
                base,
                reply,
                errors,
                lambda keep: self.complete(edited(keep)),
                errors_with,
                lambda: not self.renderer.short_of(s.ROOM_STEPS),
            )
            made = self.render(edited(sound)) if sound else None
            return made if isinstance(made, Version) else None
        except SERVICE_DOWN:
            raise
        except Exception:
            return None


def held_output(model: str, effort: str, edit: bool, size: float, cap: int) -> int:
    """How many output tokens to set aside for improving a module of this many tokens."""
    usual = budget.expected_output(model, cap)
    if model != s.SOL or effort not in s.HELD_REWRITE:
        return usual
    return min(usual, s.HELD_EDIT[effort] if edit else int(size) + s.HELD_REWRITE[effort])


def _finisher_cap(number: int, edit: bool, size: float) -> int:
    if not edit and number % s.ID_REPAIR // s.ID_STEP == 1:  # the first step rebuilds the most
        return s.OUTPUT_FINISHER
    growth, least = s.FINISHER_EDIT if edit else s.FINISHER_REWRITE
    return min(s.OUTPUT_FINISHER, max(least, int(size * growth) + s.FINISHER_THINKING))


def _usable(result: edits.Edited) -> str | None:
    return result.code if result.code is not None and module.EXPORT.search(result.code) else None


def _visible_output(reply: Any) -> int:
    """The output tokens of a reply without its hidden thinking."""
    if reply.usage is None:
        return 0
    details = getattr(reply.usage, "output_tokens_details", None)
    thinking = (getattr(details, "reasoning_tokens", None) or 0) if details is not None else 0
    return max(0, int(getattr(reply.usage, "output_tokens", None) or 0) - int(thinking))
