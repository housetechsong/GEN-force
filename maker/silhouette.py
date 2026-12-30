"""Decides by the photo's silhouette whether an object of middle height leans toward the viewer.

The wrapper leans only objects that are lower than half their width. This adds a rule for those that are a little taller
when the photo clearly looks down on them.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageFilter

from .calls import TRY_LATER
from .pictures import load

HEIGHTS = (0, 10, 20, 30, 40)  # of the camera in the renders that are compared with the photo
FRAME = 128  # side of the frame in which silhouettes are compared
SHADE_SHARE = 0.5
LEAST_FIT, LEAST_GAIN = 0.5, 0.05
_WIDEST = "Math.max(__low.x, __low.z)"
_LOW_RULE = re.compile(
    r"  if \(__low\.y < 0\.5 \* Math\.max\(__low\.x, __low\.z\)[^\n]*\) root\.rotation\.x = \d+ \* Math\.PI / 180;\n"
)
_OTHER_RULES = ("__low.y <= 0.7", "__low.y < 0.63")

Mask = NDArray[np.bool_]
Values = NDArray[np.float64]


def with_middle_rule(source: str | None, photo: bytes, render: Callable[[str], bytes]) -> str | None:
    """The source with a lean for objects of middle height, if the photo calls for one. `render` shows a source from
    all of HEIGHTS."""
    try:
        if not source:
            return source
        rule = _LOW_RULE.search(source)
        if rule is None or _LOW_RULE.search(source, rule.end()) or any(other in source for other in _OTHER_RULES):
            return source
        upright = source[: rule.start()] + source[rule.end() :]
        lean = _lean(photo, load(render(upright)))
        if not lean:
            return source
        rules = "".join(
            f"  else if (__low.y >= {low} * {_WIDEST} && __low.y < {high} * {_WIDEST}) "
            f"root.rotation.x = {degrees} * Math.PI / 180;\n"
            for low, high, degrees in ((0.5, 0.55, 30), (0.55, 0.63, lean))
        )
        return source[: rule.end()] + rules + source[rule.end() :]
    except TRY_LATER:
        raise
    except Exception:
        return source


def _lean(photo: bytes, sheet: Image.Image) -> int:
    found = _object_in(photo)
    goal = _framed(*found) if found else None
    if goal is None:
        return 0
    side, columns = 256, 3
    fits, marks = [], []
    for at in range(len(HEIGHTS)):
        row, column = divmod(at, columns)
        x, y = column * side, row * side
        pixels = np.asarray(sheet.crop((x, y, x + side, y + side))).astype(float)
        seen = _framed(pixels, (pixels < 245).any(axis=-1))
        fit, shade = (_overlap(seen[0], goal[0]), _overlap(seen[1], goal[1])) if seen else (0.0, 0.0)
        fits.append(round(fit, 3))
        marks.append(round(fit + SHADE_SHARE * shade, 4))
    best = max(range(len(HEIGHTS)), key=lambda at: (marks[at], -at))
    if marks[best] - marks[0] < LEAST_GAIN or max(fits) < LEAST_FIT:
        return 0
    return 22 if HEIGHTS[best] >= 30 else 15 if HEIGHTS[best] >= 20 else 0


def _overlap(a: Mask, b: Mask) -> float:
    either = (a | b).sum()
    return float((a & b).sum() / either) if either else 0.0


def _framed(pixels: Values, mask: Mask) -> tuple[Mask, Mask] | None:
    """The silhouette around its centre, scaled to a fixed area, and the darker half of it."""
    area = int(mask.sum())
    if area < 30:
        return None
    ys, xs = np.nonzero(mask)
    offsets = (np.arange(FRAME) + 0.5 - FRAME / 2) * np.sqrt(area / (0.2 * FRAME * FRAME))
    rows, columns = ys.mean() + offsets, xs.mean() + offsets
    height, width = mask.shape
    inside = ((rows >= 0) & (rows < height))[:, None] & ((columns >= 0) & (columns < width))[None, :]
    at_rows = np.clip(np.round(rows).astype(int), 0, height - 1)[:, None]
    at_columns = np.clip(np.round(columns).astype(int), 0, width - 1)[None, :]
    shape = mask[at_rows, at_columns] & inside
    light = pixels[at_rows, at_columns].mean(axis=-1)
    return shape, shape & (light < np.median(light[shape])) if shape.any() else shape


# ---- the object in the photo ----


def _object_in(photo: bytes) -> tuple[Values, Mask] | None:
    """The photo at a small size and where its object is. None when that is not believable."""
    image = Image.open(io.BytesIO(photo))
    image.thumbnail((256, 256), Image.Resampling.BOX)
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        clear = np.asarray(image.convert("RGBA"))
        if (clear[..., 3] < 128).mean() > 0.05:
            return clear.astype(float)[..., :3], _smoothed(clear[..., 3] >= 128)
    pixels = np.asarray(image.convert("RGB")).astype(float)
    plain, noise = _background(pixels)
    away = np.abs(pixels - plain).max(-1)
    light, plain_light = pixels.mean(-1), plain.mean(-1)
    tint = np.abs((pixels - light[..., None]) - (plain - plain_light[..., None])).max(-1)
    steps = _steps(pixels)
    edge = max(3.0, 4.0 * max(noise, 1.0))
    shadow = (light < plain_light) & (light > 0.35 * plain_light) & (tint <= 8.0)
    like_background = (away <= max(5.0, 5.0 * noise)) | shadow
    walls = _filtered(steps >= 2.5 * edge, ImageFilter.MaxFilter(3))
    outside = _reached_from_border((steps < edge) & like_background & ~walls)
    outside = outside | _filtered(outside, ImageFilter.MaxFilter(3)) & like_background & (steps < 2.5 * edge)
    pieces = _numbered_pieces(_smoothed(~outside))
    numbers, sizes = np.unique(pieces[pieces > 0], return_counts=True)
    if len(numbers) == 0:
        return None
    mask = np.isin(pieces, numbers[25 * sizes >= sizes.max()])
    border = _border(mask.shape, 5)
    return None if mask.sum() < 300 or mask[border].mean() > 0.15 else (pixels, mask)


def _filtered(mask: Mask, *filters: Any) -> Mask:
    image = Image.fromarray(mask.astype(np.uint8) * 255)
    for one in filters:
        image = image.filter(one)
    return np.asarray(image) > 127


def _smoothed(mask: Mask) -> Mask:
    """Without single specks and with small gaps closed."""
    thin, wide = ImageFilter.MinFilter, ImageFilter.MaxFilter
    return _filtered(mask, thin(3), wide(3), wide(5), thin(5))


def _border(shape: tuple[int, ...], size: int) -> Mask:
    border = np.zeros(shape, bool)
    border[:size] = border[-size:] = border[:, :size] = border[:, -size:] = True
    return border


def _background(pixels: Values) -> tuple[Values, float]:
    """The background as a curved surface of colour fitted to the border, and how much the border differs from it."""
    height, width = pixels.shape[:2]
    ys, xs = np.mgrid[0:height, 0:width].astype(float)
    u, v = (2 * xs - width) / width, (2 * ys - height) / height
    terms = np.stack([np.ones_like(u), u, v, u * u, v * v, u * v], -1)
    border = _border((height, width), 10)
    known, colours = terms[border], pixels[border]
    keep = np.ones(len(known), bool)
    for _ in range(4):
        fitted, *_ = np.linalg.lstsq(known[keep], colours[keep], rcond=None)
        error = np.abs(known @ fitted - colours).max(axis=1)
        keep = error <= max(4.0, 3.0 * float(np.median(error[keep])))
    return terms @ fitted, float(np.median(error[keep]))


def _steps(pixels: Values) -> Values:
    """How much the colour changes from pixel to pixel."""
    image = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))
    soft = np.asarray(image).astype(float)
    across, down = np.zeros(soft.shape[:2]), np.zeros(soft.shape[:2])
    across[:, 1:-1] = np.abs(soft[:, 2:] - soft[:, :-2]).max(-1)
    down[1:-1] = np.abs(soft[2:] - soft[:-2]).max(-1)
    return np.maximum(across, down) / 2


def _reached_from_border(free: Mask) -> Mask:
    """The free pixels that are connected with the border of the picture."""
    reached = free & _border(free.shape, 1)
    for _ in range(4096):
        grown = _filtered(reached, ImageFilter.MaxFilter(3)) & free
        if (grown == reached).all():
            break
        reached = grown
    return reached


def _numbered_pieces(mask: Mask) -> NDArray[np.int64]:
    """Every connected piece with its own number, 0 outside."""
    height, width = mask.shape
    none = height * width + 10
    pieces = np.where(mask, np.arange(1, height * width + 1).reshape(height, width), 0)
    for _ in range(100_000):
        seen = np.where(mask, pieces, none)
        least = seen.copy()
        least[1:] = np.minimum(least[1:], seen[:-1])
        least[:-1] = np.minimum(least[:-1], seen[1:])
        least[:, 1:] = np.minimum(least[:, 1:], seen[:, :-1])
        least[:, :-1] = np.minimum(least[:, :-1], seen[:, 1:])
        least = np.where(mask, least, 0)
        if (least == pieces).all():
            break
        pieces = least
    return pieces
