"""Many short edits by cheap models, all from the same version. The rater chooses between them.

The last passes start from the finished version, the early ones from the version after the first small step.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from typing import Any

from witness_client import RenderRejected

from . import budget, choosing, module, pictures, short_edits
from . import settings as s
from .calls import Call
from .checks import speed
from .checks.syntax import fix_module
from .choosing import Shown
from .job import Job
from .rater import AT_ONCE, Views
from .schedule import EARLY, Step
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


def early_version(job: Job, version: Version, leaves_enough: Callable[[tuple[float, ...]], bool]) -> Version:
    """The version, or a short edit of it that the rater finds clearly better."""
    if job.judge.waits_to_stand or job.renderer.short_of(s.ROOM_EARLY):
        return version
    views = _show(job, version.source)
    calls = _early_calls(job, version, leaves_enough) if views is not None else []
    if views is None or not calls:
        return version
    codes = {version.source: version.code}
    versions = [(version.source, views)]
    for reply in job.desk.send(calls):
        made = _first_shown(job, version, reply, s.ROOM_EARLY)
        if made is not None:
            code, shown = made
            codes[shown[0]] = code
            versions.append(shown)
    with AT_ONCE, job.rater.not_counted():
        source, _ = choosing.best_version(versions, job.rater, lambda other: speed.is_fast(codes[other]))
    better = job.workshop.render(codes[source], source) if source != version.source else version
    if not isinstance(better, Version) or better is version:
        return version
    better.parent = version
    return better


def _early_calls(job: Job, version: Version, leaves_enough: Callable[[tuple[float, ...]], bool]) -> list[Call]:
    calls = _batch(job, version, list(enumerate(EARLY)), s.ID_EARLY_PASS)
    for call in calls:
        call.kind = ""  # their length says nothing about the steps after them
    while calls and not leaves_enough(tuple(call.full_cost for call in calls)):
        calls.pop()
    return calls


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
            version = _first_shown(job, base, reply, s.ROOM_CHOICE)
            if version is not None:
                made.append(version[1])
    return made


def _batch(
    job: Job, base: Version, waiting: Sequence[tuple[int, Step]], first_id: int = s.ID_PASS
) -> list[Call]:
    """The next requests, as many as fit together."""
    calls: list[Call] = []
    for number, step in waiting:
        assert step.worker
        call = job.workshop.rewrite(
            first_id + number, step.worker, base, step.reply, extra=step.nudge(job.photo.slanted), close=step.close
        )
        call.cap = call.held = s.OUTPUT_PASS[call.model]
        call.limit, call.alone = budget.USABLE_HARD, True
        if not job.desk.fits_in_full(call, [other.full_cost for other in calls]):
            break
        calls.append(call)
    return calls


def _first_shown(job: Job, base: Version, reply: Any, room: int) -> tuple[str, Shown] | None:
    """The first code that works out of a reply, and how it looks."""
    for code in _codes(base.code, reply.output_text) if reply is not None else ():
        made = _shown_version(job, base, code, room)
        if made is not None:
            return made
    return None


def _codes(code: str, reply: str) -> Iterator[str]:
    """The code with all edits of the reply, then without one of them, the largest first: often only one is wrong."""
    edits = short_edits.replacements(code, reply)
    largest = sorted(range(len(edits)), key=lambda at: -sum(map(len, edits[at].lines)))
    tries = [-1, *largest] if len(edits) > 1 else [-1] * len(edits)
    for without in tries[: s.PASS_TRIES]:
        yield short_edits.applied(code, edits, without)


def _shown_version(job: Job, base: Version, code: str, room: int) -> tuple[str, Shown] | None:
    if not module.EXPORT.search(code):
        return None
    code = fix_module(code)
    if code == base.code or is_stretched(code) or newly_follows(code, base) or job.renderer.short_of(room):
        return None
    source = job.workshop.complete(code)
    views = _show(job, source)
    return (code, (source, views)) if views is not None else None
