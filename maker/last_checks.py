"""The last checks of the best version: its proportions, speed, whether it follows the camera, the final wrapper."""

from __future__ import annotations

from collections.abc import Sequence

from witness_client import RenderRejected

from . import budget, edits, leaning, module, prompts
from . import settings as s
from .calls import SERVICE_DOWN
from .checks import speed
from .checks.facing import follows_camera, without_hooks
from .checks.stretch import stretches_whole_object
from .checks.syntax import fix_module
from .fallback import plain_shape
from .job import Job
from .prompts import text, words
from .versions import Version, is_stretched, older


def deliverable(job: Job, best: Version, first: Version) -> str:
    others = (best, first)
    winner = _without_stretch(job, best)
    allowed = next((v for v in (winner, *older(winner, others)) if not is_stretched(v.code)), None)
    if allowed is None:
        return plain_shape(job.photo.data)
    job.best = allowed.source
    with job.renderer.keeping(s.ROOM_LAST):
        winner = _standing_still(job, _fast_enough(job, allowed, others))
        job.best = winner.source
        return _finished(job, winner, others)


# ---- uneven scales ----


def _without_stretch(job: Job, winner: Version) -> Version:
    """A version that does not scale the whole object unevenly: repaired by a model, or else an older one."""
    if not stretches_whole_object(winner.code):
        return winner
    for number, name in zip(s.ID_UNSTRETCH, ("unstretch_first", "unstretch_second"), strict=True):
        call = job.workshop.rewrite(number, (s.SOL, "xhigh"), winner, extra=" " + text(name))
        call.held, call.limit = call.cap, budget.USABLE_HARD
        if not job.desk.budget.allows([call.planned_cost], keep_calls=2, limit=call.limit):
            break
        fixed = job.workshop.build(call, winner)
        if (
            fixed
            and not is_stretched(fixed.code)
            and module.uneven_scales(fixed.code) <= module.uneven_scales(winner.code)
        ):
            fixed.parent = winner.parent
            return fixed
    return next((v for v in winner.line() if v is not winner and not is_stretched(v.code)), winner)


# ---- speed ----


def _fast_enough(job: Job, winner: Version, others: Sequence[Version]) -> Version:
    """The winner, or a faster version when its loops would take too long in the validator."""
    work = speed.texture_work(winner.code)
    if work is not None and work.ms >= speed.LIMIT_MS:
        faster = _sped_up(job, winner, work)
        if faster is not None:
            return faster
    elif not speed.builds_too_long(winner.code):
        return winner
    versions = (version for version in older(winner, others) if not is_stretched(version.code))
    for _, version in zip(range(s.LIGHTER_CHECKS), versions, strict=False):
        if speed.is_fast(version.code):
            return version
    return winner


def _sped_up(job: Job, winner: Version, work: speed.Work) -> Version | None:
    order = prompts.repair_speed(work.heaviest(s.SLOW_LOOPS_SHOWN), winner.code)
    call = job.workshop.request(s.ID_SPEED, (s.SOL, "high"), [words(order)], "edits")
    call.cap = call.held = s.OUTPUT_SPEED
    call.limit = budget.USABLE_HARD
    if not job.desk.fits_in_full(call):
        return None
    reply = job.desk.send_one(call)
    code = edits.by_search(winner.code, reply.output_text).code if reply is not None else None
    if code is None or not module.EXPORT.search(code):
        return None
    code = fix_module(code)
    if is_stretched(code) or module.uneven_scales(code) > module.uneven_scales(winner.code) or not speed.is_fast(code):
        return None
    source = job.workshop.complete(code)
    try:
        job.renderer.render(source, s.FRONT)
    except RenderRejected:
        return None
    return Version(code, source, parent=winner)


# ---- the camera and the final wrapper ----


def _standing_still(job: Job, winner: Version) -> Version:
    if not follows_camera(winner.code):
        return winner
    code = without_hooks(winner.code)
    return Version(code, job.workshop.complete(code), parent=winner)


def _finished(job: Job, winner: Version, others: Sequence[Version]) -> str:
    """The winner with the final wrapper. When it is too slow, the newest older version that is not."""
    source, too_slow = _with_final_wrapper(job, winner)
    if not too_slow:
        return source
    tried = {winner.code}
    for version in older(winner, others):
        if len(tried) > s.WALK_BACK_RENDERS:
            break
        code = version.code
        if code in tried or is_stretched(code) or follows_camera(code) or not speed.is_fast(code):
            continue
        tried.add(code)
        source, too_slow = _with_final_wrapper(job, version)
        if not too_slow:
            return source
    return winner.source


def _with_final_wrapper(job: Job, version: Version) -> tuple[str, bool]:
    """The version with the wrapper that measures exactly, or as it was when the validator rejects that, and whether the
    validator ran out of time."""
    before = job.renderer.timeouts
    source = job.workshop.complete(version.code, module.WRAPPER_FINAL)
    try:
        job.renderer.render(source, s.FRONT)
        source = _leaned(job, source)
    except RenderRejected:
        source = version.source
    return source, job.renderer.timeouts > before


def _leaned(job: Job, source: str) -> str:
    try:
        leaned = leaning.best_by_outline(job.photo, source, job.renderer)
        if leaned != source:
            job.renderer.render(leaned, s.FRONT)
        return leaned
    except SERVICE_DOWN:
        raise
    except Exception:
        return source
