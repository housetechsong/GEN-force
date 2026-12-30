"""The photo and everything that is derived from it alone."""

from __future__ import annotations

import io
from functools import cached_property

from PIL import Image

from . import outline, pictures
from . import settings as s
from .calls import Content
from .outline import Mask
from .prompts import text, words


class Photo:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.target = pictures.part(data, "png")
        self.size: tuple[int, int] = Image.open(io.BytesIO(data)).size
        self.from_above = self.size == s.ABOVE_SIZE
        self.slanted = outline.slanted_long_object(data)
        self.background = pictures.background(data)
        self.square = pictures.object_square(data)

    @cached_property
    def closeup(self) -> Content:
        """The object enlarged, for requests. Empty when it already fills the photo."""
        closeup = pictures.closeup(self.data)
        return [pictures.part(closeup)] if closeup is not None else []

    @cached_property
    def quarters(self) -> Content:
        """The object in four enlarged quarters, for requests."""
        shown = [pictures.part(quarter) for quarter in pictures.object_quarters(self.data)]
        return [words(text("quarters")), *shown] if shown else []

    @cached_property
    def outline(self) -> Mask | None:
        """Where the object is, None when that is not certain."""
        return outline.Photo(self.data).sure_mask()

    @cached_property
    def hard_to_outline(self) -> bool:
        try:
            return self.outline is None
        except Exception:
            return False

    def beside(self, views: list[bytes]) -> tuple[list[bytes], bool]:
        """The views with the photo beside each, and whether that worked."""
        try:
            return [pictures.beside(self.square, view) for view in views], True
        except Exception:
            return views, False
