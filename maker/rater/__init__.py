"""Our own judge: says how close a version looks to the photo, without a request to a model.

Three networks give every version a number from its four front views. Only the gap between two numbers means something.
A `glance` asks the first network only.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np

from .. import settings as s
from .network import Picker, Shown, Weights, photo_cells, view_cells

Views = tuple[bytes, ...]  # 30 degrees left, 30 degrees right, slightly below, above
Kind = Literal["glance", "rate"]

# Held by a photo while it rates, so that not all photos of a run use the processor at the same time.
AT_ONCE = threading.BoundedSemaphore(s.RATER_AT_ONCE)


class RaterFailed(RuntimeError):
    """The photo has to be made again. Going on without the rater would give another result in a replay, unless the error
    comes `every_time`."""

    every_time = False


@lru_cache(maxsize=1)
def networks() -> tuple[Weights, ...]:
    folders = sorted(path.parent for path in (Path(__file__).resolve().parent / "weights").glob("*/picker.json"))
    if not folders:
        raise FileNotFoundError("The weights of the rater are missing")
    return tuple(Weights(folder) for folder in folders)


def _work(tokens: int, others: int) -> float:
    """The arithmetic for one picture. It is counted and not timed, so that a replay stops at the same place."""
    return 3.7e-5 * tokens * (4608 + others)


class Rater:
    """The rater for one photo. Not made for use by several threads at once."""

    def __init__(self, photo: bytes) -> None:
        self._photo = photo
        self._target: Shown | None = None
        self._pickers: dict[int, Picker] = {}
        self._marks: dict[tuple[int, Views], float] = {}
        self._exact_marks: dict[tuple[int, Views], float] = {}
        self._cells: dict[Views, list[Shown]] = {}
        self._spent = 0.0

    def glance(self, views: Views) -> float:
        with self._guarded():
            return self._mark("glance", views)

    def above(self, kind: Kind, one: Views, other: Views, least: float) -> bool:
        """Whether the first version is better than the second one by more than `least`."""
        with self._guarded():
            gap = self._mark(kind, one) - self._mark(kind, other)
            if abs(gap - least) < s.RATER_UNSURE and one != other:  # another processor could decide otherwise
                gap = self._exact_gap(kind, one, other)
            return gap > least

    def ratings_left(self, views: Views, extra: float = 0.0) -> float:
        """For how many versions like this one the work limit still has room."""
        with self._guarded():
            return (s.RATER_WORK + extra - self._spent) / self._price(views)

    @contextmanager
    def not_counted(self) -> Iterator[None]:
        """Ratings inside do not count toward the work limit. Whoever uses this limits the number of versions."""
        with self._guarded():
            spent = self._spent
        try:
            yield
        finally:
            self._spent = spent

    @contextmanager
    def _guarded(self) -> Iterator[None]:
        try:
            self._begin()
            yield
        except Exception as error:
            failed = RaterFailed(f"The rater failed: {error!r}")
            failed.every_time = not isinstance(error, (MemoryError, OSError, RuntimeError))  # these depend on the computer
            raise failed from error

    def _begin(self) -> None:
        if self._target is None:
            count, target = len(networks()), photo_cells(self._photo)
            size = len(target[1])
            self._spent = count * _work(size, size)
            self._target = target

    @property
    def _goal(self) -> Shown:
        assert self._target is not None
        return self._target

    def _shown(self, views: Views) -> list[Shown]:
        if views not in self._cells:
            self._cells[views] = [view_cells(view) for view in views]
        return self._cells[views]

    def _price(self, views: Views) -> float:
        size = len(self._goal[1])
        return max(1.0, sum(_work(len(keep), len(keep) + size) for _, keep in self._shown(views)))

    def _mark(self, kind: Kind, views: Views) -> float:
        if kind == "glance":
            return self._mark_by(0, views)
        return sum(self._mark_by(at, views) for at in range(len(networks()))) / len(networks())

    def _mark_by(self, at: int, views: Views) -> float:
        if (at, views) not in self._marks:
            if at not in self._pickers:
                self._pickers[at] = Picker(networks()[at], self._goal, np.float32)
            self._marks[at, views] = self._pickers[at].score(self._shown(views))
            self._spent += self._price(views)
        return self._marks[at, views]

    def _exact_gap(self, kind: Kind, one: Views, other: Views) -> float:
        """The gap in double precision, which rounds to the same decision on every processor."""
        asked = networks()[:1] if kind == "glance" else networks()
        for at, network in enumerate(asked):
            new = [views for views in (one, other) if (at, views) not in self._exact_marks]
            if new:
                picker = Picker(network, self._goal, np.float64)
                for views in new:
                    self._exact_marks[at, views] = picker.score(self._shown(views))
        gaps = [self._exact_marks[at, one] - self._exact_marks[at, other] for at in range(len(asked))]
        return sum(gaps) / len(asked)
