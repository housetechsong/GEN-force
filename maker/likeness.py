"""Estimates by simple measurements how much more a render looks like the photo after leaning.

The weights were fitted by the authors of forge3d to the marks of the competition's judge. Do not change the order of
the arithmetic: the last digits decide in close cases.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from .pictures import load, quarters

STEPS = (4, 8, 12)  # leans that are tried
LEAST_WORTH = 0.03
FRAME, SIDE, CELLS = 512, 96, 16
LIGHT = (0.299, 0.587, 0.114)
# For each of the four views: what a lean changes by itself, s and s squared with s = degrees / 10
BY_LEAN = ((0.1714, -0.2695), (0.1823, -0.2518), (0.4984, -0.1048), (-0.4009, -0.107))
# What a change of each measurement is worth, in the order of `measured`
BY_MEASUREMENT = (-0.0571, -0.4634, 1.3102, 0.4159, -1.2347, 0.8663, 1.1178, 2.6226, 0.4804, 1.2856)
# Mean of the four views, worst view, closeness to the lean a model chose, closeness to the photo's camera, s, s squared
BY_TERM = (1.301, -0.313, 0.105, 0.034, -0.067, -0.015)

Array = NDArray[Any]


def seen_in_photo(photo: bytes) -> Look | None:
    """The object in the photo, None when it cannot be found."""
    pixels = np.asarray(load(photo).resize((FRAME, FRAME), Image.Resampling.BILINEAR))
    border = np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]])
    away = ((pixels.astype(np.float64) - np.median(border, axis=0)) ** 2).sum(2)
    return _look(pixels, away > 1600.0)


def compared(sheet: bytes, photo: Look) -> Array | None:
    """The measurements of the four views of a sheet, None when a view shows too little."""
    rows = []
    for view in quarters(load(sheet)):
        pixels = np.asarray(view.resize((FRAME, FRAME), Image.Resampling.BOX))
        look = _look(pixels, pixels.min(2) < 248)
        if look is None:
            return None
        rows.append(measured(look, photo))
    return np.array(rows)


def worth(lean: int, before: Array, after: Array, chosen: int, above: float | None) -> float:
    """How much better the object looks when it leans by `lean` degrees instead of standing upright. `chosen` is the
    lean that a model preferred, `above` how far the photo looks down."""
    s = lean / 10
    change = np.clip(after - before, -1.0, 1.0)
    views = [
        a * s + b * s * s + sum(weight * float(value) for weight, value in zip(BY_MEASUREMENT, row, strict=True))
        for (a, b), row in zip(BY_LEAN, change, strict=True)
    ]
    camera = 0.0 if above is None or above >= 50 else max(0.0, min(above, 45.0) - 9.0)
    s = lean / 8
    terms = (
        sum(views) / len(views),
        min(views),
        _nearer(chosen, lean),
        0.0 if above is None else _nearer(camera, lean),
        s,
        s * s,
    )
    return round(sum(weight * term for weight, term in zip(BY_TERM, terms, strict=True)), 6)


def _nearer(goal: float, lean: int) -> float:
    return (abs(goal) - abs(lean - goal)) / 8


class Look:
    """What is measured of one view, cropped to the object."""

    def __init__(self, pixels: Array, mask: Array) -> None:
        ys, xs = np.nonzero(mask)
        top, bottom, left, right = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
        self.height, self.width = bottom - top, right - left
        crop, inside = pixels[top:bottom, left:right].astype(np.float64), mask[top:bottom, left:right]
        self.fine, self.coarse = _detail(_brightness(crop), inside)
        square = _sized(np.where(inside[..., None], crop, crop[inside].mean(0)), SIDE, SIDE)
        self.outline = _sized(inside, SIDE, SIDE)
        light = _brightness(square)
        self.lines = _lines(light, self.outline)
        self.directions = _directions(light, self.outline)
        self.tones = _means(light)
        self.shape = _centred(inside, int(ys.size))
        bins = (crop[inside] // 64).astype(int)
        self.colours = np.bincount(bins[:, 0] * 16 + bins[:, 1] * 4 + bins[:, 2], minlength=64) / ys.size


def _look(pixels: Array, mask: Array) -> Look | None:
    return Look(pixels, mask) if np.count_nonzero(mask) >= 40 else None


def measured(view: Look, photo: Look) -> Array:
    """The size and detail of a view, and how similar it is to the photo in different ways."""
    return np.array(
        [
            np.log(view.height / FRAME),
            np.log(view.width / FRAME),
            np.log(view.fine + 1e-3),
            np.log(view.coarse + 1e-3),
            _overlap(view.outline, photo.outline),
            _overlap(view.shape, photo.shape),
            _alike(view.lines - view.lines.mean(), photo.lines - photo.lines.mean()),
            _alike(view.directions - 0.0, photo.directions - 0.0),
            _alike(view.tones - view.tones.mean(), photo.tones - photo.tones.mean()),
            float(np.minimum(view.colours, photo.colours).sum()),
        ]
    )


def _overlap(a: Array, b: Array) -> float:
    return float((a & b).sum() / max(1, (a | b).sum()))


def _alike(a: Array, b: Array) -> float:
    """1 when both vary in the same way."""
    a, b = a.ravel(), b.ravel()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-9))


def _brightness(pixels: Array) -> Array:
    light: Array = pixels[..., 0] * LIGHT[0] + pixels[..., 1] * LIGHT[1] + pixels[..., 2] * LIGHT[2]
    return light


def _sized(values: Array, height: int, width: int) -> Array:
    """The values resized by taking the nearest one."""
    rows, columns = values.shape[:2]
    at_rows = np.minimum(((np.arange(height) + 0.5) * rows / height).astype(int), rows - 1)
    at_columns = np.minimum(((np.arange(width) + 0.5) * columns / width).astype(int), columns - 1)
    return values[at_rows][:, at_columns]


def _means(values: Array) -> Array:
    """The mean of the values in each of CELLS x CELLS cells."""
    rows, columns = values.shape[:2]
    ys, xs = (np.arange(CELLS + 1) * rows) // CELLS, (np.arange(CELLS + 1) * columns) // CELLS
    total = np.zeros((rows + 1, columns + 1, *values.shape[2:]))
    total[1:, 1:] = values.cumsum(0).cumsum(1)
    low, high, left, right = ys[:-1], ys[1:], xs[:-1], xs[1:]
    sums = total[high][:, right] - total[low][:, right] - total[high][:, left] + total[low][:, left]
    sizes = np.outer(high - low, right - left)
    means: Array = sums / sizes.reshape(CELLS, CELLS, *([1] * (values.ndim - 2)))
    return means


def _lines(light: Array, mask: Array) -> Array:
    """Where the brightness changes inside the object."""
    steps = np.zeros_like(light)
    steps[:, 1:] += np.abs(np.diff(light, axis=1)) * (mask[:, 1:] & mask[:, :-1])
    steps[1:] += np.abs(np.diff(light, axis=0)) * (mask[1:] & mask[:-1])
    return np.asarray(np.sqrt(np.maximum(0, _means(steps))))


def _directions(light: Array, mask: Array) -> Array:
    """In which of six directions the brightness changes, for each cell."""
    across, down = np.zeros_like(light), np.zeros_like(light)
    across[:, 1:-1], down[1:-1] = light[:, 2:] - light[:, :-2], light[2:] - light[:-2]
    strength = np.hypot(across, down) * mask
    turn = (np.arctan2(down, across) % np.pi) / np.pi * 6
    first = np.floor(turn).astype(int) % 6
    share = turn - np.floor(turn)
    layers = np.zeros((*light.shape, 6))
    rows, columns = np.indices(light.shape)
    layers[rows, columns, first] = strength * (1 - share)
    layers[rows, columns, (first + 1) % 6] += strength * share
    cells = np.sqrt(np.maximum(0, _means(layers)))
    return np.asarray(cells / (np.sqrt((cells**2).sum(-1, keepdims=True)) + 0.5))


def _detail(light: Array, inside: Array) -> tuple[float, float]:
    """How much the brightness changes between pixels, and between blocks of four by four pixels."""
    amounts = []
    for _ in range(3):
        if min(light.shape) < 6:
            amounts.append(0.0)
            continue
        whole = inside[:-1, :-1] & inside[1:, :-1] & inside[:-1, 1:]
        steps = np.abs(np.diff(light, axis=1))[:-1] + np.abs(np.diff(light, axis=0))[:, :-1]
        amounts.append(float((steps * whole).sum()) / FRAME**2)
        h, w = light.shape[0] // 2, light.shape[1] // 2
        light = light[: h * 2, : w * 2].reshape(h, 2, w, 2).mean((1, 3))
        inside = inside[: h * 2, : w * 2].reshape(h, 2, w, 2).all((1, 3))
    return amounts[0], amounts[2]


def _centred(inside: Array, area: int) -> Array:
    """The outline in its own proportions, scaled to a fixed area and centred in a frame."""
    scale = SIDE * 0.62 / np.sqrt(area)
    height, width = (min(SIDE * 2, max(4, round(side * scale))) for side in inside.shape)
    shape, frame = _sized(inside, height, width), np.zeros((SIDE * 2, SIDE * 2), bool)
    ys, xs = np.nonzero(shape)
    top = int(np.clip(round(SIDE - ys.mean()), 0, SIDE * 2 - height))
    left = int(np.clip(round(SIDE - xs.mean()), 0, SIDE * 2 - width))
    frame[top : top + height, left : left + width] = shape
    return frame
