"""How far an object leans toward the viewer.

The wrapper leans low objects by itself, by 15 degrees. The functions here change that:

- `best_by_outline`: the lean whose outline is closest to the photo's outline
- `like_camera`: for photos from above, the lean that shows the object from the photo's height
- `best_by_question`: a model compares the possible leans with the photo
- `best_by_likeness`: for tall objects, measurements decide about a small lean
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import re
from collections.abc import Sequence

import numpy as np
from PIL import Image
from witness_client import RenderRejected

from . import budget, likeness, outline, pictures, prompts
from . import settings as s
from .calls import TRY_LATER, Call, Content
from .camera import shape_of
from .job import Job
from .photo import Photo
from .prompts import text, words
from .renderer import Renderer

LEANS = (15, 22, 30)
LEANS_TALL = (0, 8)
LEAN_MIDDLE = 15  # for objects of middle height in photos from above
FLATTEST = 0.2  # objects lower than this share of their width keep the lean of the wrapper
OUTLINE_MARGIN = 0.02  # how much better an outline must match before the lean changes
VIEWS = ("side_1", "side_2", "below", "above")
LETTERS = "ABCD"
PHOTO_SIDE = 768

_USUAL = "root.rotation.x = 15 * Math.PI / 180;"
_BAKE = "__bake404(THREE, root);"
_RULE = re.compile(r"\n[^\n]*__low\.[^\n]*root\.rotation\.x[^\n]*")


def at(source: str, lean: int) -> str | None:
    """The source with a fixed lean instead of the wrapper's own rules, None when it does not have these rules."""
    bare = _RULE.sub("", source)
    end = bare.rfind(_BAKE)
    if bare == source or end < 0 or "root.rotation.x" in bare[bare.find("const __low") :]:
        return None
    return bare[:end] + (f"root.rotation.x = {lean} * Math.PI / 180;\n  " if lean else "") + bare[end:]


def best_by_outline(photo: Photo, source: str, renderer: Renderer) -> str:
    if source.count(_USUAL) != 1 or photo.outline is None:
        return source
    match: dict[int, float] = {}
    usual = None
    for lean in LEANS:
        mask = outline.render_mask(outline.small(renderer.render(_steeper(source, lean), s.STRAIGHT)))
        if mask.sum() <= 20 or (usual is not None and np.array_equal(mask, usual)):
            return source
        usual = mask if usual is None else usual
        match[lean] = outline.overlap(photo.outline, mask)
    best = max(LEANS, key=lambda lean: (match[lean], -lean))
    return _steeper(source, best) if match[best] - match[LEANS[0]] >= OUTLINE_MARGIN else source


def _steeper(source: str, lean: int) -> str:
    return source.replace(_USUAL, f"root.rotation.x = {lean} * Math.PI / 180;", 1)


def like_camera(job: Job, source: str) -> str | None:
    """The source with the lean of the photo, None when that is not known or the photo is not from above."""
    try:
        upright = at(source, 0) if job.photo.from_above else None
        lean = job.camera.lean_like_photo(upright) if upright else None
        leaned = at(source, lean) if lean is not None else None
        if leaned is not None:
            job.renderer.render(leaned, s.FRONT)
        return leaned
    except TRY_LATER:
        raise
    except Exception:
        return None


# ---- a model compares ----


def best_by_question(job: Job, source: str) -> str:
    """Sets `job.lean_chosen` when the lean is known afterwards."""
    try:
        upright = at(source, 0)
        shape = shape_of(job.renderer.render(upright, s.FAR_PAIR)) if upright else None
        if upright is None or shape is None or shape[1] < FLATTEST:
            return source
        if shape[0] == "middle":
            return _middle(job, source, upright) if job.photo.from_above else source
        return _compared(job, source, LEANS if shape[0] == "low" else LEANS_TALL)
    except TRY_LATER:
        raise
    except Exception:
        return source


def _middle(job: Job, source: str, upright: str) -> str:
    """Leans the object when nothing else has done so."""
    if not _same(job.renderer.render(source, s.FRONT_HALF), job.renderer.render(upright, s.FRONT_HALF)):
        return source
    leaned = _at(source, LEAN_MIDDLE)
    job.renderer.render(leaned, s.FRONT)
    return leaned


def _compared(job: Job, source: str, leans: tuple[int, ...]) -> str:
    sheets = {lean: job.renderer.render(_at(source, lean), s.FRONT_HALF) for lean in _shuffled(source, leans)}
    shown = job.renderer.render(source, s.FRONT_HALF)
    now = next((lean for lean, sheet in sheets.items() if _same(shown, sheet)), None)
    if leans == LEANS:  # a low object may only lean further
        leans = tuple(lean for lean in leans if now is not None and lean >= now)
    order = _shuffled(source, leans)
    if len(order) < 2:
        job.lean_chosen = now
        return source
    letters = LETTERS[: len(order)]
    content = _question(job.photo.data, [sheets[lean] for lean in order])
    system, answer = text("lean_system"), prompts.lean_choice(letters, VIEWS)
    call = Call(s.ID_LEAN, s.SOL, "high", system, content, s.OUTPUT_LEAN, answer, limit=budget.USABLE_HARD)
    if not job.desk.fits_in_full(call):
        call.cap = s.OUTPUT_LEAN_LEAST
    reply = job.desk.send_one(call)
    if reply is None:
        return source
    penalties = json.loads(reply.output_text)["penalties"]
    total = {
        lean: sum(float(penalties[letter][view]) for view in VIEWS)
        for letter, lean in zip(letters, order, strict=True)
    }
    job.lean_chosen = min(total, key=lambda lean: (total[lean], lean))
    leaned = _at(source, job.lean_chosen)
    job.renderer.render(leaned, s.FRONT)
    return leaned


def _at(source: str, lean: int) -> str:
    leaned = at(source, lean)
    assert leaned is not None  # it worked for the upright object
    return leaned


def _same(one: bytes, other: bytes) -> bool:
    return np.array_equal(np.asarray(pictures.load(one)), np.asarray(pictures.load(other)))


def _shuffled(source: str, leans: Sequence[int]) -> list[int]:
    """In an order that depends on the source only, so that a replay asks the same question."""
    order = list(leans)
    random.Random(hashlib.sha256(source.encode()).hexdigest()).shuffle(order)
    return order


def _question(photo: bytes, sheets: Sequence[bytes]) -> Content:
    target = Image.open(io.BytesIO(photo))
    target.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
    content = [words(text("lean") + "\nPhoto:"), pictures.part(pictures.png(target.convert("RGB")))]
    for letter, sheet in zip(LETTERS, sheets, strict=False):
        content += [words(f"Sheet {letter}:"), pictures.part(pictures.png(pictures.load(sheet)))]
    return content


# ---- measurements decide ----


def best_by_likeness(job: Job, source: str, picked: str) -> str:
    """For tall objects: the source upright or with a small lean, instead of the lean that the model picked."""
    try:
        upright = at(source, 0)
        photo = likeness.seen_in_photo(job.photo.data) if upright and job.lean_chosen is not None else None
        if upright is None or photo is None or job.lean_chosen is None:
            return picked
        shape = shape_of(job.renderer.render(upright, s.FAR_PAIR))
        if shape is None or shape[0] != "tall":
            return picked
        above = job.camera.above()
        before = likeness.compared(job.renderer.render(upright, s.FRONT), photo)
        if before is None:
            return picked
        best, most = upright, likeness.LEAST_WORTH
        for lean in likeness.STEPS:
            leaned = _at(source, lean)
            try:
                after = likeness.compared(job.renderer.render(leaned, s.FRONT), photo)
            except RenderRejected:
                continue
            worth = likeness.worth(lean, before, after, job.lean_chosen, above) if after is not None else None
            if worth is not None and worth > most:
                best, most = leaned, worth
        return best
    except TRY_LATER:
        raise
    except Exception:
        return picked
