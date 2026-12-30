"""Functions, blocks and arguments in a list of tokens."""

from __future__ import annotations

from .javascript import BLOCK_DEPTH, Function, tokens_of


class Reader:
    """A module as tokens, with its brackets and functions."""

    def __init__(self, src: str) -> None:
        self.toks = tokens_of(src)
        self.pairs = self._pairs()
        self.funcs: list[Function] = []
        self.func_at: dict[int, Function] = {}
        self._find_functions()
        self.declared: dict[int, dict[str, Function]] = {}
        for f in self.funcs:
            if f.name is not None:
                self.declared.setdefault(f.parent.fid if f.parent is not None else -1, {}).setdefault(f.name, f)
        self.active: set[int] = set()
        self.unrolling = 0
        self.steps = 0
        self.call_depth = 0
        self.block_depth = 0
        self.expr_depth = 0
        self.truncated = False
        self.returns: dict = {}
        self.texture_sites: set[int] = set()
        self.copies: set[tuple[int, int]] = set()
        self.globals: dict = {}
        self.current: Function | None = None
        self.loops: list[tuple[int, float, float, str | None]] = []
        self.once: dict[int, dict[str, float]] = {}  # work of functions that keep their result, by place of the call
        self.unresolved_px = 0

    def _pairs(self) -> dict[int, int]:
        pairs, stack = {}, []
        for k, (t, v, _) in enumerate(self.toks):
            if t == "p" and v in ("(", "[", "{"):
                stack.append(k)
            elif t == "p" and v in (")", "]", "}") and stack:
                o = stack.pop()
                pairs[o] = k
                pairs[k] = o
        return pairs

    def is_p(self, k: int, v: str) -> bool:
        return 0 <= k < len(self.toks) and self.toks[k][0] == "p" and self.toks[k][1] == v

    def is_id(self, k: int, v: str | None = None) -> bool:
        return 0 <= k < len(self.toks) and self.toks[k][0] == "id" and (v is None or self.toks[k][1] == v)

    def _params(self, a: int, b: int) -> list[str | None]:
        out: list[str | None] = []
        k, depth, cur, first = a, 0, None, True
        while k < b:
            t, v, _ = self.toks[k]
            if t == "p" and v in ("(", "[", "{"):
                if depth == 0 and first:
                    cur = None
                depth += 1
                first = False
            elif t == "p" and v in (")", "]", "}"):
                depth -= 1
            elif t == "p" and v == "," and depth == 0:
                out.append(cur)
                cur, first = None, True
            elif first and depth == 0 and t == "id":
                cur, first = v, False
            elif not (first and t == "p" and v == "..."):
                first = False if depth == 0 and t != "p" else first
            k += 1
        if a < b:
            out.append(cur)
        return out

    def _expr_end(self, k: int) -> int:
        depth = 0
        while k < len(self.toks):
            t, v, _ = self.toks[k]
            if t == "p" and v in ("(", "[", "{"):
                depth += 1
            elif t == "p" and v in (")", "]", "}"):
                if depth == 0:
                    return k
                depth -= 1
            elif t == "p" and v in (",", ";") and depth == 0:
                return k
            k += 1
        return k

    def _name_before(self, start: int) -> str | None:
        if (self.is_p(start - 1, "=") or self.is_p(start - 1, ":")) and self.is_id(start - 2):
            return self.toks[start - 2][1]
        return None

    def _find_functions(self) -> None:
        toks = self.toks
        for k, (t, v, _) in enumerate(toks):
            if t == "id" and v == "function":
                j = k + 1
                if self.is_p(j, "*"):
                    j += 1
                name = None
                if self.is_id(j):
                    name = toks[j][1]
                    j += 1
                if not self.is_p(j, "(") or j not in self.pairs:
                    continue
                pe = self.pairs[j]
                if not self.is_p(pe + 1, "{") or (pe + 1) not in self.pairs:
                    continue
                be = self.pairs[pe + 1]
                f = Function(
                    len(self.funcs),
                    name if name is not None else self._name_before(k),
                    self._params(j + 1, pe),
                    k,
                    be + 1,
                    (pe + 2, be),
                    False,
                )
                self.funcs.append(f)
                self.func_at[k] = f
            elif t == "p" and v == "=>":
                if self.is_p(k - 1, ")") and (k - 1) in self.pairs:
                    ps = self.pairs[k - 1]
                    params = self._params(ps + 1, k - 1)
                    start = ps
                elif self.is_id(k - 1):
                    params = [toks[k - 1][1]]
                    start = k - 1
                else:
                    continue
                if self.is_id(start - 1, "async"):
                    start -= 1
                if self.is_p(k + 1, "{") and (k + 1) in self.pairs:
                    be = self.pairs[k + 1]
                    body, expr, end = (k + 2, be), False, be + 1
                else:
                    ee = self._expr_end(k + 1)
                    body, expr, end = (k + 1, ee), True, ee
                f = Function(len(self.funcs), self._name_before(start), params, start, end, body, expr)
                self.funcs.append(f)
                self.func_at[start] = f
        spans = sorted(self.funcs, key=lambda f: (f.start, -f.end))
        stack: list[Function] = []
        for f in spans:
            while stack and not (stack[-1].body[0] <= f.start and f.end <= stack[-1].body[1] + 1):
                stack.pop()
            f.parent = stack[-1] if stack else None
            stack.append(f)

    def resolve(self, name: str, where: Function | None) -> Function | None:
        f = where
        while True:
            hit = self.declared.get(f.fid if f is not None else -1, {}).get(name)
            if hit is not None:
                return hit
            if f is None:
                return None
            f = f.parent

    def split_args(self, a: int, b: int) -> list[tuple[int, int]]:
        out, depth, s = [], 0, a
        for k in range(a, b):
            t, v, _ = self.toks[k]
            if t == "p" and v in ("(", "[", "{"):
                depth += 1
            elif t == "p" and v in (")", "]", "}"):
                depth -= 1
            elif t == "p" and v == "," and depth == 0:
                out.append((s, k))
                s = k + 1
        if s < b:
            out.append((s, b))
        return out

    def _count_elements(self, a: int, b: int) -> int:
        if a >= b:
            return 0
        return len(self.split_args(a, b))

    def stmt_end(self, k: int) -> int:

        if self.is_p(k, "{") and k in self.pairs:
            return self.pairs[k] + 1
        if (self.is_id(k, "for") or self.is_id(k, "while") or self.is_id(k, "if")) and (k + 1) in self.pairs:
            pe = self.pairs[k + 1]
            e = self.stmt_end(pe + 1) if self.block_depth < BLOCK_DEPTH else self._plain_end(pe + 1)
            if self.is_id(k, "if") and self.is_id(e, "else"):
                e = self.stmt_end(e + 1) if self.block_depth < BLOCK_DEPTH else self._plain_end(e + 1)
            return e
        return self._plain_end(k)

    def _plain_end(self, k: int) -> int:
        depth = 0
        while k < len(self.toks):
            t, v, _ = self.toks[k]
            if t == "p" and v in ("(", "[", "{"):
                depth += 1
            elif t == "p" and v in (")", "]", "}"):
                if depth == 0:
                    return k
                depth -= 1
            elif t == "p" and v == ";" and depth == 0:
                return k + 1
            k += 1
        return k

    def body_range(self, bs: int) -> tuple[int, int, int]:

        if self.is_p(bs, "{") and bs in self.pairs:
            return bs + 1, self.pairs[bs], self.pairs[bs] + 1
        se = self.stmt_end(bs)
        return bs, se, se

    def split_semis(self, a: int, b: int) -> list[tuple[int, int]]:
        parts, depth, s = [], 0, a
        for k in range(a, b):
            t, v, _ = self.toks[k]
            if t == "p" and v in ("(", "[", "{"):
                depth += 1
            elif t == "p" and v in (")", "]", "}"):
                depth -= 1
            elif t == "p" and v == ";" and depth == 0:
                parts.append((s, k))
                s = k + 1
        parts.append((s, b))
        return parts
