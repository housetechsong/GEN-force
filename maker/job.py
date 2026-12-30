"""Everything that belongs to one photo, and the step that all schedules share."""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor

from . import settings as s
from .calls import Call, Desk, Models
from .camera import Camera
from .judge import Judge
from .photo import Photo
from .prompts import text
from .rater import Rater
from .renderer import Renderer, Service
from .schedule import Plan, Step, plan_for
from .versions import Version, newly_follows
from .workshop import Workshop


class Job:
    def __init__(self, data: bytes, models: Models, renders: Service, pool: ThreadPoolExecutor) -> None:
        self.photo = Photo(data)
        self.plan: Plan = plan_for(self.photo.size)
        self.desk = Desk(models, pool)
        self.renderer = Renderer(renders)
        self.rater = Rater(data)
        self.camera = Camera(self.photo, self.desk, self.renderer)
        self.workshop = Workshop(self.photo, self.desk, self.renderer)
        self.judge = Judge(self.photo, self.desk, self.renderer, self.rater)
        self.best: str | None = None  # what to deliver when something breaks
        self.lean_chosen: int | None = None  # the lean that a model preferred at the end

    def notes_for(self, step: Step, index: int = -1) -> str:
        """What a request says about the version: the last remarks and the step's own nudges."""
        parts_first = index in s.PARTS_FIRST_STEPS and self.photo.hard_to_outline
        return self.judge.notes + (text("nudge_parts_first") if parts_first else "") + step.nudge(self.photo.slanted)

    def fitting_rewrite(
        self, version: Version, step: Step, index: int, number: int, others: Sequence[float] = ()
    ) -> Call | None:
        """The request for a step, with a cheaper model or a lower output cap when the credits get short. `others` are
        costs that must fit too, besides those of the questions about the new version."""
        if step.worker is None:
            return None
        after = (*self.judge.costs(step.angles), *others)
        extra = self.notes_for(step, index)
        call = self.workshop.rewrite(number, step.worker, version, step.reply, focus=step.focus, extra=extra)
        if step.fallback and not self.desk.fits(call, after):
            call = self.workshop.rewrite(number, step.fallback, version, step.reply, focus=step.focus, extra=extra)
        least = s.SMALLEST_EDIT
        if step.reply == "full":
            least = max(s.SMALLEST_REWRITE, int(len(version.code) / s.CHARS_PER_TOKEN_OF_CODE * 1.1) + 4000)
        while not self.desk.fits(call, after):
            if call.cap <= least or call.model == s.FINISHER:
                return None
            call.cap = max(least, call.cap - 1000)
        call.after = after
        return call

    def better(self, version: Version, new: Version | None, step: Step, index: int, line: int = 0) -> Version:
        """The new version when there is one and the judge accepts it, otherwise the old one."""
        if new is None or newly_follows(new.code, version):
            return version
        number = s.ID_COMPARE + 10 * (index + 1) + 2 * line
        return new if self.judge.keeps(version, new, number, step.angles) else version
