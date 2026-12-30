"""Estimates whether a module is too slow for the validator, without running it."""

from __future__ import annotations

from .building import geometry_work
from .textures import LIMIT_MS, Work, texture_work

__all__ = ["LIMIT_MS", "Work", "builds_too_long", "is_fast", "texture_work"]


def builds_too_long(code: str) -> bool:
    work = geometry_work(code)
    return work is not None and work.ms >= LIMIT_MS


def is_fast(code: str) -> bool:
    """Whether the textures are surely quick to fill and the parts do not take too long to build."""
    work = texture_work(code)
    return work is not None and work.ms < LIMIT_MS and not builds_too_long(code)
