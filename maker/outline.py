"""Finds the object in a photo or render and compares outlines. All masks are SIDE x SIDE pixels."""

from __future__ import annotations

import io

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageFilter

SIDE = 256
FRAME = 128  # side of the frame in which outlines are compared
Mask = NDArray[np.bool_]
Pixels = NDArray[np.float32]


def small(data: bytes) -> Pixels:
    picture = Image.open(io.BytesIO(data)).convert("RGB").resize((SIDE, SIDE), Image.Resampling.BILINEAR)
    return np.asarray(picture).astype(np.float32)


def render_mask(pixels: Pixels) -> Mask:
    """The object in a render on white."""
    mask: Mask = (255 - pixels).max(-1) > 8
    return mask


class Photo:
    """The photo with its background fitted as a plane of colour through the pixels near the edge."""

    def __init__(self, data: bytes) -> None:
        self.pixels = small(data)
        rows, columns = np.mgrid[0:SIDE, 0:SIDE]
        edge = np.zeros((SIDE, SIDE), bool)
        edge[:8] = edge[-8:] = edge[:, :8] = edge[:, -8:] = True
        places = np.c_[columns[edge] / SIDE, rows[edge] / SIDE, np.ones(edge.sum())]
        colours = self.pixels[edge]
        keep = np.ones(len(colours), bool)
        for _ in range(3):  # leave out pixels that are not background, then fit again
            plane, *_ = np.linalg.lstsq(places[keep], colours[keep], rcond=None)
            error = np.abs(places @ plane - colours).max(1)
            keep = error <= max(6.0, 2.5 * float(np.median(error)))
        everywhere = np.c_[columns.ravel() / SIDE, rows.ravel() / SIDE, np.ones(SIDE * SIDE)]
        self.background = (everywhere @ plane).reshape(SIDE, SIDE, 3)
        self.noise = float(np.median(error[keep])) if keep.any() else 0.0
        self.edge = edge

    def mask(self, strictness: float) -> Mask | None:
        """Where the photo differs from its background, without soft shadows. None when that is not believable."""
        away = np.abs(self.pixels - self.background).max(-1)
        cut = strictness * max(18.0, 3 * self.noise + 8)
        light, plain = self.pixels.mean(-1), self.background.mean(-1)
        tint = np.abs((self.pixels - light[..., None]) - (self.background - plain[..., None])).max(-1)
        shadow = (light < 0.98 * plain) & (light > 0.45 * plain) & (tint < 12) & (away < 4 * cut)
        mask = _filled(_morph(_morph((away > cut) & ~shadow, 0, 1), 4, 3))
        return None if mask.sum() < 80 or mask[self.edge].mean() > 0.5 else mask

    def sure_mask(self) -> Mask | None:
        """The mask, but only when a stricter and a looser cut give almost the same one."""
        mask = self.mask(1.0)
        if mask is None:
            return None
        for strictness in (0.75, 1.25):
            other = self.mask(strictness)
            if other is None or overlap(mask, other) < 0.8:
                return None
        return mask


def _morph(mask: Mask, grow: int, shrink: int) -> Mask:
    image = Image.fromarray(mask.astype(np.uint8) * 255)
    if grow:
        image = image.filter(ImageFilter.MaxFilter(2 * grow + 1))
    if shrink:
        image = image.filter(ImageFilter.MinFilter(2 * shrink + 1))
    return np.asarray(image) > 127


def _filled(mask: Mask) -> Mask:
    """The mask without holes: everything that cannot be reached from outside."""
    free = np.pad(~mask, 1, constant_values=True)
    seen = np.zeros_like(free)
    seen[0, 0] = True
    while True:
        grown = seen.copy()
        grown[1:] |= seen[:-1]
        grown[:-1] |= seen[1:]
        grown[:, 1:] |= seen[:, :-1]
        grown[:, :-1] |= seen[:, 1:]
        grown &= free
        if (grown == seen).all():
            return ~seen[1:-1, 1:-1]
        seen = grown


def edges(mask: Mask) -> tuple[int, int, int, int]:
    """First and last row plus one, first and last column plus one of the object."""
    rows, columns = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    return int(rows[0]), int(rows[-1]) + 1, int(columns[0]), int(columns[-1]) + 1


def box(mask: Mask) -> tuple[int, int]:
    """Height and width of the object."""
    top, bottom, left, right = edges(mask)
    return bottom - top, right - left


def framed(mask: Mask) -> Mask:
    """The object enlarged to fill the frame, in its own proportions."""
    first, last, start, end = edges(mask)
    crop = mask[first:last, start:end]
    scale = FRAME / max(crop.shape)
    h, w = (max(1, round(n * scale)) for n in crop.shape)
    frame = np.zeros((FRAME, FRAME), bool)
    top, left = (FRAME - h) // 2, (FRAME - w) // 2
    resized = Image.fromarray(crop.astype(np.uint8) * 255).resize((w, h), Image.Resampling.BILINEAR)
    frame[top : top + h, left : left + w] = np.asarray(resized) > 127
    return frame


def overlap(a: Mask, b: Mask) -> float:
    """1 when two outlines have the same shape."""
    a, b = framed(a), framed(b)
    return float(int((a & b).sum()) / max(1, int((a | b).sum())))


def slanted_long_object(data: bytes) -> bool:
    """Whether the photo shows one long thin object that runs diagonally."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            pixels = np.asarray(opened.convert("RGB").resize((512, 512), Image.Resampling.BILINEAR))
        border = np.concatenate([pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]])
        mask = ((pixels.astype(np.float64) - np.median(border, axis=0)) ** 2).sum(axis=2) > 1600.0
        ys, xs = np.nonzero(mask)
        count = int(xs.size)
        if count < 300:
            return False
        # Whole numbers, so that every computer decides the same way.
        x, y = xs.astype(np.int64), (511 - ys).astype(np.int64)
        sum_x, sum_y = int(x.sum()), int(y.sum())
        along_x = count * int((x * x).sum()) - sum_x * sum_x
        along_y = count * int((y * y).sum()) - sum_y * sum_y
        mixed = count * int((x * y).sum()) - sum_x * sum_y
        stretch = (along_x - along_y) ** 2 + 4 * mixed * mixed
        thin = 25 * stretch >= 9 * (along_x + along_y) ** 2
        diagonal = 100000 * (along_x - along_y) ** 2 <= 58682 * stretch
        return bool(thin and diagonal)
    except Exception:
        return False
