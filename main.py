"""Entry point of the miner: the competition calls `generate` once for every photo."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Coroutine
from typing import Any

for _name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_name, "1")  # many photos run at once, so each gets one thread for numbers

from maker import rater
from maker.maker import make

__all__ = ["generate"]

rater.networks()  # stops here already when the weights are missing


class _Witness:
    """Lets the maker, which runs in a thread, use the asynchronous services."""

    def __init__(self, witness: Any) -> None:
        self._witness = witness
        self._loop = asyncio.get_running_loop()

    def _wait(self, work: Coroutine[Any, Any, Any]) -> Any:
        return asyncio.run_coroutine_threadsafe(work, self._loop).result()

    def create(self, *, request_id: int, **params: Any) -> Any:
        return self._wait(self._witness.responses.create(request_id=request_id, **params))

    def render(self, source: str, options: Any) -> bytes:
        picture: bytes = self._wait(self._witness.render(source, options))
        return picture


async def generate(image: bytes, seed: int, witness: Any) -> str | None:
    services = _Witness(witness)
    return await asyncio.to_thread(make, image, services, services)
