"""Works out the values of simple expressions."""

from __future__ import annotations

import math

from .javascript import CALL_DEPTH, EXPR_DEPTH, TYPED, Array, Function, Record, TypedArray, Unknown, number
from .reader import Reader


class Values(Reader):
    """Works out numbers, arrays and objects without running the module."""

    def evaluate(self, a: int, b: int, env: dict):
        if a >= b:
            return None
        if self.expr_depth >= EXPR_DEPTH:
            return None
        self.expr_depth += 1
        try:
            return self._evaluate(a, b, env)
        except (Unknown, IndexError, KeyError, ZeroDivisionError, OverflowError, ValueError, TypeError):
            return None
        finally:
            self.expr_depth -= 1

    def _evaluate(self, a: int, b: int, env: dict):
        depth, q, c, nest = 0, None, None, 0
        for k in range(a, b):
            t, v, _ = self.toks[k]
            if t == "p" and v in ("(", "[", "{"):
                depth += 1
            elif t == "p" and v in (")", "]", "}"):
                depth -= 1
            elif depth == 0 and t == "p" and v == "?":
                if q is None:
                    q = k
                else:
                    nest += 1
            elif depth == 0 and t == "p" and v == ":" and q is not None:
                if nest:
                    nest -= 1
                else:
                    c = k
                    break
        if q is not None and c is not None:
            cond = self.condition(a, q, env)
            x, y = self.evaluate(q + 1, c, env), self.evaluate(c + 1, b, env)
            if cond is True:
                return x
            if cond is False:
                return y
            if isinstance(x, float) and isinstance(y, float):
                return max(x, y)
            return None
        depth = 0
        for k in range(a, b):
            t, v, _ = self.toks[k]
            if t == "p" and v in ("(", "[", "{"):
                depth += 1
            elif t == "p" and v in (")", "]", "}"):
                depth -= 1
            elif (
                depth == 0 and t == "p" and v in ("===", "==", "!==", "!=", "<", "<=", ">", ">=", "&&", "||", "??", "!")
            ):
                cond = self.condition(a, b, env)
                return None if cond is None else (1.0 if cond else 0.0)
        val, k = self._add(a, b, env)
        return val if k == b else None

    def condition(self, a: int, b: int, env: dict):
        depth = 0
        for k in range(a, b):
            t, v, _ = self.toks[k]
            if t == "p" and v in ("(", "[", "{"):
                depth += 1
            elif t == "p" and v in (")", "]", "}"):
                depth -= 1
            elif depth == 0 and t == "p" and v in ("&&", "||", "??"):
                return None
        depth = 0
        for k in range(a, b):
            t, v, _ = self.toks[k]
            if t == "p" and v in ("(", "[", "{"):
                depth += 1
            elif t == "p" and v in (")", "]", "}"):
                depth -= 1
            elif depth == 0 and t == "p" and v in ("===", "==", "!==", "!=", "<", "<=", ">", ">="):
                x, y = self.evaluate(a, k, env), self.evaluate(k + 1, b, env)
                if not (isinstance(x, float) and isinstance(y, float)):
                    return None
                return {
                    "===": x == y,
                    "==": x == y,
                    "!==": x != y,
                    "!=": x != y,
                    "<": x < y,
                    "<=": x <= y,
                    ">": x > y,
                    ">=": x >= y,
                }[v]
        neg = self.is_p(a, "!")
        val = self.evaluate(a + 1 if neg else a, b, env)
        if isinstance(val, float):
            return (val == 0) if neg else (val != 0)
        return None

    def _add(self, k, b, env):
        val, k = self._mul(k, b, env)
        while k < b and self.toks[k][0] == "p" and self.toks[k][1] in ("+", "-"):
            op = self.toks[k][1]
            rhs, k = self._mul(k + 1, b, env)
            if not (isinstance(val, float) and isinstance(rhs, float)):
                raise Unknown
            val = val + rhs if op == "+" else val - rhs
        return val, k

    def _mul(self, k, b, env):
        val, k = self._pow(k, b, env)
        while k < b and self.toks[k][0] == "p" and self.toks[k][1] in ("*", "/", "%", "|", "&", "<<", ">>", ">>>"):
            op = self.toks[k][1]
            rhs, k = self._pow(k + 1, b, env)
            if not (isinstance(val, float) and isinstance(rhs, float)):
                raise Unknown
            if op == "*":
                val = val * rhs
            elif op == "/":
                val = val / rhs
            elif op == "%":
                val = math.fmod(val, rhs)
            elif op in ("|", "&", "<<", ">>", ">>>"):
                x, y = int(val), int(rhs)
                val = float(
                    x | y if op == "|" else x & y if op == "&" else x << (y & 31) if op == "<<" else x >> (y & 31)
                )
        return val, k

    def _pow(self, k, b, env):
        base, k = self._unary(k, b, env)
        if k < b and self.is_p(k, "**"):
            exp, k = self._pow(k + 1, b, env)
            if not (isinstance(base, float) and isinstance(exp, float)):
                raise Unknown
            return float(base**exp), k
        return base, k

    def _unary(self, k, b, env):
        if self.is_p(k, "-"):
            v, k = self._unary(k + 1, b, env)
            if not isinstance(v, float):
                raise Unknown
            return -v, k
        if self.is_p(k, "+"):
            return self._unary(k + 1, b, env)
        return self._postfix(k, b, env)

    def _postfix(self, k, b, env):
        t, v, _ = self.toks[k]
        if t == "num":
            val = number(v)
            if val is None:
                raise Unknown
            return val, k + 1
        if t == "p" and v == "(":
            e = self.pairs[k]
            if e >= b:
                raise Unknown
            self.expr_depth += 1
            try:
                if self.expr_depth >= EXPR_DEPTH:
                    raise Unknown
                val, kk = self._add(k + 1, e, env)
            finally:
                self.expr_depth -= 1
            if kk != e:
                raise Unknown
            return val, e + 1
        if t == "p" and v == "[":
            e = self.pairs[k]
            return self._member(self._array(k + 1, e, env), e + 1, b, env)
        if t == "p" and v == "{" and k in self.pairs:
            e = self.pairs[k]
            return self._object(k + 1, e, env), e + 1
        if t == "id":
            if v in ("true", "false"):
                return (1.0 if v == "true" else 0.0), k + 1
            if v == "new" and self.is_id(k + 1) and self.toks[k + 1][1] in TYPED and self.is_p(k + 2, "("):
                e = self.pairs[k + 2]
                size = self.evaluate(k + 3, e, env) if e > k + 3 else None
                return TypedArray(size if isinstance(size, float) and 0 <= size <= 1e9 else None, k), e + 1
            if v == "Math" and self.is_p(k + 1, ".") and self.is_id(k + 2):
                fn = self.toks[k + 2][1]
                if fn == "PI" and not self.is_p(k + 3, "("):
                    return math.pi, k + 3
                if self.is_p(k + 3, "("):
                    e = self.pairs[k + 3]
                    args = [self.evaluate(x, y, env) for x, y in self.split_args(k + 4, e)]
                    if not args or any(not isinstance(x, float) for x in args):
                        raise Unknown
                    table = {
                        "floor": math.floor,
                        "ceil": math.ceil,
                        "round": lambda x: math.floor(x + 0.5),
                        "max": max,
                        "min": min,
                        "sqrt": math.sqrt,
                        "abs": abs,
                        "trunc": math.trunc,
                        "pow": lambda x, y: x**y,
                    }
                    if fn not in table:
                        raise Unknown
                    return float(table[fn](*args)), e + 1
                raise Unknown
            if v in env:
                val = env[v]
                if val is None or self.is_p(k + 1, "("):
                    raise Unknown
                return self._member(val, k + 1, b, env)
            if self.is_p(k + 1, "(") and (k + 1) in self.pairs and not self.is_p(k - 1, "."):
                callee = self.resolve(v, self.current)
                if callee is not None:
                    e = self.pairs[k + 1]
                    args = [self.evaluate(x, y, env) for x, y in self.split_args(k + 2, e)]
                    val = self.return_value(callee, args)
                    if val is None:
                        raise Unknown
                    return self._member(val, e + 1, b, env)
            raise Unknown
        raise Unknown

    def _array(self, a: int, b: int, env: dict) -> Array:
        spans = self.split_args(a, b) if a < b else []
        if len(spans) > 64 or any(self.is_p(x, "...") for x, _ in spans):
            return Array(len(spans))
        items = []
        for x, y in spans:
            val = self.evaluate(x, y, env)
            items.append(val if isinstance(val, (float, Array, Record)) else None)
        return Array(len(spans), items)

    def _object(self, a: int, b: int, env: dict) -> Record:
        props = {}
        for x, y in (self.split_args(a, b) if a < b else []):
            t, v, _ = self.toks[x]
            if t in ("id", "str", "num") and self.is_p(x + 1, ":"):
                key = v.strip("\"'") if t == "str" else v
                val = self.evaluate(x + 2, y, env)
                props[key] = val if isinstance(val, (float, Array, Record)) else None
            elif t == "id" and x + 1 == y:
                val = env.get(v)
                props[v] = val if isinstance(val, (float, Array, Record)) else None
        return Record(props)

    def _member(self, val, k: int, b: int, env: dict):

        while k < b:
            if self.is_p(k, ".") and self.is_id(k + 1):
                name = self.toks[k + 1][1]
                if name == "length" and isinstance(val, Array):
                    val = float(val.n)
                elif name == "length" and isinstance(val, TypedArray) and val.n is not None:
                    val = val.n
                elif isinstance(val, Record) and name in val.props and val.props[name] is not None:
                    val = val.props[name]
                else:
                    raise Unknown
                k += 2
            elif self.is_p(k, "[") and k in self.pairs and isinstance(val, Array) and val.items is not None:
                e = self.pairs[k]
                i = self.evaluate(k + 1, e, env)
                if not isinstance(i, float) or i != int(i) or not 0 <= i < len(val.items) or val.items[int(i)] is None:
                    raise Unknown
                val = val.items[int(i)]
                k = e + 1
            elif self.is_p(k, ".") or self.is_p(k, "[") or self.is_p(k, "(") or self.is_p(k, "?."):
                raise Unknown
            else:
                break
        return val, k

    def return_value(self, f: Function, args: list):

        if f.fid in self.active or self.call_depth >= CALL_DEPTH or self.expr_depth + 4 >= EXPR_DEPTH:
            return None
        key = (f.fid, tuple(a if isinstance(a, float) else None for a in args))
        if all(a is None or isinstance(a, float) for a in args) and key in self.returns:
            return self.returns[key]
        env = dict(self.globals)
        for i, p in enumerate(f.params):
            if p is not None:
                env[p] = args[i] if i < len(args) and isinstance(args[i], (float, Array, Record, TypedArray)) else None
        saved, self.current = self.current, f
        self.active.add(f.fid)
        self.call_depth += 1
        self.expr_depth += 4
        found = None
        try:
            if f.expr:
                found = self.evaluate(f.body[0], f.body[1], env)
            else:
                k, b = f.body
                while k < b:
                    g = self.func_at.get(k)
                    if g is not None:
                        k = max(g.end, k + 1)
                        continue
                    t, v, _ = self.toks[k]
                    if t == "id" and v in ("const", "let", "var") and self.is_id(k + 1):
                        self._declare(k + 1, b, env)
                    elif t == "id" and v == "return":
                        found = self.evaluate(
                            k + 1,
                            self._plain_end(k + 1) - (1 if self.is_p(self._plain_end(k + 1) - 1, ";") else 0),
                            env,
                        )
                        break
                    elif t == "p" and v == "{" and k in self.pairs:
                        k = self.pairs[k] + 1
                        continue
                    k += 1
        finally:
            self.expr_depth -= 4
            self.call_depth -= 1
            self.active.discard(f.fid)
            self.current = saved
        found = found if isinstance(found, (float, Array, Record)) else None
        if all(a is None or isinstance(a, float) for a in args):
            self.returns[key] = found
        return found
