"""The versions of a module, and what is wrong with some of them."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from .checks.facing import follows_camera
from .checks.stretch import stretches_by_edits, stretches_whole_object
from .rater import Views


@dataclass(eq=False)
class Version:
    """One version of the module. All but the last ones have passed the validator and have pictures."""

    code: str  # as the model wrote it
    source: str  # with library and wrapper
    views: Sequence[bytes] = ()  # close-ups from the four front cameras
    painted: Sequence[bytes] = ()  # the same on the photo's background colour, may be empty
    around: bytes = b""  # the grid of views around the object
    front: Views = ()  # the four front views as the judge sees them
    unfinished: bool = False  # the reply was cut off, so some of its edits are missing
    parent: Version | None = None

    def line(self) -> Iterator[Version]:
        """This version and those it was made from."""
        version: Version | None = self
        while version is not None:
            yield version
            version = version.parent


def older(newest: Version, others: Sequence[Version]) -> Iterator[Version]:
    """The versions that `newest` was made from, then the others with those they were made from, each once."""
    seen = {id(newest)}
    for start in (newest.parent, *others):
        for version in start.line() if start else ():
            if id(version) in seen:
                break
            seen.add(id(version))
            yield version


def is_stretched(code: str) -> bool:
    """Whether the whole object is scaled unevenly, which the competition does not allow."""
    return stretches_whole_object(code) or stretches_by_edits(code)


def newly_follows(code: str, parent: Version | None) -> bool:
    """Whether the object follows the camera, but did not before."""
    return follows_camera(code) and not (parent is not None and follows_camera(parent.code))
