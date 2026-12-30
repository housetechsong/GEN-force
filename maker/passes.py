"""The last passes: many short edits by cheap models, all from the finished version. The rater chooses between them."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from witness_client import RenderRejected

from . import budget, choosing, module, pictures, short_edits
from . import settings as s
from .calls import Call
from .checks import speed
from .checks.syntax import fix_module
from .choosing import Shown
from .job import Job
from .rater import AT_ONCE, Views
from .schedule import Step
from .versions import Version, is_stretched, newly_follows


def best_version(job: Job, source: str) -> str:
    """The source, or a version of it that the rater finds clearly better."""
    views = _show(job, source)
    if views is None:
        return source
    versions = [(source, views), *_new_versions(job, source, _affordable_passes(job, views))]

    def is_sound(other: str) -> bool:
        parts = _taken_apart(job, other)
        return parts is not None and speed.is_fast(parts[0])

    def may_go_on(extra: float = 0.0) -> bool:
        return not job.renderer.short_of(s.ROOM_CHOICE) and job.rater.ratings_left(views, extra) >= s.RATINGS_LAST

    with AT_ONCE:
        best = choosing.best(versions, job.rater, lambda other: _show(job, other), is_sound, may_go_on)
        if s.SIDE_TURN:
            best = choosing.turned(best, job.rater, lambda other: _show(job, other), lambda: may_go_on(s.SIDE_WORK))
    return source if is_stretched(best) and not is_stretched(source) else best


def _show(job: Job, source: str) -> Views | None:
    """The four front views in half size, None when nothing can be shown."""
    try:
        front = job.renderer.render(source, s.FRONT_HALF)
    except RenderRejected:
        return None
    return None if pictures.is_blank(front) else pictures.four_views(front)


def _taken_apart(job: Job, source: str) -> tuple[str, str] | None:
    return module.taken_apart(source, library=not job.workshop.organic)


def _affordable_passes(job: Job, views: Views) -> Sequence[Step]:
    """As many passes as the rater can still compare: a glance at each, and two more looks at the best ones."""
    room = job.rater.ratings_left(views) - s.RATINGS_LAST
    passes = job.plan.passes
    counts = range(len(passes), 0, -1)
    return passes[: next((count for count in counts if count + 2 * min(count, s.GLANCE_KEPT) <= room), 0)]


def _new_versions(job: Job, source: str, passes: Sequence[Step]) -> list[Shown]:
    parts = _taken_apart(job, source) if passes and not job.renderer.short_of(s.ROOM_PASSES) else None
    if parts is None:
        return []
    code, job.workshop.wrapper = parts
    base = job.workshop.render(code, source)
    if not isinstance(base, Version):
        return []
    waiting, made = list(enumerate(passes)), []
    while waiting and not job.renderer.short_of(s.ROOM_PASSES):
        calls = _batch(job, base, waiting)
        if not calls:
            break
        waiting = waiting[len(calls) :]
        for reply in job.desk.send(calls):
            tries = _codes(base.code, reply.output_text) if reply is not None else ()
            version = next((shown for code in tries if (shown := _shown_version(job, base, code))), None)
            if version is not None:
                made.append(version)
    return made


def _batch(job: Job, base: Version, waiting: Sequence[tuple[int, Step]]) -> list[Call]:
    """The next requests, as many as fit together."""
    calls: list[Call] = []
    for number, step in waiting:
        assert step.worker
        call = job.workshop.rewrite(
            s.ID_PASS + number, step.worker, base, step.reply, extra=step.nudge(job.photo.slanted), close=step.close
        )
        call.cap = call.held = s.OUTPUT_PASS[call.model]
        call.limit, call.alone = budget.USABLE_HARD, True
        if not job.desk.fits_in_full(call, [other.full_cost for other in calls]):
            break
        calls.append(call)
    return calls


def _codes(code: str, reply: str) -> Iterator[str]:
    """The code with all edits of the reply, then without one of them, the largest first: often only one is wrong."""
    edits = short_edits.replacements(code, reply)
    largest = sorted(range(len(edits)), key=lambda at: -sum(map(len, edits[at].lines)))
    tries = [-1, *largest] if len(edits) > 1 else [-1] * len(edits)
    for without in tries[: s.PASS_TRIES]:
        yield short_edits.applied(code, edits, without)


def _shown_version(job: Job, base: Version, code: str) -> Shown | None:
    if not module.EXPORT.search(code):
        return None
    code = fix_module(code)
    if code == base.code or is_stretched(code) or newly_follows(code, base) or job.renderer.short_of(s.ROOM_CHOICE):
        return None
    source = job.workshop.complete(code)
    views = _show(job, source)
    return (source, views) if views is not None else None
