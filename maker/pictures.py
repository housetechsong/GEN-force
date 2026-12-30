"""Prepares pictures for the models: crops, close-ups and pairs of photo and render."""

from __future__ import annotations

import base64
import io
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw, ImageFont

SMOOTH, FINE = Image.Resampling.BILINEAR, Image.Resampling.LANCZOS
CLOSEUP_SIDE = 1024
VIEW_SIDES = (512, 768)  # smallest and largest close-up of a render
SMALL_VIEW, SMALL_GAP = 384, 6
QUARTER_SHARE = 0.5 + 0.12 / 2  # of the object's width and height, so that the quarters overlap
MARKED_TILE, MARKED_COLUMNS = 330, 4
Box = tuple[int, int, int, int]


def load(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data)).convert("RGB")


def png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def jpeg(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "JPEG", quality=90, subsampling=0)
    return buffer.getvalue()


def part(data: bytes, kind: str | None = None) -> dict[str, Any]:
    """The picture as part of a request."""
    kind = kind or ("jpeg" if data.startswith(b"\xff\xd8") else "png")
    address = f"data:image/{kind};base64," + base64.b64encode(data).decode("ascii")
    return {"type": "input_image", "image_url": address, "detail": "high"}


def quarters(sheet: Image.Image) -> list[Image.Image]:
    """The four views of a two by two sheet."""
    w, h = sheet.width // 2, sheet.height // 2
    return [sheet.crop((x, y, x + w, y + h)) for x, y in ((0, 0), (w, 0), (0, h), (w, h))]


def four_views(sheet: bytes) -> tuple[bytes, ...]:
    """The four views of a sheet as single pictures, the way the rater takes them."""
    return tuple(png(view) for view in quarters(load(sheet)))


def is_blank(sheet: bytes) -> bool:
    low, high = Image.open(io.BytesIO(sheet)).convert("L").getextrema()
    return high - low < 3


def _extent(mask: NDArray[np.bool_]) -> Box | None:
    ys, xs = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    return (int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1) if ys.size else None


def _to_side(image: Image.Image, side: int) -> Image.Image:
    """The picture resized so that its longer side has this length."""
    scale = side / max(image.size)
    return image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), FINE)


# ---- renders ----


def close_views(sheet: bytes, painted: bytes | None = None) -> list[bytes]:
    """The four views of a sheet on white, cropped to the object at one common scale. With `painted`, the crops are
    taken from that second sheet, which shows the same views on another background."""
    white = load(sheet)
    pixels = np.asarray(white)
    width, height = white.width // 2, white.height // 2
    corners = [(0, 0), (width, 0), (0, height), (width, height)]
    boxes = [_extent((pixels[y : y + height, x : x + width] < 250).any(axis=2)) for x, y in corners]
    largest = max((max(b[2] - b[0], b[3] - b[1]) for b in boxes if b), default=min(width, height))
    side = min(width, height, int(largest * 1.16) + 2)
    output = min(VIEW_SIDES[1], max(VIEW_SIDES[0], side))
    source = load(painted) if painted is not None else white
    views = []
    for (x, y), box in zip(corners, boxes, strict=True):
        middle_x = (2 * x + box[0] + box[2]) // 2 if box else x + width // 2
        middle_y = (2 * y + box[1] + box[3]) // 2 if box else y + height // 2
        left = min(max(middle_x - side // 2, x), x + width - side)
        top = min(max(middle_y - side // 2, y), y + height - side)
        view = source.crop((left, top, left + side, top + side))
        views.append(jpeg(view if side == output else view.resize((output, output), FINE)))
    return views


def small_sheet(views: list[bytes]) -> bytes:
    """Four close-ups together in one small picture."""
    side = 2 * SMALL_VIEW + SMALL_GAP
    sheet = Image.new("RGB", (side, side), (200, 200, 200))
    for at, view in enumerate(views):
        row, column = divmod(at, 2)
        step = SMALL_VIEW + SMALL_GAP
        sheet.paste(load(view).resize((SMALL_VIEW, SMALL_VIEW), FINE), (column * step, row * step))
    return jpeg(sheet)


def beside(photo: Image.Image, view: bytes) -> bytes:
    """The photo on the left and the render on the right, equally large."""
    right = load(view)
    size = right.height
    pair = Image.new("RGB", (2 * size + 6, size), (255, 255, 255))
    pair.paste(photo.resize((size, size), FINE), (0, 0))
    pair.paste(right.resize((size, size)), (size + 6, 0))
    return jpeg(pair)


def marked_sheet(grid: bytes, marks: list[str], paper: str, trim: float = 0.0) -> Image.Image:
    """The renders of a grid enlarged, each with its mark in the corner. `trim` is cut off from every side."""
    renders = load(grid)
    size = renders.width // MARKED_COLUMNS
    edge = round(size * trim)
    rows = -(-len(marks) // MARKED_COLUMNS)
    page = Image.new("RGB", (MARKED_COLUMNS * MARKED_TILE, rows * MARKED_TILE), f"#{paper}")
    draw, font = ImageDraw.Draw(page), ImageFont.load_default(26)
    for at, mark in enumerate(marks):
        row, column = divmod(at, MARKED_COLUMNS)
        x, y = column * size, row * size
        view = renders.crop((x + edge, y + edge, x + size - edge, y + size - edge))
        left, top = column * MARKED_TILE, row * MARKED_TILE
        page.paste(view.resize((MARKED_TILE, MARKED_TILE), FINE), (left, top))
        draw.text((left + 10, top + 8), mark, fill="#c00000", font=font)
        draw.rectangle((left, top, left + MARKED_TILE - 1, top + MARKED_TILE - 1), outline="#888888")
    return page


# ---- the photo ----


def background(photo: bytes) -> str | None:
    """The photo's background as six hex digits, or None when it is nearly white."""
    pixels = np.asarray(load(photo), dtype=np.uint8)
    edges = (pixels[:16], pixels[-16:], pixels[:, :16], pixels[:, -16:])
    usual = np.median(np.concatenate([edge.reshape(-1, 3) for edge in edges]), axis=0).astype(int)
    return None if usual.min() >= 245 else "".join(f"{int(value):02x}" for value in usual)


def _object_area(photo: Image.Image, most: float) -> NDArray[np.bool_] | None:
    """Where a 256 pixel copy of the photo differs from its border. None when the area is not believable."""
    small = np.asarray(photo.resize((256, 256), SMOOTH), dtype=np.float32)
    border = np.concatenate([small[0], small[-1], small[:, 0], small[:, -1]])
    mask = np.sqrt(((small - np.median(border, axis=0)) ** 2).sum(axis=2)) > 30.0
    return mask if 0.002 < mask.mean() < most else None


def _padded(photo: Image.Image, padding: float) -> tuple[float, float, float, float] | None:
    """The object's left, top, right and bottom with some space around it, as shares of the photo."""
    mask = _object_area(photo, 0.9)
    box = _extent(mask) if mask is not None else None
    if box is None:
        return None
    pad = padding * max(box[2] - 1 - box[0], box[3] - 1 - box[1])
    left, right = max(0.0, box[0] - pad) / 256, min(256.0, box[2] + pad) / 256
    top, bottom = max(0.0, box[1] - pad) / 256, min(256.0, box[3] + pad) / 256
    return left, top, right, bottom


def closeup(data: bytes) -> bytes | None:
    """The object enlarged, or None when it already fills the photo."""
    photo = load(data)
    box = _padded(photo, 0.08)
    if box is None:
        return None
    left, top, right, bottom = box
    if (right - left) * (bottom - top) > 0.6:
        return None
    w, h = photo.size
    return jpeg(_to_side(photo.crop((int(left * w), int(top * h), int(right * w), int(bottom * h))), CLOSEUP_SIDE))


def object_quarters(data: bytes) -> list[bytes]:
    """The object in four enlarged quarters that overlap a little."""
    photo = load(data)
    left, top, right, bottom = _padded(photo, 0.04) or (0.0, 0.0, 1.0, 1.0)
    width, height = (right - left) * photo.width, (bottom - top) * photo.height
    wide, high = width * QUARTER_SHARE, height * QUARTER_SHARE
    if min(wide, high) < 8:
        return []
    parts = []
    for row, column in ((0, 0), (0, 1), (1, 0), (1, 1)):
        x, y = left * photo.width + column * (width - wide), top * photo.height + row * (height - high)
        crop = photo.crop((int(x), int(y), int(round(x + wide)), int(round(y + high))))
        parts.append(jpeg(_to_side(crop, CLOSEUP_SIDE)))
    return parts


def object_square(data: bytes) -> Image.Image:
    """The object in a square crop, to put beside a render."""
    photo = load(data)
    mask = _object_area(photo, 0.95)
    box = _extent(mask) if mask is not None else None
    if box is None:
        return photo
    side = min(256.0, max(box[2] - 1 - box[0], box[3] - 1 - box[1]) * 1.16 + 2)
    left = min(max(0.0, (box[0] + box[2]) / 2 - side / 2), 256.0 - side)
    top = min(max(0.0, (box[1] + box[3]) / 2 - side / 2), 256.0 - side)
    k = photo.width / 256
    return photo.crop((int(left * k), int(top * k), int((left + side) * k), int((top + side) * k)))
