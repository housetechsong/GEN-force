"""What numbers, vectors and matrices an expression can hold."""

from __future__ import annotations

import itertools
import math
import re

from .cases import AXES, COMPOUND, DECLARATION, EDIT_ALTERNATIVES, MATRIX_SETS, NO_AXES, SET_MADE, TERM, VECTOR_READS
from .text import KEYWORDS, NAME, Function, Span


class Values:
    """What numbers, vectors and matrices an expression can hold."""

    def single_value(self, func: Function, name: str) -> Span | None:

        key = (id(func), name)
        if key not in self._single:
            value = super().single_value(func, name)
            if value is not None and (self.uses(func, name, COMPOUND) or self.stepped(func, name)):
                value = None
            self._single[key] = value
        return self._single[key]

    def constant(self, name: str, depth: int) -> float | None:

        if re.search(r"(?:\+\+|--)\s*" + re.escape(name) + r"(?![\w$])", self.code):
            return None
        return super().constant(name, depth)

    def values(self, func: Function, start: int, end: int, calls: dict, depth: int = 0) -> set[float] | None:

        start, end = self.trim(start, end)
        if start >= end:
            return None
        value = self.number(self.text[start:end])
        if value is not None:
            return {round(value, 9)}
        if depth >= 4:
            return None
        code = self.code
        if code[start] == "(" and self.pairs.get(start) == end - 1:
            return self.values(func, start + 1, end - 1, calls, depth + 1)
        ask = self.top_question(start, end)
        if ask is not None:
            colon = self.ternary(ask + 1, end)
            if colon is None:
                return None
            a = self.values(func, ask + 1, colon, calls, depth + 1)
            b = self.values(func, colon + 1, end, calls, depth + 1)
            return a | b if a is not None and b is not None else None
        word = code[start:end]
        if re.fullmatch(NAME, word):
            scope = self.owner(self.innermost(start) if func is None else func, word)
            if word in scope.params:
                index = scope.params.index(word)
                found: set[float] = set()
                for caller, args in calls.get(id(scope), ()):
                    if index < len(args):
                        got = self.values(caller, *args[index], calls, depth + 1)
                    elif scope.defaults[index] is not None:
                        got = self.values(scope, *scope.defaults[index], calls, depth + 1)
                    else:
                        got = None
                    if got is None:
                        return None
                    found |= got
                return found or None
            single = self.single_value(scope, word)
            return self.values(scope, *single, calls, depth + 1) if single is not None else None
        pieces, last = [], start
        for match in re.finditer(r"(?<![\w$.])" + NAME + r"(?![\w$])", code[start:end]):
            k, name = start + match.start(), match.group()
            after = self.next(k + len(name))
            if name in KEYWORDS or (after < end and code[after] in ".(["):
                continue
            if name == "Math" or self.text[k : k + len(name)] in ("PI", "E"):
                continue
            got = self.values(func, k, k + len(name), calls, depth + 1)
            if got is None or len(got) != 1:
                return None
            pieces += [self.text[last:k], "(" + repr(next(iter(got))) + ")"]
            last = k + len(name)
        if not pieces:
            return None
        value = self.number("".join(pieces) + self.text[last:end])
        return {round(value, 9)} if value is not None else None

    def triples(self, func: Function, spans: list[Span], calls: dict) -> list[tuple[float, float, float]] | None:
        if len(spans) != 3:
            return None
        got = [self.values(func, *span, calls) for span in spans]
        if any(g is None for g in got) or math.prod(len(g) for g in got) > EDIT_ALTERNATIVES:
            return None
        return [tuple(t) for t in itertools.product(*got)]

    def matrix_factors(
        self,
        func: Function,
        start: int,
        end: int,
        calls: dict,
        depth: int = 0,
        within: Span | None = None,
        at: int | None = None,
    ):

        start, end = self.trim(start, end)
        code = self.code
        name = code[start:end]
        if re.fullmatch(NAME, name) and name not in KEYWORDS:
            return self.matrix_variable(func, name, calls, depth, within, start if at is None else at)
        found = []
        head = re.compile(r"(" + NAME + r")\s*\.\s*clone\s*\(\s*\)").match(code, start)
        if head and head.group(1) not in KEYWORDS:
            found.append(self.matrix_variable(func, head.group(1), calls, depth, None, start))
        for match in re.finditer(
            r"\.\s*(makeScale|compose|scale|multiply|premultiply|multiplyMatrices)\s*\(", code[start:end]
        ):
            opened = start + match.end() - 1
            if self.opener(opened - 1) is not None and self.opener(opened - 1) >= start:
                continue
            if match.group(1) in ("makeScale", "compose", "scale"):
                found.append(self.matrix_call(func, match.group(1), opened, calls))
            else:
                found += [
                    self.matrix_factors(func, *span, calls, depth + 1, at=span[0]) for span in self.args(opened) or []
                ]
        if "unknown" in found:
            return "unknown"
        return self.product([f for f in found if f])

    def matrix_call(self, func: Function, method: str, opened: int, calls: dict):

        args = self.args(opened)
        if not args:
            return None
        if method == "makeScale":
            scope, spans = func, args if len(args) == 3 else None
        else:
            vector = self.vector(func, *args[-1]) if len(args) == (3 if method == "compose" else 1) else None
            scope, spans = vector if vector else (func, None)
        triple = self.triples(scope, spans, calls) if spans else None
        return "unknown" if triple is None else triple

    def matrix_variable(self, func: Function, name: str, calls: dict, depth: int, within: Span | None, at: int):
        if depth >= 3:
            return None
        code, scope = self.code, self.owner(func, name)
        if name in scope.params and calls.get(id(scope)):
            index, found = scope.params.index(name), []
            for caller, args in calls[id(scope)]:
                got = self.matrix_factors(caller, *args[index], calls, depth + 1) if index < len(args) else None
                if got == "unknown":
                    return got
                found += got or [(1.0, 1.0, 1.0)]
            return [tuple(t) for t in dict.fromkeys(found)] if any(t != (1.0, 1.0, 1.0) for t in found) else None
        sets = [*self.uses(scope, name, r"\s*=(?![=>])"), *self.uses(scope, name, MATRIX_SETS)]
        if within is not None and any(within[0] <= m.start() < within[1] for m in sets):
            sets = [m for m in sets if within[0] <= m.start() < within[1]]
        sets = sorted((m for m in sets if m.start() < at), key=lambda m: m.start()) or sorted(
            sets, key=lambda m: m.start()
        )
        steps = []
        for match in sets:
            if code[match.end() - 1] == "=":
                piece = (match.end(), self.expression_end(match.end()))
                steps.append((True, self.matrix_factors(scope, *piece, calls, depth + 1, at=piece[0])))
                continue
            method = re.compile(r"\s*\.\s*(" + NAME + r")\s*\(").match(code, match.end())
            if method is None:
                continue
            word, opened = method.group(1), method.end() - 1
            if word in ("makeScale", "compose"):
                steps.append((True, self.matrix_call(scope, word, opened, calls)))
            elif word == "scale":
                steps.append((False, self.matrix_call(scope, word, opened, calls)))
            elif word in ("multiply", "premultiply", "multiplyMatrices", "copy"):
                parts = [
                    self.matrix_factors(scope, *span, calls, depth + 1, at=span[0]) for span in self.args(opened) or []
                ]
                steps.append(
                    (
                        word in ("multiplyMatrices", "copy"),
                        "unknown" if "unknown" in parts else self.product([p for p in parts if p]),
                    )
                )
            elif word == "invert":
                steps.append((False, "invert"))
            elif word == "makeShear":
                steps.append((True, "unknown"))
            elif word != "setPosition":
                steps.append((True, None))
        last = max((i for i, (replaces, _) in enumerate(steps) if replaces), default=0)
        found: list = []
        for _, factors in steps[last:]:
            if factors == "unknown":
                return factors
            if factors == "invert":
                found = [
                    [tuple(1.0 / v if v else 0.0 for v in triple) for triple in alternatives] for alternatives in found
                ]
            elif factors:
                found.append(factors)
        return self.product(found)

    @staticmethod
    def product(found: list):

        if not found:
            return None
        product = [(1.0, 1.0, 1.0)]
        for alternatives in found:
            product = [tuple(round(a * b, 9) for a, b in zip(p, alt)) for p in product for alt in alternatives]
            product = list(dict.fromkeys(product))[:EDIT_ALTERNATIVES]
        return None if product == [(1.0, 1.0, 1.0)] else product

    def linear(self, start: int, end: int, env: dict, ctx: dict) -> dict | None:

        code, tokens, k = self.code, [], start
        end = self.trim(start, end)[1]
        while k < end:
            match = TERM.match(code, k)
            if match is None or match.end() == k:
                if not code[k:end].strip():
                    break
                return None
            kind = match.lastgroup
            tokens.append((kind, re.sub(r"\s+", "", match.group(kind)), match.start(kind), match.end(kind)))
            k = match.end()
        at = [0]

        def peek():
            return tokens[at[0]] if at[0] < len(tokens) else (None, None, end, end)

        def take():
            at[0] += 1
            return tokens[at[0] - 1]

        def flat(value):
            return all(key == "c" or abs(v) < 1e-12 for key, v in value.items())

        def times(value, s):
            return {key: v * s for key, v in value.items()}

        def plus(a, b, sign):
            return {key: a.get(key, 0.0) + sign * b.get(key, 0.0) for key in set(a) | set(b)}

        def expression():
            value = term()
            while peek()[1] in ("+", "-"):
                sign = 1.0 if take()[1] == "+" else -1.0
                value = plus(value, term(), sign)
            return value

        def term():
            value = unary()
            while peek()[1] in ("*", "/", "%"):
                op, right = take()[1], unary()
                if op == "*" and flat(right):
                    value = times(value, right.get("c", 0.0))
                elif op == "*" and flat(value):
                    value = times(right, value.get("c", 0.0))
                elif (
                    op == "/" and flat(right) and (math.isnan(right.get("c", 0.0)) or abs(right.get("c", 0.0)) > 1e-12)
                ):
                    value = times(value, math.nan if math.isnan(right["c"]) else 1.0 / right["c"])
                else:
                    raise ValueError
            return value

        def unary():
            if peek()[1] in ("-", "+"):
                sign = take()[1]
                inner = unary()
                return times(inner, -1.0) if sign == "-" else inner
            value = atom()
            if peek()[1] == "**":
                raise ValueError
            return value

        def skip_to(close):
            while at[0] < len(tokens) and tokens[at[0]][2] <= close:
                at[0] += 1

        def atom():
            kind, text, a, b = take()
            if kind == "num":
                return {"c": float(int(text, 16)) if text[:2] in ("0x", "0X") else float(text)}
            if text == "(":
                value = expression()
                if take()[1] != ")":
                    raise ValueError
                return value
            if kind != "name":
                raise ValueError
            following = peek()
            if following[1] in ("(", "["):
                opened = following[2]
                close = self.pairs.get(opened)
                if close is None:
                    raise ValueError
                skip_to(close)
                axis = (
                    self.coordinate(a, text, opened, close, ctx)
                    if following[1] == "("
                    else self.element(text, opened, close, ctx)
                )
                if axis is not None:
                    return {AXES[axis]: 1.0}
                if following[1] == "(":
                    got = self.values(ctx["func"], a, close + 1, ctx["calls"])
                    if got is not None and len(got) == 1:
                        return {"c": next(iter(got))}
                    if not self.mentions_vertex(opened, close, env, ctx):
                        return {"c": math.nan}
                raise ValueError
            if text in env:
                value = self.force(env, text, ctx)
                if value is None:
                    raise ValueError
                return dict(value)
            head, _, tail = text.rpartition(".")
            if head and head + ".#" in env and tail in AXES:
                value = env[head + ".#"].get(tail)
                if value is None:
                    raise ValueError
                return dict(value)
            got = self.values(ctx["func"], a, b, ctx["calls"])
            if got is not None and len(got) == 1:
                return {"c": next(iter(got))}
            if "." in text and text.split(".", 1)[0] in env:
                raise ValueError
            return {"c": math.nan}

        try:
            value = expression()
        except (ValueError, IndexError, ZeroDivisionError, OverflowError):
            return None
        return value if at[0] == len(tokens) else None

    def force(self, env: dict, name: str, ctx: dict) -> dict | None:

        value = env[name]
        if isinstance(value, tuple):
            _, start, end, known = value
            value = env[name] = self.linear(start, end, known, ctx)
        return value

    def element(self, text: str, opened: int, close: int, ctx: dict) -> int | None:

        if text not in ctx["arrays"]:
            return None
        inner, index = re.sub(r"\s+", "", self.code[opened + 1 : close]), re.escape(ctx["index"])
        bases = "".join("|" + re.escape(base) for base in ctx.get("bases", ()))
        found = re.fullmatch(r"(?:" + index + r"\*3|3\*" + index + bases + r")(?:\+([012]))?", inner)
        if found:
            return int(found.group(1) or 0)
        if ctx["stride"]:
            found = re.fullmatch(index + r"(?:\+([012]))?", inner)
            if found and ctx["offset"] + int(found.group(1) or 0) < 3:
                return ctx["offset"] + int(found.group(1) or 0)
        return None

    @staticmethod
    def axis_factor(form: dict | None, axis: int) -> tuple[float | None, str]:

        if form is None:
            return None, "remap"
        own = AXES[axis]
        if any(key not in ("c", own) and (v != v or abs(v) > 1e-12) for key, v in form.items()):
            return None, "remap"
        k = form.get(own, 0.0)
        if k != k:
            return None, "unresolved"
        return (k, "") if abs(k) > 1e-12 else (None, "remap")

    @staticmethod
    def combine(current: dict | None, op: str, value: dict | None) -> dict | None:
        if value is None:
            return None
        if op == "=":
            return dict(value)
        if current is None:
            return None
        if op in ("*=", "/=") and all(k == "c" or abs(v) < 1e-12 for k, v in value.items()):
            s = value.get("c", 0.0)
            if op == "/=":
                if abs(s) < 1e-12:
                    return None
                s = 1.0 / s
            return {k: v * s for k, v in current.items()}
        if op in ("+=", "-="):
            sign = 1.0 if op == "+=" else -1.0
            return {k: current.get(k, 0.0) + sign * value.get(k, 0.0) for k in set(current) | set(value)}
        return None

    def declarators(self, lo: int, hi: int) -> list[Span]:
        out, start, k, code = [], lo, lo, self.code
        while k < hi:
            c = code[k]
            if c in "([{" and k in self.pairs:
                k = self.pairs[k] + 1
                continue
            if c in ",;":
                out.append(self.trim(start, k))
                start = k + 1
                if c == ";":
                    return [span for span in out if span[0] < span[1]]
            k += 1
        out.append(self.trim(start, hi))
        return [span for span in out if span[0] < span[1]]

    def declared(self, func: Function) -> bool:

        head = self.header(func)
        if head is None:
            return True
        before = self.prev(head - 1)
        return before < 0 or self.code[before] not in "(,"

    def is_set(self, name: str, k: int) -> bool:
        scope = self.owner(self.innermost(k), name)
        single = self.single_value(scope, name)
        if single is not None:
            return bool(SET_MADE.match(self.code, self.next(single[0])))
        return bool(re.search(r"(?<![\w$.])" + re.escape(name) + r"\s*=\s*" + SET_MADE.pattern, self.code))

    def vector_chain(self, name: str, k: int, s1: int, conds: list, env: dict, ctx: dict) -> None:

        code = self.code
        if conds:
            env[name + ".#"] = dict(NO_AXES)
            return
        vec, first = dict(env.get(name + ".#", NO_AXES)), True
        while True:
            match = re.compile(r"\s*\.\s*(" + NAME + r")").match(code, k)
            if match is None:
                break
            method = match.group(1)
            if method in AXES and first:
                assign = re.compile(r"\s*([-+*/]?=)(?![=>])").match(code, match.end())
                if assign is not None:
                    rest = self.trim(assign.end(), s1)
                    rest = (rest[0], rest[1] - 1) if code[rest[1] - 1] == ";" else rest
                    vec[method] = self.combine(vec.get(method), assign.group(1), self.linear(*rest, env, ctx))
                break
            opened = self.next(match.end())
            if opened >= len(code) or code[opened] != "(" or opened not in self.pairs or method in VECTOR_READS:
                break
            vec = self.vector_method(vec, method, self.args(opened) or [], env, ctx)
            k, first = self.pairs[opened] + 1, False
        env[name + ".#"] = vec

    def vector_method(self, vec: dict, method: str, args: list[Span], env: dict, ctx: dict) -> dict:
        def scaled(factors):
            return {a: self.combine(v, "*=", {"c": f}) for (a, v), f in zip(vec.items(), factors)}

        def one(span):
            got = self.values(ctx["func"], *span, ctx["calls"])
            return next(iter(got)) if got and len(got) == 1 else None

        if method == "fromBufferAttribute" and len(args) == 2:
            if (
                re.fullmatch(ctx["handle"], self.text[args[0][0] : args[0][1]].strip())
                and re.sub(r"\s+", "", self.code[args[1][0] : args[1][1]]) == ctx["index"]
            ):
                return {"x": {"x": 1.0}, "y": {"y": 1.0}, "z": {"z": 1.0}}
        elif method == "set" and len(args) == 3:
            return {axis: self.linear(*span, env, ctx) for axis, span in zip(AXES, args)}
        elif method in ("multiplyScalar", "divideScalar") and len(args) == 1:
            s = one(args[0])
            if s:
                return scaled((s if method == "multiplyScalar" else 1.0 / s,) * 3)
        elif method == "multiply" and len(args) == 1:
            vector = self.vector(ctx["func"], *args[0])
            triple = self.triples(*vector, ctx["calls"]) if vector else None
            if triple and len(triple) == 1:
                return scaled(triple[0])
        elif method == "applyMatrix4" and len(args) == 1:
            got = self.matrix_factors(ctx["func"], *args[0], ctx["calls"])
            if isinstance(got, list) and len(got) == 1:
                return scaled(got[0])
        return dict(NO_AXES)

    def track(self, s0: int, s1: int, conds: list, env: dict, ctx: dict) -> None:

        code = self.code
        declared = DECLARATION.match(code, s0)
        if declared:
            for d0, d1 in self.declarators(declared.end(), s1):
                name = re.match(NAME, code[d0:d1])
                if not name:
                    continue
                eq = re.compile(r"\s*=(?![=>])").match(code, d0 + name.end())

                env[name.group()] = None if (eq is None or conds) else ("lazy", eq.end(), d1, dict(env))
                env.pop(name.group() + ".#", None)
                if (
                    eq is not None
                    and not conds
                    and re.fullmatch(r"new(?:THREE\.)?Vector3\(\)", re.sub(r"\s+", "", code[eq.end() : d1]))
                ):
                    env[name.group() + ".#"] = dict(NO_AXES)
            return
        step = re.compile(r"(" + NAME + r")\s*\.\s*(" + NAME + r")").match(code, s0)
        if step and (step.group(2) == "fromBufferAttribute" or step.group(1) + ".#" in env):
            self.vector_chain(step.group(1), step.end(1), s1, conds, env, ctx)
            return
        assigned = re.compile(r"(" + NAME + r")\s*([-+*/]?=)(?![=>])").match(code, s0)
        if assigned and assigned.group(1) in env:
            rest = self.trim(assigned.end(), s1)
            rest = (rest[0], rest[1] - 1) if code[rest[1] - 1] == ";" else rest
            name = assigned.group(1)
            value = None if conds else self.linear(*rest, env, ctx)
            env[name] = None if conds else self.combine(self.force(env, name, ctx), assigned.group(2), value)
            return
        for name in re.findall(r"(?<![\w$.])(" + NAME + r")\s*(?:[-+*/]?=(?![=>])|\+\+|--)", code[s0:s1]):
            if name in env:
                env[name] = None
        for name in re.findall(r"(?<![\w$.])(" + NAME + r")\s*\.\s*[xyz]\s*[-+*/]?=(?![=>])", code[s0:s1]):
            if name + ".#" in env:
                env[name + ".#"] = dict(NO_AXES)

    def forget_passed(self, s0: int, s1: int, env: dict) -> None:

        for key in [key for key in env if key.endswith(".#")]:
            if re.search(r"[(,]\s*" + re.escape(key[:-2]) + r"\s*[,)]", self.code[s0:s1]):
                env[key] = dict(NO_AXES)
