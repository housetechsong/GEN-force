"""Time that a module spends on filling its textures."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass

from .costs import Costs
from .javascript import KEYS, WEIGHTS, add

EXPORT = re.compile(r"export\s+default\s+function\s*(?:[A-Za-z_$][\w$]*\s*)?\(")

LIMIT_MS = 4000.0


@dataclass(frozen=True)
class Work:

    ms: float
    loops: tuple[tuple[str | None, float, float], ...]

    def heaviest(self, count: int) -> list[tuple[str | None, int]]:

        total: dict[str | None, float] = {}
        passes: dict[str | None, float] = {}
        for name, runs, ms in self.loops:
            total[name] = total.get(name, 0.0) + ms
            passes[name] = max(passes.get(name, 0.0), runs)
        order = sorted(total, key=lambda name: (-total[name], name or ""))
        return [(name, int(passes[name])) for name in order[:count]]


def estimate_textures(source: str) -> Work:
    match = EXPORT.search(source)
    src = source if match is None else source[: match.start()] + "function generate(" + source[match.end() :]
    walker = Costs(src)
    top = walker.top()
    if top is None:
        return Work(0.0, ())
    walker.globals = walker.top_env()
    walker.cost_func(top, [None] * len(top.params), walker.globals, 1.0)
    sites = set(walker.texture_sites)
    grew = True
    while grew:
        grew = False
        for source_site, target_site in sorted(walker.copies):
            if target_site in sites and source_site not in sites:
                sites.add(source_site)
                grew = True
    walker = Costs(src)
    walker.texture_sites = sites
    walker.globals = walker.top_env()
    top = walker.top()
    c = walker.cost_func(top, [None] * len(top.params), walker.globals, 1.0)
    for cost in walker.once.values():
        add(c, cost)
    ms = sum(WEIGHTS[k] * c["p_" + k] for k in KEYS) / 1e6
    return Work(ms, tuple((name, passes, passes * ns / 1e6) for _, passes, ns, name in walker.loops))


def texture_work(source: str) -> Work | None:

    out: list[Work | None] = []

    def job() -> None:
        try:
            out.append(estimate_textures(source))
        except Exception:
            out.append(None)

    thread = threading.Thread(target=job, name="texcost")
    thread.start()
    thread.join()
    return out[0] if out else None
