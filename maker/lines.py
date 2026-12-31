"""The first steps: one or two lines of small edits, each going on from the first version. The better line goes on."""

from __future__ import annotations

import json

from . import passes, pictures, prompts, strong
from . import settings as s
from .calls import Call
from .job import Job
from .prompts import text, words
from .schedule import FIRST_LINE_STEP, Line, Step
from .versions import Version


def improve(job: Job, first: Version) -> Version:
    job.judge.worker = s.JUDGE_QUICK
    face_on(job, first)
    waits_to_stand = job.judge.waits_to_stand
    kept = job.judge.line_costs() if len(job.plan.lines) > 1 else ()
    ends: list[tuple[Version, str, bool]] = []  # with the notes, and whether the object still has to stand
    for line in job.plan.lines:
        if ends and not strong.fits_later(job, line.steps[0], first, kept):
            break
        job.judge.waits_to_stand = waits_to_stand
        job.judge.notes = review(job, first, line.number)
        end = _follow(job, line, first, kept)
        ends.append((end, job.judge.notes, job.judge.waits_to_stand))
        job.best = ends[0][0].source
    moved = [end for end in ends if end[0] is not first] or ends[:1]
    chosen = moved[0]
    if len(moved) > 1 and job.judge.prefers_second(moved[0][0], moved[1][0]):
        chosen = moved[1]
    version, job.judge.notes, job.judge.waits_to_stand = chosen
    job.best = version.source
    return version


def _follow(job: Job, line: Line, version: Version, kept: tuple[float, ...]) -> Version:
    for index, step in enumerate(line.steps, FIRST_LINE_STEP):
        if job.renderer.short_of(s.ROOM_STEPS):
            break
        if line.number and not strong.fits_later(job, step, version, kept):
            break
        call = job.fitting_rewrite(version, step, index, s.ID_STEP * (index + 1) + 10 * line.number, kept)
        new = job.workshop.build(call, version) if call else None
        version = job.better(version, new, step, index, line.number)
        if s.EARLY_PASSES and index == FIRST_LINE_STEP and len(job.plan.lines) == 1:
            version = _with_early_pass(job, line.steps[-1], version)
    return version


def _with_early_pass(job: Job, following: Step, version: Version) -> Version:
    """The version, or a short edit of it that is clearly better, as far as the credits for the steps after it allow."""

    def leaves_enough(costs: tuple[float, ...]) -> bool:
        return strong.fits_later(job, following, version, (), costs)

    return passes.early_version(job, version, leaves_enough)


def face_on(job: Job, first: Version) -> None:
    """From now on a thin flat object that the photo shows face-on is built standing."""
    if job.judge.should_face_on(first):
        job.workshop.face_on = job.judge.waits_to_stand = True


def review(job: Job, version: Version, line: int = 0) -> str:
    """What is wrong with the first version, as notes for the next request."""
    content = [
        words("TARGET:"),
        job.photo.target,
        *job.photo.closeup,
        words("CANDIDATE FRONT VIEWS:"),
        pictures.part(pictures.small_sheet(list(version.views))),
        words("CANDIDATE GRID:"),
        pictures.part(version.around),
        words(text("review")),
    ]
    number, system = s.ID_REVIEW + line, text("review_system")
    reply = job.desk.send_one(
        Call(number, s.SOL, "medium", system, content, s.OUTPUT_REVIEW, prompts.REVIEW)
    )
    try:
        answer = json.loads(reply.output_text) if reply is not None else None
        strengths, faults = ([str(item) for item in answer[name]] for name in ("strengths", "weaknesses"))
    except (ValueError, TypeError, KeyError, AttributeError):
        return ""
    lines = [f"- {fault.strip()[:300]}" for fault in faults[:6] if fault.strip()]
    return text("review_notes").format(notes="\n".join(lines)) if lines else ""
