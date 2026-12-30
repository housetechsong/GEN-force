"""The whole way from a photo to a finished module.

    read the visible text -> first version -> small steps (lines) -> strong edits -> last checks -> lean -> last passes

When the strongest model is out of order, the standby schedule takes the place of the small steps and strong edits.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from . import last_checks, leaning, lines, passes, reading, silhouette, standby, strong
from . import settings as s
from .calls import TRY_LATER, Call, Content, Models
from .checks.facing import follows_camera, without_hooks
from .fallback import plain_shape
from .job import Job
from .prompts import text, words
from .rater import RaterFailed
from .renderer import RendersGivenUp, Service
from .schedule import NO_PLAN, Worker
from .versions import Version, is_stretched


def make(photo: bytes, models: Models, renders: Service) -> str:
    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="maker") as pool:
        job = Job(photo, models, renders, pool)
        try:
            source = _finished_version(job)
        except RendersGivenUp:
            best = _best_so_far(job)
            if best is None:
                raise
            return best
        except TRY_LATER:
            raise
        except RaterFailed as failed:
            best = _best_so_far(job) if s.KEEP_FINISHED and failed.every_time else None
            if best is None:
                raise
            return best
        except Exception:
            return _best_so_far(job) or plain_shape(photo)
        return _improved_at_the_end(job, source)


def _improved_at_the_end(job: Job, source: str) -> str:
    """The finished source with its lean and the last passes, or as far as it got when one of them breaks."""
    for step in (_leaned, passes.best_version):
        try:
            source = step(job, source)
        except TRY_LATER:
            raise
        except Exception as error:
            by_chance = isinstance(error, RaterFailed) and not error.every_time or isinstance(error, MemoryError)
            if by_chance or not s.KEEP_FINISHED:
                raise
    return source


def _best_so_far(job: Job) -> str | None:
    best = job.best
    if not best or is_stretched(best):
        return None
    return without_hooks(best) if follows_camera(best) else best


def _finished_version(job: Job) -> str:
    job.workshop.organic, job.workshop.visible_text = reading.read(job)
    first = _first_version(job)
    if first is None:
        return plain_shape(job.photo.data)
    job.best = first.source
    if job.plan is NO_PLAN:
        best = standby.improve(job, first)
    else:
        best = strong.improve(job, lines.improve(job, first))
    return last_checks.deliverable(job, best, first)


def _first_version(job: Job) -> Version | None:
    desk = job.desk
    call = _draft(job, s.ID_DRAFT, (s.CAREFUL, "high"), text("nudge_underside").strip())
    call.alone = call.model == s.FINISHER
    version = job.workshop.build(call)
    if version is None and desk.finisher_losses:
        desk.finisher_losses = 0
        job.plan = NO_PLAN
        version = job.workshop.build(_draft(job, s.ID_DRAFT, (s.SOL, "high")))
    shorter = text("draft_guard")
    if version is None:
        version = job.workshop.build(_draft(job, s.ID_DRAFT_AGAIN, (s.SOL, "high"), shorter))
    if version is None:
        version = job.workshop.build(_draft(job, s.ID_DRAFT_AGAIN + 5, (s.SOL, "xhigh"), shorter))
    return version


def _draft(job: Job, number: int, worker: Worker, hint: str = "") -> Call:
    extra: Content = [words(hint)] if hint else []
    return job.workshop.request(number, worker, extra)


def _leaned(job: Job, source: str) -> str:
    """The source with its final lean."""
    leaned = leaning.like_camera(job, source)
    if leaned is not None:
        return leaned
    source = silhouette.with_middle_rule(source, job.photo.data, lambda it: job.renderer.render(it, s.RISING))
    picked = leaning.best_by_question(job, source)
    return picked if job.photo.from_above else leaning.best_by_likeness(job, source, picked)
