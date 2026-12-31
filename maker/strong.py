"""The edits by the strongest model, and how much of the credits the steps before must leave for them."""

from __future__ import annotations

from . import budget, module
from . import settings as s
from .calls import TRY_LATER, Call
from .job import Job
from .schedule import FIRST_STRONG_STEP, Step
from .versions import Version, newly_follows

TOLD_TOKENS = "under {:,} tokens"  # in the nudge "most_visible_first"


def improve(job: Job, version: Version) -> Version:
    """Tries the plan's strong edits one after another. Most of them are only tried until one has succeeded."""
    job.judge.worker = s.JUDGE_CAREFUL
    succeeded = False
    for at, step in enumerate(job.plan.strong):
        if job.renderer.short_of(s.ROOM_STEPS) or (succeeded and step.only_first):
            break
        if at == 0:
            version = _leaned_like_photo(job, version, step)
        call = _fitting_edit(job, version, step, at)
        new = job.workshop.build(call, version) if call else None
        if new is None:
            continue
        succeeded = True
        if newly_follows(new.code, version):
            continue
        assert step.worker
        number = s.ID_COMPARE + 10 * (FIRST_STRONG_STEP + at + 1)
        if step.worker[0] == s.SOL:
            kept = job.judge.keeps(version, new, number, step.angles, strong=True)
        else:
            kept = job.judge.keeps_strong(version, new, number, step.angles, step.least)
        if kept:
            version = new
            job.best = version.source
    return version


def _leaned_like_photo(job: Job, version: Version, step: Step) -> Version:
    """For photos from above: the same version, leaning as in the photo from now on, which makes pictures comparable."""
    if not job.photo.from_above or job.judge.waits_to_stand or job.renderer.short_of(s.ROOM_LEAN):
        return version
    assert step.worker
    edit = job.workshop.rewrite(0, step.worker, version, step.reply, extra=job.notes_for(step))
    job.camera.kept = (
        edit.estimate(s.CAMERA_KEEPS_ROOM),
        *job.judge.costs(step.angles, s.OUTPUT_ASK_LATE),
        *_next_edits(job, version, 0, s.CAMERA_KEEPS_SECOND),
        *_passes(job, version),
    )
    try:
        lean = job.camera.lean_like_photo(version.source.replace(module.TILT, "", 1))
        if not lean:
            return version
        wrapper = module.WRAPPER_FINAL.replace(module.TILT, f"  root.rotation.x = {lean} * Math.PI / 180;\n", 1)
        leaned = job.workshop.render(version.code, job.workshop.complete(version.code, wrapper))
    except TRY_LATER:
        raise
    except Exception:
        return version
    finally:
        job.camera.kept = ()
    if not isinstance(leaned, Version):
        return version
    leaned.parent, leaned.unfinished = version.parent, version.unfinished
    job.workshop.wrapper, job.best, job.camera.lean = wrapper, leaned.source, lean
    return leaned


def _fitting_edit(job: Job, version: Version, step: Step, at: int) -> Call | None:
    """The request, with as much output as the credits allow and, if possible, room for the next strong edit."""
    passes = _passes(job, version)
    call = None
    for output, close in job.plan.attempts:
        close = close and step.close
        ahead = _next_edits(job, version, at, output)
        call = _edit_within(job, version, step, at, (*passes, *ahead), followed=bool(ahead), close=close)
        if not (ahead or close) or (call and step.worker and call.effort == step.worker[1]):
            break
    return call


def _edit_within(
    job: Job, version: Version, step: Step, at: int, others: tuple[float, ...], followed: bool, close: bool
) -> Call | None:
    number = s.ID_STEP * (FIRST_STRONG_STEP + at + 1)
    held = (*_after(job, step.angles), *others)
    for worker in (step.worker, None if close else step.fallback):
        if worker is None:
            continue
        call = job.workshop.rewrite(number, worker, version, step.reply, extra=job.notes_for(step), close=close)
        most, least = _room(worker, version)
        if at and not step.only_first and worker[1] == "high":
            least = min(least, s.STRONG_NEED_LATER)
        if followed:
            most = min(most, s.STRONG_FIRST_MOST)
        call.limit = budget.USABLE_HARD
        for cap in range(most, least - 1, -500):
            call.cap = call.held = cap
            if job.desk.fits_in_full(call, held):
                call.after = job.judge.costs(step.angles, s.OUTPUT_ASK_LATE)
                _tell_room(call, s.STRONG_TEXT_FIRST if followed else s.STRONG_TEXT)
                return call
    return None


def _room(worker: tuple[str, str], version: Version) -> tuple[int, int]:
    """The largest and the smallest output cap that are worth trying."""
    model, effort = worker
    if model == s.SOL:
        return s.STRONG_ROOM_SOL
    most, least = s.STRONG_ROOM[effort]
    return most, min(least, int(len(version.code) / s.CHARS_PER_TOKEN_OF_CODE) + s.STRONG_THINKING)


def _tell_room(call: Call, most: int) -> None:
    """Corrects the length that the request allows for the reply."""
    if call.model == s.SOL:
        return
    room = min(most, (call.cap - s.STRONG_TEXT_THINKING[call.effort]) // 500 * 500)
    *before, last = call.content
    told = last["text"].replace(TOLD_TOKENS.format(s.STRONG_TEXT), TOLD_TOKENS.format(room))
    call.content = [*before, {**last, "text": told}]


# ---- what the steps before must leave ----


def fits_later(
    job: Job, step: Step, version: Version, kept: tuple[float, ...], before: tuple[float, ...] = ()
) -> bool:
    """Whether the first strong edit and what follows it still fit after this step. `kept` is what the choice between
    two lines needs, `before` are costs that come before the step."""
    if s.FINISHER in job.desk.lost:
        return True
    edit = job.plan.strong[0]
    assert step.worker and edit.worker
    now, later = (
        job.workshop.rewrite(0, one.worker, version, one.reply, extra=job.notes_for(one))
        for one in (step, edit)
        if one.worker
    )
    choice = job.judge.question(0, b"", b"", s.LINE_ANGLES[0], s.OUTPUT_ASK, s.JUDGE_QUICK)
    costs = [
        *before,
        now.estimate(s.STEP_OUTPUT),
        *job.judge.costs(step.angles, s.OUTPUT_ASK_LATE),
        *(choice.estimate(s.RATED_OUTPUT),) * len(kept),
        later.estimate(s.STRONG_NEED),
        *_next_edits(job, version, 0, s.STRONG_NEED_LATER),
        *_passes(job, version),
        *_after(job, edit.angles),
    ]
    return job.desk.budget.allows(costs, limit=budget.USABLE_HARD)


def _next_edits(job: Job, version: Version, at: int, output: int) -> tuple[float, ...]:
    """Costs of the strong edits after this one that are tried in any case, each with this much output."""
    costs: list[float] = []
    for step in job.plan.strong[at + 1 :]:
        if output and step.worker and not step.only_first and not step.spare:
            call = job.workshop.rewrite(0, step.worker, version, step.reply, extra=job.notes_for(step))
            grown = budget.cost(call.model, s.STRONG_GROWN, 0)
            costs += [call.estimate(output) + grown, *job.judge.costs(step.angles, s.OUTPUT_ASK_LATE)]
    return tuple(costs)


def _passes(job: Job, version: Version) -> tuple[float, ...]:
    """Costs of the last passes that must stay possible."""
    slanted = job.photo.slanted
    return tuple(
        job.workshop.rewrite(0, step.worker, version, step.reply, extra=step.nudge(slanted)).estimate(
            s.OUTPUT_PASS[step.worker[0]]
        )
        for step in job.plan.passes[: job.plan.kept_passes]
        if step.worker
    )


def _after(job: Job, angles: int) -> tuple[float, ...]:
    """Costs that follow a strong edit: the questions about it and the one about the camera, and input that was larger
    than expected before."""
    camera = () if job.camera.asked else (job.camera.question().planned_cost,)
    unseen = budget.cost(s.FINISHER, job.desk.unseen_input, 0)
    return (*job.judge.costs(angles, s.OUTPUT_ASK_LATE), *camera, unseen)
