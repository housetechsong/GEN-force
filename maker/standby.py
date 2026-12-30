"""The schedule for a photo whose first version FINISHER could not write: one version, improved step by step."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from . import budget, lines
from . import settings as s
from .calls import Call
from .job import Job
from .schedule import SAVINGS, STANDBY, Step
from .versions import Version
from .workshop import held_output


def improve(job: Job, version: Version) -> Version:
    lines.face_on(job, version)
    job.judge.notes = lines.review(job, version)
    for index in range(len(STANDBY)):
        if job.renderer.short_of(s.ROOM_STEPS) or job.judge.last_credits:
            break
        step = affordable(job, index, version) if index else STANDBY[0]
        version = job.better(version, _new_version(job, version, step, index), step, index)
        job.best = version.source
    return version


def _new_version(job: Job, version: Version, step: Step, index: int) -> Version | None:
    call = job.fitting_rewrite(version, step, index, s.ID_STEP * (index + 1))
    if call is None:
        return None
    if index == s.LAST_STRONG_STEP and step.reply == "edits":
        call = _strong_instead(job, version, step, call)
    new = job.workshop.build(call, version)
    job.judge.last_credits = call.uses_last_credits and new is not None
    if new is None and call.effort == "max" and call.id in job.desk.cut_off and step.fallback:
        extra = job.notes_for(step, index)
        again = job.workshop.rewrite(call.id + s.ID_RESEND, step.fallback, version, focus=step.focus, extra=extra)
        if job.desk.fits(again, call.after):
            again.after = call.after
            new = job.workshop.build(again, version)
    return new


def _strong_instead(job: Job, version: Version, step: Step, call: Call) -> Call:
    """The same request to a stronger model, when the last credits allow it. No other step follows then."""
    extra = job.notes_for(step, s.LAST_STRONG_STEP)
    strong = job.workshop.rewrite(call.id, (s.CAREFUL, "high"), version, step.reply, focus=step.focus, extra=extra)
    if strong.model != s.FINISHER:
        strong.cap = s.LAST_STRONG_OUTPUT
    strong.held, strong.limit, strong.after = strong.cap, budget.USABLE_LAST, call.after
    questions = (
        job.judge.question(0, b"", b"", angle, s.LAST_STRONG_ASK, s.JUDGE_CAREFUL)
        for angle in s.JUDGE_ANGLES[: step.angles]
    )
    costs = [strong.careful_cost, *(question.careful_cost for question in questions)]
    return strong if job.desk.fits_last(costs) else call


# ---- making the schedule fit the credits ----


def affordable(job: Job, index: int, version: Version) -> Step:
    """The next step, made cheaper when it and the steps after it would not fit the credits."""
    steps = list(STANDBY[index:])
    for change, number in SAVINGS:
        at = number - index
        if not 0 <= at < len(steps) or (change == "drop" and at == 0):
            continue
        if _fits(job, steps, version):
            break
        steps[at] = _cheaper(steps[at], change)
    return steps[0]


def _cheaper(step: Step, change: str) -> Step:
    if step.worker is None:
        return step
    if change == "drop":
        return replace(step, worker=None)
    if change == "xhigh" and step.worker == (s.SOL, "max"):
        return replace(step, worker=(s.SOL, "xhigh"), fallback=(s.SOL, "high"))
    if change == "high" and step.worker in ((s.SOL, "xhigh"), (s.SOL, "max")):
        return replace(step, worker=(s.SOL, "high"), fallback=None)
    return step


def _fits(job: Job, steps: Sequence[Step], version: Version) -> bool:
    """Whether all these steps fit when the module grows as usual."""
    chars = len(version.code) * (1 + (s.MODULE_GROWTH - 1) * len(steps) / 9)
    size = chars / s.CHARS_PER_TOKEN_OF_CODE
    shares = job.workshop.edit_shares
    share = min(1.0, max(s.EDIT_SHARE_LEAST, sum(shares) / len(shares))) if shares else s.EDIT_SHARE_GUESS
    text = int(len(job.workshop.instructions()) + chars + s.EDIT_TEXT_CHARS + 400)
    spent = job.desk.budget.credits
    for step in steps:
        if step.worker is None:
            continue
        model, effort = step.worker
        edit = step.reply != "full"
        cap = s.OUTPUT_BY_EFFORT.get(effort, s.OUTPUT_USUAL)
        if model == s.CAREFUL and effort == "high":
            cap = s.OUTPUT_CAREFUL if edit else s.OUTPUT_CAREFUL_REWRITE
        elif model == s.SOL and effort != "max":
            cap = job.desk.capped("edit" if edit else "whole", cap)
        judge = sum(job.judge.costs(step.angles))
        held = budget.estimate(model, text, 7, held_output(model, effort, edit, size, cap))
        if spent + held + judge > budget.USABLE or spent + budget.estimate(model, text, 7, cap) > budget.USABLE_HARD:
            return False
        thinking, other = s.STEP_TOKENS.get((model, effort), s.STEP_TOKENS[s.SOL, "xhigh"])
        writing = thinking + size * (share if edit else 1.0)
        spent += budget.price(model, "input") * (other + size) + budget.price(model, "output") * writing
        if spent + judge > budget.USABLE:
            return False
        spent += step.angles * s.STEP_QUESTION
    return True
