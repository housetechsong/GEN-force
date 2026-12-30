"""The simplest valid module: a ball in the photo's main colour. Only used when nothing else worked."""

from __future__ import annotations

import numpy as np
from PIL import Image

from .module import HERE
from .pictures import load


def plain_shape(photo: bytes) -> str:
    middle = np.asarray(load(photo).resize((64, 64), Image.Resampling.BILINEAR), dtype=np.uint8)[16:48, 16:48]
    colour = "".join(f"{int(value):02x}" for value in np.median(middle.reshape(-1, 3), axis=0))
    return (HERE / "fallback.js").read_text(encoding="utf-8").removesuffix("\n") % colour
