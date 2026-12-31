"""Which model does what in each step, and what it is told to look at.

Every photo starts with a first version by FINISHER and a review of it. Then follow, by plan:

1. lines of small steps by SOL, each line going on from the same first version; the better line goes on
2. strong edits by FINISHER, until one of them succeeds
3. passes: many short edits by cheap models, all from the same version; the rater picks the best one or none

When FINISHER is out of order for the first version, the photo follows the standby schedule instead.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from . import settings as s
from .prompts import text
from .settings import (
    ABOVE_SIZE,
    CAREFUL,
    FINISHER,
    LUNA,
    SOL,
    STRONG_NEED,
    STRONG_NEED_LATER,
    TERRA,
)

Worker = tuple[str, str]  # model and effort


@dataclass(frozen=True)
class Step:
    worker: Worker | None = None  # None skips the step
    fallback: Worker | None = None  # when the first choice does not fit the budget
    reply: str = "full"  # what comes back: a full module, edits by search text, or edits by lines
    focus: str = ""
    nudges: tuple[str, ...] = ()
    angles: int = 2  # how many views a model compares afterwards
    close: bool = False  # show the photo's quarters enlarged
    only_first: bool = False  # a strong edit that is only tried while none has succeeded
    spare: bool = False  # a strong edit for which the edits before it leave no credits
    least: float | None = None  # by how much the rater must find a strong edit better; None does not ask the rater

    def nudge(self, slanted: bool) -> str:
        return "".join(text(f"nudge_{name}") for name in self.nudges if slanted or name != "playbook")


@dataclass(frozen=True)
class Line:
    number: int
    steps: tuple[Step, ...]  # their numbers start with FIRST_LINE_STEP


@dataclass(frozen=True)
class Plan:
    lines: tuple[Line, ...]
    strong: tuple[Step, ...]
    # How a strong edit is tried: (output to keep for the next strong edit, whether `close` counts), one after another
    attempts: tuple[tuple[int, bool], ...]
    passes: tuple[Step, ...]
    kept_passes: int  # passes whose credits the steps before must leave


FIRST_LINE_STEP, FIRST_STRONG_STEP = 1, 4
NO_PLAN = Plan((), (), (), (), 0)  # while the standby schedule runs

# ---- the lines ----

_SMALL = Step((SOL, "high"), reply="lines")
_BARE = Line(1, (_SMALL, _SMALL))
_HINTED = Line(
    0,
    (
        replace(_SMALL, focus="materials", nudges=("patterns", "shine")),
        replace(_SMALL, nudges=("playbook",)),
    ),
)

# ---- the strong edits ----

_DETAILS, _FAULTS = ("details", "most_visible_first"), ("biggest_faults", "most_visible_first")
_STRONG = Step((FINISHER, "high"), (FINISHER, "medium"), reply="lines", nudges=_DETAILS)
_AGAIN = replace(_STRONG, only_first=True)
_BY_SOL = replace(_AGAIN, worker=(SOL, "high"), fallback=None)

# ---- the passes ----


def _passes(model: str, *kinds: tuple[str, tuple[str, ...]], close: bool = False) -> tuple[Step, ...]:
    return tuple(Step((model, effort), reply="lines", nudges=nudges, close=close) for effort, nudges in kinds)


_QUICK = _passes(
    LUNA,
    *(("xhigh", nudges) for nudges in ((), ("evaluator",), ("patterns", "shine"), ("ten_differences",)) * 2),
)

EARLY = _QUICK  # the short edits after the first small step

_SLIGHTLY_WORSE = -0.25  # still good enough: the rater is too strict with small losses

ABOVE = Plan(
    lines=(_BARE,),
    strong=(
        replace(_STRONG, fallback=None, least=_SLIGHTLY_WORSE),
        replace(_STRONG, fallback=None, least=0.0, nudges=_FAULTS, angles=0),
        *(_AGAIN,) * 4,
        _BY_SOL,
    ),
    attempts=((STRONG_NEED, False), (STRONG_NEED_LATER, False), (0, False)),
    passes=(*_QUICK, *_passes(TERRA, *(("high", _DETAILS),) * 3, *(("xhigh", _DETAILS),) * 3, close=True)),
    kept_passes=6,
)

OTHER = Plan(
    lines=(_HINTED, _BARE),
    strong=tuple(replace(step, close=True) for step in (_STRONG, *(_AGAIN,) * 5, _BY_SOL)),
    attempts=((0, True), (0, False)),
    passes=(
        *_QUICK,
        *_passes(
            TERRA,
            *(("xhigh", _DETAILS),) * 4,
            *(("high", _DETAILS),) * 2,
            ("xhigh", ("evaluator", "most_visible_first")),
            ("xhigh", ("patterns", "shine", "most_visible_first")),
            close=True,
        ),
    ),
    kept_passes=0,
)

# Our plan for the photos of OTHER: the one of ABOVE, but the first strong edit also sees the photo enlarged.
OTHER_TWICE = replace(
    ABOVE,
    strong=(replace(ABOVE.strong[0], close=True), *ABOVE.strong[1:]),
    attempts=(
        (STRONG_NEED, True), (STRONG_NEED, False), (STRONG_NEED_LATER, True), (STRONG_NEED_LATER, False),
        (0, True), (0, False),
    ),
)  # fmt: skip


def plan_for(photo_size: tuple[int, int]) -> Plan:
    plan = ABOVE if photo_size == ABOVE_SIZE else OTHER_TWICE if s.SECOND_STRONG else OTHER
    plan = _softer(plan) if s.SECOND_SOFTER else plan
    if s.EARLY_PASSES and len(plan.lines) == 1:  # the early passes are paid by the last ones, not by the strong edits
        plan = replace(plan, kept_passes=min(plan.kept_passes, s.KEPT_AFTER_EARLY))
    return _thrice(plan) if s.THIRD_STRONG and not plan.strong[1].only_first else plan


def _softer(plan: Plan) -> Plan:
    """The plan with the lower limit for every strong edit that the rater checks."""
    return replace(
        plan,
        strong=tuple(step if step.least is None else replace(step, least=_SLIGHTLY_WORSE) for step in plan.strong),
    )


def _thrice(plan: Plan) -> Plan:
    """The plan with one small step less, and a third strong edit that uses what the first two leave over."""
    line, (first, second, _, *others) = plan.lines[0], plan.strong
    third = replace(second, fallback=(FINISHER, "medium"), nudges=_DETAILS, spare=True)
    return replace(plan, lines=(replace(line, steps=line.steps[:1]),), strong=(first, second, third, *others))


# ---- the standby schedule: one version, improved step by step ----

_XHIGH = Step((SOL, "xhigh"), (SOL, "high"))
_POLISH = replace(_XHIGH, nudges=("details",))
_POLISH_EDIT = replace(_POLISH, reply="edits")
STANDBY = (
    Step((CAREFUL, "xhigh"), (SOL, "xhigh"), focus="shape", nudges=("underside",)),
    replace(_XHIGH, focus="materials", nudges=("patterns", "shine")),
    replace(_XHIGH, nudges=("playbook",)),
    _XHIGH,
    replace(_XHIGH, nudges=("playbook",)),
    Step((SOL, "max"), (SOL, "xhigh"), nudges=("details",)),
    Step((CAREFUL, "high"), nudges=("whole_module", "details")),
    _POLISH,
    Step((CAREFUL, "high"), reply="edits", nudges=("careful_edit", "details", "raised")),
    _POLISH,
    _POLISH,
    _POLISH_EDIT,
    _POLISH_EDIT,
    replace(_POLISH_EDIT, angles=1),
)

# When the standby schedule does not fit the credits, its steps get cheaper in this order: (change, step).
_EARLY, _MIDDLE, _LATE = (3, 2, 1), (7, 6, 5, 4), tuple(range(13, 7, -1))
SAVINGS = (
    *(("high", n) for n in _LATE),
    *(("drop", n) for n in _LATE),
    *(("xhigh", n) for n in _MIDDLE),
    *(("high", n) for n in _MIDDLE),
    *(("drop", n) for n in _MIDDLE),
    *(("xhigh", n) for n in _EARLY),
    *(("high", n) for n in _EARLY),
)
