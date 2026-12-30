"""Renders with patience: waits when the service is busy and keeps count of the renders of one photo."""

from __future__ import annotations

import hashlib
import io
import json
import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any, Protocol

from PIL import Image
from witness_client import ExchangePending, RenderOptions, RenderRejected, RenderUnavailable, WitnessError

from . import settings as s


class Service(Protocol):
    def render(self, source: str, options: RenderOptions) -> bytes: ...


class RendersGivenUp(RenderUnavailable):
    """The service did not answer for several modules. The photo ends with the best version so far."""


def rejection(message: str) -> RenderRejected:
    return RenderRejected(json.dumps({"error": message}))


class Renderer:
    def __init__(self, service: Service) -> None:
        self.timeouts = 0  # how often the validator found a module too slow
        self._service = service
        self._done: set[str] = set()
        self._kept = 0
        self._give_ups = 0
        self._last_front = ("", b"")  # key and picture

    def render(self, source: str, options: RenderOptions) -> bytes:
        key = hashlib.sha256(json.dumps([options.query(), source], sort_keys=True).encode()).hexdigest()
        if key == self._last_front[0]:
            return self._last_front[1]
        if key not in self._done and self.short_of(self._kept):
            raise rejection("RENDER_CAP: the per-image preview render allowance is spent.")
        picture = self._whole_or_tiles(source, options)
        self._done.add(key)
        if options is s.FRONT:
            self._last_front = key, picture
        return picture

    def short_of(self, room: int) -> bool:
        """Whether no more than `room` new renders are left."""
        return len(self._done) >= s.RENDER_CAP - room

    @contextmanager
    def keeping(self, room: int) -> Iterator[None]:
        """Keeps back this many renders for later steps."""
        before, self._kept = self._kept, max(self._kept, room)
        try:
            yield
        finally:
            self._kept = before

    @contextmanager
    def not_counted(self) -> Iterator[None]:
        """Renders inside do not count toward the limit."""
        done, give_ups = set(self._done), self._give_ups
        try:
            yield
        finally:
            self._done, self._give_ups = done, give_ups

    def _whole_or_tiles(self, source: str, options: RenderOptions) -> bytes:
        try:
            return self._patiently(source, options)
        except RenderRejected as refused:
            if len(options.thetas) < 2 or "RENDER_TIMEOUT:" not in refused.detail_json:
                raise
        # The sheet took too long, so make its views one by one.
        angles = zip(options.thetas, options.phis, strict=True)
        tiles = [self._patiently(source, replace(options, thetas=(theta,), phis=(phi,))) for theta, phi in angles]
        return _sheet(tiles, options)

    def _patiently(self, source: str, options: RenderOptions) -> bytes:
        waits, gateway_waits = iter(s.RENDER_WAITS), iter(s.RENDER_GATEWAY_WAITS)
        timeouts, throttled, busy, tries = 0, 0, 2, 0
        while True:
            try:
                return self._undamaged(source, options)
            except RenderRejected as refused:
                if "TIMEOUT_EXCEEDED" not in refused.detail_json:
                    raise
                timeouts += 1
                self.timeouts += 1
                if timeouts > s.RENDER_TIMEOUT_RETRIES:
                    raise
                continue
            except (ExchangePending, WitnessError):
                raise
            except Exception as problem:
                error = problem
            unavailable = isinstance(error, RenderUnavailable)
            status = _status(error.__cause__ if unavailable else error)
            if status in s.RENDER_GATEWAY_CODES:
                wait = next(gateway_waits, None)
                if wait is None:
                    raise self._give_up(error)
                time.sleep(wait)
            elif status == 429 or (status == 503 and unavailable):
                throttled += status == 429
                tries += 1
                if throttled > s.RENDER_THROTTLE_RETRIES or tries == s.RENDER_BUSY_MOST:
                    raise error
                time.sleep(busy)
                busy = min(busy * 2, 10)
            elif unavailable:
                wait = next(waits, None)
                if wait is None:
                    raise error if status is not None else self._give_up(error)
                time.sleep(wait)
            else:
                raise error

    def _undamaged(self, source: str, options: RenderOptions) -> bytes:
        for _ in range(s.RENDER_DAMAGED_TRIES):
            picture = self._service.render(source, options)
            if not s.CHECK_PICTURES or _is_whole(picture):
                return picture
            time.sleep(2)
        raise ExchangePending("The renderer sends only damaged pictures")

    def _give_up(self, error: Exception) -> Exception:
        """Blames the module the first few times, and the service after that."""
        if self._give_ups >= s.RENDER_GIVE_UPS:
            return RendersGivenUp(f"Renderer request failed: {error}")
        self._give_ups += 1
        advice = "Make it lighter: fewer meshes, fewer vertices, lower segment counts."
        return rejection(f"RENDER_TIMEOUT: the renderer could not finish this module in time. {advice}")


def _is_whole(picture: bytes) -> bool:
    try:
        with Image.open(io.BytesIO(picture)) as opened:
            opened.load()
        return True
    except (OSError, SyntaxError, ValueError):
        return False


def _status(error: Any) -> int | None:
    return getattr(getattr(error, "response", None), "status_code", None)


def _sheet(tiles: list[bytes], options: RenderOptions) -> bytes:
    columns = math.ceil(math.sqrt(len(tiles)))
    rows = math.ceil(len(tiles) / columns)
    step = options.img_size + options.gap
    sheet = Image.new("RGBA", (columns * step - options.gap, rows * step - options.gap), (0, 0, 0, 255))
    for index, tile in enumerate(tiles):
        sheet.paste(Image.open(io.BytesIO(tile)).convert("RGBA"), (index % columns * step, index // columns * step))
    buffer = io.BytesIO()
    sheet.save(buffer, "PNG")
    return buffer.getvalue()
