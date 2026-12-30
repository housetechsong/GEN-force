"""Estimates how long the loops of a module take."""

from __future__ import annotations

import math
import re

from .javascript import (
    ARITH,
    BLOCK_DEPTH,
    CALL_DEPTH,
    DEFAULT_TRIPS,
    IF_SHARE,
    KEYS,
    KEYWORDS,
    PIXELS_MIN,
    STEP_BUDGET,
    STORE_OPS,
    TRANS,
    UNROLL,
    Array,
    Function,
    Record,
    TypedArray,
    add,
    number,
    weighted,
    zero,
)
from .values import Values


# if (kept.has(key)) return kept.get(key)
_REMEMBERS = re.compile(r"if \( ([\w$]+) \. has \( .*?\) \) (?:\{ )?return \1 \. get \(")


class Costs(Values):
    """Adds up the work of all loops, mostly those that fill textures."""

    def loop_trips(self, ha: int, hb: int, env: dict, body_env: dict):

        parts = self.split_semis(ha, hb)
        if len(parts) == 1:
            k = ha
            if self.is_id(k) and self.toks[k][1] in ("const", "let", "var"):
                k += 1
            if (self.is_p(k, "[") or self.is_p(k, "{")) and k in self.pairs:
                k = self.pairs[k] + 1
            elif self.is_id(k):
                body_env[self.toks[k][1]] = None
                k += 1
            if self.is_id(k, "of"):
                val = self.evaluate(k + 1, hb, env)
                if isinstance(val, Array):
                    name = self.toks[k - 1][1] if self.is_id(k - 1) else None
                    if name is not None and val.items is not None:
                        return val.n, ("of", name, val.items)
                    return val.n, None
            return None, None
        if len(parts) != 3:
            return None, None
        (ia, ib), (ca, cb), (ua, ub) = parts
        k = ia
        if self.is_id(k) and self.toks[k][1] in ("let", "var", "const"):
            k += 1
        if not self.is_id(k) or not self.is_p(k + 1, "="):
            return None, None
        var = self.toks[k][1]
        decls = self.split_args(k, ib)
        start = self.evaluate(k + 2, decls[0][1], env)
        local = dict(env)
        for x, y in decls[1:]:
            if self.is_id(x) and self.is_p(x + 1, "="):
                v2 = self.evaluate(x + 2, y, local)
                body_env[self.toks[x][1]] = v2 if isinstance(v2, float) else None
                local[self.toks[x][1]] = body_env[self.toks[x][1]]
        body_env[var] = None
        cend = cb
        depth = 0
        for j in range(ca, cb):
            t, v, _ = self.toks[j]
            if t == "p" and v in ("(", "["):
                depth += 1
            elif t == "p" and v in (")", "]"):
                depth -= 1
            elif t == "p" and v in ("&&", "||") and depth == 0:
                cend = j
                break
        op, bound = None, None
        if self.is_id(ca, var) and ca + 1 < cend and self.toks[ca + 1][1] in ("<", "<=", ">", ">="):
            op = self.toks[ca + 1][1]
            bound = self.evaluate(ca + 2, cend, local)
        else:
            for j in range(ca, cend):
                if (
                    self.toks[j][0] == "p"
                    and self.toks[j][1] in ("<", "<=", ">", ">=")
                    and self.is_id(j + 1, var)
                    and j + 2 == cend
                ):
                    op = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}[self.toks[j][1]]
                    bound = self.evaluate(ca, j, local)
            if op is None:
                return None, None
        u = [self.toks[j][1] for j in range(ua, ub)]
        step = None
        if u in ([var, "++"], ["++", var]):
            step = 1.0
        elif u in ([var, "--"], ["--", var]):
            step = -1.0
        elif len(u) >= 3 and u[0] == var and u[1] in ("+=", "-="):
            sv = self.evaluate(ua + 2, ub, local)
            if isinstance(sv, float):
                step = sv if u[1] == "+=" else -sv
        elif len(u) >= 5 and u[0] == var and u[1] == "=" and u[2] == var and u[3] in ("+", "-"):
            sv = self.evaluate(ua + 4, ub, local)
            if isinstance(sv, float):
                step = sv if u[3] == "+" else -sv
        elif len(u) >= 3 and u[0] == var and u[1] == "*=":
            sv = self.evaluate(ua + 2, ub, local)
            if (
                isinstance(sv, float)
                and isinstance(start, float)
                and isinstance(bound, float)
                and sv > 1
                and start > 0 < bound
            ):
                return max(0, int(math.ceil(math.log(bound / start) / math.log(sv) - 1e-9))), None
            return None, None
        if not all(isinstance(x, float) for x in (start, bound, step)) or step == 0:
            return None, None
        trips = None
        if step > 0 and op in ("<", "<="):
            span = bound - start
            trips = (
                max(0, int(math.ceil(span / step - 1e-9)))
                if op == "<"
                else max(0, int(math.floor(span / step + 1e-9)) + 1)
            )
        elif step < 0 and op in (">", ">="):
            span = start - bound
            trips = (
                max(0, int(math.ceil(span / -step - 1e-9)))
                if op == ">"
                else max(0, int(math.floor(span / -step + 1e-9)) + 1)
            )
        if trips is None or trips > 1e9:
            return None, None
        return trips, ("range", var, start, step)

    def grown(self, name: str, a: int, b: int) -> bool:
        for k in range(a, min(b, len(self.toks) - 3)):
            if self.is_id(k, name) and self.is_p(k + 1, "."):
                if self.is_id(k + 2) and self.toks[k + 2][1] in ("push", "unshift", "splice", "pop", "shift"):
                    return True
                if self.is_id(k + 2, "length") and self.is_p(k + 3, "="):
                    return True
        return False

    def callback_runs(self, fstart: int, env: dict) -> int:

        k = fstart - 1
        while k >= 0 and not (self.is_p(k, "(") and self.pairs.get(k, -1) >= fstart):
            k -= 1
        if k < 3 or not self.is_id(k - 1):
            return 1
        method = self.toks[k - 1][1]
        if method in (
            "map",
            "forEach",
            "filter",
            "reduce",
            "some",
            "every",
            "find",
            "findIndex",
            "flatMap",
        ) and self.is_p(k - 2, "."):
            if self.is_id(k - 3) and not self.is_p(k - 4, "."):
                val = env.get(self.toks[k - 3][1])
                if isinstance(val, Array):
                    return val.n
            if self.is_p(k - 3, "]") and (k - 3) in self.pairs:
                return self._count_elements(self.pairs[k - 3] + 1, k - 3)
            return 1
        if method == "from" and self.is_p(k - 2, ".") and self.is_id(k - 3, "Array"):
            if (
                self.is_p(k + 1, "{")
                and self.is_id(k + 2, "length")
                and self.is_p(k + 3, ":")
                and (k + 1) in self.pairs
            ):
                val = self.evaluate(k + 4, self.pairs[k + 1], env)
                if isinstance(val, float) and 0 <= val <= 1e7:
                    return int(val)
        return 1

    def cost_func(self, f: Function, args: list, env: dict, runs: float) -> dict[str, float]:
        if f.fid in self.active or self.call_depth >= CALL_DEPTH:
            return zero()
        bound = dict(env)
        for i, p in enumerate(f.params):
            if p is not None:
                bound[p] = args[i] if i < len(args) else None
        self.active.add(f.fid)
        self.call_depth += 1
        saved, self.current = self.current, f
        try:
            return self.cost_range(f.body[0], f.body[1], bound, f, runs)
        finally:
            self.current = saved
            self.call_depth -= 1
            self.active.discard(f.fid)

    def cost_range(self, a: int, b: int, env: dict, func: Function | None, runs: float) -> dict[str, float]:

        c = zero()
        self.steps += 1
        if self.steps > STEP_BUDGET or self.block_depth >= BLOCK_DEPTH:
            self.truncated = True
            return c
        self.block_depth += 1
        try:
            self._walk(a, b, dict(env), func, runs, c)
        finally:
            self.block_depth -= 1
        return c

    def _walk(self, a: int, b: int, env: dict, func: Function | None, runs: float, c: dict[str, float]) -> None:
        toks = self.toks
        k = a
        while k < b:
            t, v, _ = toks[k]
            f = self.func_at.get(k)
            if f is not None and f.end <= b + 1:
                if self.is_p(k - 1, "(") or self.is_p(k - 1, ","):
                    m = self.callback_runs(k, env)
                    add(c, self.cost_func(f, [None] * len(f.params), env, runs * m), m)
                k = max(f.end, k + 1)
                continue
            if t == "id" and v in ("const", "let", "var") and self.is_id(k + 1):
                self._declare(k + 1, b, env)
                k += 1
                continue
            if (
                t == "id"
                and self.is_p(k + 1, "=")
                and v in env
                and k > 0
                and toks[k - 1][0] == "p"
                and toks[k - 1][1] in (";", "{", "}", ")")
            ):
                e = self._expr_end(k + 2)
                val = self.evaluate(k + 2, e, env)
                env[v] = val if isinstance(val, (float, Array, Record, TypedArray)) else None
                k += 2
                continue
            if t == "id" and v == "for" and self.is_p(k + 1, "(") and (k + 1) in self.pairs:
                k = self._for(k, env, func, runs, c)
                continue
            if t == "id" and v == "while" and self.is_p(k + 1, "(") and (k + 1) in self.pairs:
                he = self.pairs[k + 1]
                ra, rb, nxt = self.body_range(he + 1)
                self._loop(k, ra, rb, dict(env), func, runs, DEFAULT_TRIPS, False, c)
                k = nxt
                continue
            if t == "id" and v == "do" and self.is_p(k + 1, "{") and (k + 1) in self.pairs:
                be = self.pairs[k + 1]
                self._loop(k, k + 2, be, dict(env), func, runs, DEFAULT_TRIPS, False, c)
                k = be + 1
                continue
            if t == "id" and v == "if" and self.is_p(k + 1, "(") and (k + 1) in self.pairs:
                k = self._if(k, env, func, runs, c)
                continue
            if t == "id" and self.is_p(k + 1, "(") and v not in KEYWORDS and (k + 1) in self.pairs:
                self._call(k, env, func, runs, c)
                k += 1
                continue
            if t == "p":
                if v in ARITH:
                    c["arith"] += 1
                elif v in ("**", "**="):
                    nxt = toks[k + 1] if k + 1 < len(toks) else None
                    small = nxt is not None and nxt[0] == "num" and number(nxt[1]) in (2.0, 3.0, 4.0)
                    c["pint" if small else "trans"] += 1
                elif v == "[" and k > 0:
                    pt, pv, _ = toks[k - 1]
                    if (pt == "p" and pv not in (")", "]", "}")) or (
                        pt == "id" and pv in ("return", "of", "in", "yield")
                    ):
                        c["alloc"] += 1
                    elif pt == "id" and k in self.pairs:
                        e = self.pairs[k]
                        if e + 1 < len(toks) and toks[e + 1][0] == "p" and toks[e + 1][1] in STORE_OPS:
                            val = env.get(pv)
                            if isinstance(val, TypedArray):
                                c["tstore" if val.site in self.texture_sites else "gstore"] += 1
                                source = (
                                    env.get(toks[e + 2][1]) if self.is_id(e + 2) and self.is_p(e + 3, "[") else None
                                )
                                if isinstance(source, TypedArray):
                                    self.copies.add((source.site, val.site))
                            elif not isinstance(val, Array) and not self.is_p(k - 2, "."):
                                c["astore"] += 1
                elif v == "{" and k > 0:
                    pt, pv, _ = toks[k - 1]
                    if (pt == "p" and pv in ("=", "(", ",", ":", "?", "[")) or (pt == "id" and pv == "return"):
                        c["alloc"] += 1
            k += 1

    def _declare(self, k: int, b: int, env: dict) -> None:

        while self.is_id(k) and k < b:
            name = self.toks[k][1]
            if self.is_p(k + 1, "="):
                e = self._expr_end(k + 2)
                if self.is_p(k + 2, "[") and self.pairs.get(k + 2) == e - 1:
                    env[name] = None if self.grown(name, e, b) else Array(self._count_elements(k + 3, e - 1))
                else:
                    val = self.evaluate(k + 2, e, env)
                    env[name] = val if isinstance(val, (float, Array, Record, TypedArray)) else None
            else:
                env[name] = None
                e = k + 1
            if not self.is_p(e, ","):
                return
            k = e + 1

    def _remembers(self, f: Function) -> bool:
        """Whether the function begins by looking up a result that it kept from an earlier call."""
        start, end = f.body[0], min(f.body[1], f.body[0] + 26)
        words = [token[1] for token in self.toks[start:end]]
        return _REMEMBERS.match(" ".join(words[1:] if words[:1] == ["{"] else words)) is not None

    def _call(self, k: int, env: dict, func: Function | None, runs: float, c: dict[str, float]) -> None:
        toks = self.toks
        v = toks[k][1]
        e = self.pairs[k + 1]
        if self.is_p(k - 1, "."):
            recv = toks[k - 2][1] if k >= 2 else ""
            if recv == "Math" and not self.is_p(k - 3, "."):
                c["trans" if v in TRANS else "mcheap"] += 1
            elif self.is_id(k - 2, "THREE") and self.is_id(k - 3, "new"):
                c["alloc"] += 1
                if v == "DataTexture":
                    spans = self.split_args(k + 2, e)
                    data = self.evaluate(*spans[0], env) if spans else None
                    if isinstance(data, TypedArray):
                        self.texture_sites.add(data.site)
            elif v == "set" and isinstance(env.get(recv), TypedArray) and not self.is_p(k - 3, "."):
                c["tstore" if env[recv].site in self.texture_sites else "gstore"] += 1
                source = env.get(toks[k + 2][1]) if self.is_id(k + 2) else None
                if isinstance(source, TypedArray):
                    self.copies.add((source.site, env[recv].site))
            else:
                c["meth"] += 1
            return
        if self.is_id(k - 1, "new"):
            c["alloc"] += 1
            return
        callee = self.resolve(v, func)
        if callee is None or callee.fid in self.active:
            c["meth"] += 1
            return
        args = [self.evaluate(x, y, env) for x, y in self.split_args(k + 2, e)]
        args = [x if isinstance(x, (float, Array, Record, TypedArray)) else None for x in args]
        if self._remembers(callee):  # its work is done once, each further call only looks the result up
            if k not in self.once:
                self.once[k] = zero()
                self.once[k] = self.cost_func(callee, args, env, 1.0)
            c["meth"] += 2
        else:
            add(c, self.cost_func(callee, args, env, runs))
        c["lcall"] += 1

    def _for(self, k: int, env: dict, func: Function | None, runs: float, c: dict[str, float]) -> int:
        he = self.pairs[k + 1]
        body_env = dict(env)
        trips, loop = self.loop_trips(k + 2, he, env, body_env)
        resolved = trips is not None
        ra, rb, nxt = self.body_range(he + 1)
        if loop is not None and trips <= UNROLL and self.unrolling == 0 and self.steps < STEP_BUDGET:
            whole = zero()
            self.unrolling += 1
            try:
                for i in range(trips):
                    if loop[0] == "range":
                        body_env[loop[1]] = loop[2] + i * loop[3]
                    else:
                        item = loop[2][i]
                        body_env[loop[1]] = item if isinstance(item, (float, Array, Record)) else None
                    add(whole, self.cost_range(ra, rb, body_env, func, runs))
            finally:
                self.unrolling -= 1
            whole["iters"] += trips
            self._settle(k, whole, 1, runs, trips, c)
            return nxt
        self._loop(k, ra, rb, body_env, func, runs, trips if resolved else DEFAULT_TRIPS, resolved, c)
        return nxt

    def _loop(
        self,
        k: int,
        ra: int,
        rb: int,
        body_env: dict,
        func: Function | None,
        runs: float,
        trips: int,
        resolved: bool,
        c: dict[str, float],
    ) -> None:

        one = self.cost_range(ra, rb, body_env, func, runs * (trips if resolved else 1))
        one["iters"] += 1
        if not resolved and one["tstore"] > 0:
            self.unresolved_px += 1
        self._settle(k, one, trips, runs, trips, c, resolved)

    def _settle(
        self,
        k: int,
        body: dict[str, float],
        times: int,
        runs: float,
        trips: int,
        c: dict[str, float],
        resolved: bool = True,
    ) -> None:

        passes = runs * trips
        if not resolved:
            for key in KEYS:
                c[key] += body[key] * times
                c["p_" + key] += body["p_" + key]
            c["px"] += body["px"]
            return
        if passes >= PIXELS_MIN and body["tstore"] > 0:
            self.loops.append(
                (
                    k,
                    passes,
                    weighted(body) * times / max(1, trips),
                    self.current.name if self.current is not None else None,
                )
            )
            for key in KEYS:
                c[key] += body[key] * times
                c["p_" + key] += body[key] * times
            c["px"] += trips
            return
        add(c, body, times)

    def _if(self, k: int, env: dict, func: Function | None, runs: float, c: dict[str, float]) -> int:
        ce = self.pairs[k + 1]
        cond = self.condition(k + 2, ce, env)
        add(c, self.cost_range(k + 2, ce, env, func, runs))
        ta, tb, te = self.body_range(ce + 1)
        share = 1.0 if cond is True else 0.0 if cond is False else IF_SHARE
        if share:
            add(c, self.cost_range(ta, tb, env, func, runs * share), share)
        nxt = te
        if self.is_id(te, "else"):
            ea, eb, ee = self.body_range(te + 1)
            other = 1.0 - share if cond is not None else IF_SHARE
            if self.is_id(te + 1, "if"):
                ea, eb = te + 1, ee
            if other:
                add(c, self.cost_range(ea, eb, env, func, runs * other), other)
            nxt = ee
        return nxt

    def top(self) -> Function | None:
        for name in ("generate", "__asset404"):
            for f in self.funcs:
                if f.name == name and f.parent is None:
                    return f
        return None

    def top_env(self) -> dict:
        env: dict = {}
        k, n = 0, len(self.toks)
        while k < n:
            f = self.func_at.get(k)
            if f is not None:
                k = max(f.end, k + 1)
                continue
            t, v, _ = self.toks[k]
            if t == "id" and v in ("const", "let", "var") and self.is_id(k + 1):
                self._declare(k + 1, n, env)
                k += 1
                continue
            if t == "p" and v == "{" and k in self.pairs:
                k = self.pairs[k] + 1
                continue
            k += 1
        return env
