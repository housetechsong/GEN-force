"""Follows objects through a module to find those that are scaled unevenly."""

from __future__ import annotations

import re

from .code import Code
from .text import (
    ASSIGN,
    ASSIGNED,
    AXIS_SETTERS,
    BOUND,
    CALL,
    CALLEE,
    CHILDREN_WRITE,
    COMPARED,
    DECLARED_FUNCTION,
    EXPORT,
    FACTORY_ADDS,
    GEOMETRY_OPS,
    GLOBALS,
    KEEPS_RATIO,
    KEYWORDS,
    LEVELS,
    MAIN,
    MATRIX_OPS,
    MESH,
    NAME,
    NAMES_CAP,
    ONE,
    OTHER_WRITES,
    RATIO_WRITES,
    RECEIVER,
    VECTOR,
    VECTOR_WRITES,
    ZERO,
    Function,
    Span,
    Traced,
    name_pattern,
)


class Objects(Code):
    """Finds out whether the object that the module returns is stretched by a scale."""

    def vector(self, func: Function, start: int, end: int, depth: int = 0) -> tuple[Function, list[Span]] | None:

        start, end = self.trim(start, end)
        text = self.code[start:end]
        if text.startswith("[") and self.pairs.get(start) == end - 1:
            items = self.split(start, end - 1)
            return (func, items) if len(items) == 3 else None
        made = VECTOR.match(text)
        if made:
            opened = start + made.end() - 1
            close = self.pairs.get(opened)
            if close is None:
                return None
            items = self.split(opened, close) or [(close, close)] * 3
            rest = self.trim(close + 1, end)
            if rest[0] < rest[1]:
                ratio = KEEPS_RATIO.match(self.code, rest[0])
                tail = self.pairs.get(ratio.end() - 1) if ratio else None
                if ratio is None or tail is None or tail != rest[1] - 1:
                    return None
                if ratio.group(1) == "setScalar":
                    items = [self.trim(ratio.end(), tail)] * 3
            return (func, items) if len(items) == 3 else None
        if depth == 0 and re.fullmatch(NAME, text):
            scope = self.owner(func, text)
            value = self.single_value(scope, text)
            if value is not None:
                return self.vector(scope, *value, depth + 1)
        return None

    def uneven(self, func: Function, start: int, end: int, calls: dict) -> bool:

        found = self.vector(func, start, end)
        return found is not None and not self.same(*found, calls)

    def matrix_scales(self, func: Function, start: int, end: int, calls: dict, depth: int = 0) -> bool:

        start, end = self.trim(start, end)
        for match in MATRIX_OPS.finditer(self.code, start, end):
            args = self.args(match.end() - 1)
            if not args:
                continue
            if match.group(1) == "makeScale":
                if len(args) == 3 and not self.same(func, args, calls):
                    return True
            elif len(args) == (3 if match.group(1) == "compose" else 1) and self.uneven(func, *args[-1], calls):
                return True
        name = self.code[start:end]
        if depth == 0 and re.fullmatch(NAME, name):
            scope = self.owner(func, name)
            for match in self.uses(scope, name, ASSIGNED):
                if self.matrix_scales(scope, match.end(), self.expression_end(match.end()), calls, 1):
                    return True
            for match in self.uses(scope, name, r"(?=\s*\.\s*(?:makeScale|compose|scale)\s*\()"):
                if self.matrix_scales(scope, match.start(), self.expression_end(match.start()), calls, 1):
                    return True
        return False

    def gather(self, func: Function, spans: list[Span], calls: dict | None = None) -> Traced:

        obj, todo, seen = Traced(calls={key: list(value) for key, value in (calls or {}).items()}), [], set()
        for start, end in spans:
            self.follow(obj, func, start, end, 0, todo)
        while todo:
            func, name, hops = todo.pop()
            if (id(func), name) in seen:
                continue
            if len(seen) >= NAMES_CAP:
                obj.open = True
                break
            seen.add((id(func), name))
            obj.names.append((func, name, hops))
            for match in self.uses(func, name, ASSIGNED):
                self.follow(obj, func, match.end(), self.expression_end(match.end()), hops, todo)
            for match in self.uses(func, name, r"\s*(?=[;,)\]}\n]|$)"):
                before = self.prev(match.start() - 1)
                if before < 0 or self.code[before] != "=" or COMPARED.search(self.code, max(0, before - 2), before + 1):
                    continue
                alias = BOUND.search(self.code, max(0, before - 80), before + 1)
                if alias and alias.group(1) not in KEYWORDS:
                    scope = self.owner(self.innermost(match.start()), alias.group(1))
                    if len(self.uses(scope, alias.group(1), ASSIGNED)) == 1:
                        todo.append((scope, alias.group(1), hops))
                    elif (scope, alias.group(1)) not in obj.weak:
                        obj.weak.append((scope, alias.group(1)))
            self.passed(obj, func, name, hops, todo)
        return obj

    def bind(self, obj: Traced, target: Function, caller: Function, args: list[Span]) -> None:
        bound = (caller, args)
        if bound not in obj.calls.setdefault(id(target), []):
            obj.calls[id(target)].append(bound)

    def follow(self, obj: Traced, func: Function, start: int, end: int, hops: int, todo: list) -> None:

        start, end = self.trim(start, end)
        text = self.code[start:end]
        if not text or (id(func), start, end) in obj.followed:
            return
        if len(obj.followed) >= 4 * NAMES_CAP:
            obj.open = True
            return
        obj.followed.add((id(func), start, end))
        if re.fullmatch(NAME, text):
            if text in KEYWORDS:
                return
            scope = self.owner(func, text)
            todo.append((scope, text, hops))
            if text in scope.params:
                index = scope.params.index(text)
                for caller, args in list(obj.calls.get(id(scope), ())):
                    if index < len(args):
                        self.follow(obj, caller, *args[index], hops, todo)
            return
        obj.made.append((func, start, end))
        mesh = MESH.match(text)
        if mesh:
            args = self.args(start + mesh.end() - 1)
            if args:
                obj.meshes.append((func, *args[0]))
            return
        call = CALL.match(text)
        if call is None or call.group(1) in KEYWORDS or self.pairs.get(start + call.end() - 1) != end - 1:
            return
        target = self.resolve(call.group(1), start)
        if target is None or hops >= LEVELS:
            obj.open = obj.open or call.group(1) not in GLOBALS
            return
        self.bind(obj, target, func, self.args(start + call.end() - 1) or [])
        for r_start, r_end in self.returns(target):
            self.follow(obj, target, r_start, r_end, hops + 1, todo)

    def passed(self, obj: Traced, func: Function, name: str, hops: int, todo: list) -> None:

        code = self.code
        for match in self.uses(func, name, r"(?=\s*[,)\]}])"):
            k = match.start()
            before = self.prev(k - 1)
            if before < 0 or code[before] not in "(,[{:":
                continue
            opened = self.opener(k - 1)
            if opened is None:
                continue
            if code[opened] != "(":
                obj.open = True
                continue
            close = self.pairs.get(opened)
            head = CALLEE.search(code, max(0, opened - 80), opened)
            after = self.next(close + 1) if close is not None else len(code)
            if (
                close is None
                or head is None
                or head.group(2) in KEYWORDS
                or DECLARED_FUNCTION.search(code, max(0, head.start() - 16), head.start())
                or (after < len(code) and (code[after] == "{" or code.startswith("=>", after)))
            ):
                continue
            args = self.split(opened, close)
            index = next((i for i, (a, b) in enumerate(args) if a <= k < b), None)
            if index is None:
                continue
            callee = head.group(2)
            if head.group(1):
                receiver = RECEIVER.search(code, max(0, head.start() - 80), head.start())
                if index == 0 and callee in FACTORY_ADDS and receiver and self.factory(receiver.group(1)):
                    obj.open = True
                    continue
                if callee in ("add", "attach"):
                    continue
                methods = [f for f in self.named.get(callee, ()) if f.method]
                if len(methods) != 1:
                    continue
                target = methods[0]
            else:
                target = self.resolve(callee, opened)
                if target is None:
                    obj.open = obj.open or callee not in GLOBALS
                    continue
            params = target.params
            param = params[index] if index < len(params) else ""
            if (
                hops >= LEVELS
                or target.loose
                or not param
                or param.startswith("...")
                or any(p.startswith("...") for p in params[:index])
            ):
                obj.open = True
                continue
            self.bind(obj, target, func, args)
            todo.append((target, param, hops + 1))

    def children(self, obj: Traced) -> list[tuple[Function, int, int]] | None:

        if obj.open or any(self.attaches(scope, name) for scope, name in obj.weak):
            return None
        kids = []
        for func, name, _ in obj.names:
            for match in self.uses(func, name, r"\s*\.\s*(add|attach|copy|children)\b"):
                if match.group(1) == "children":
                    if CHILDREN_WRITE.match(self.code, match.end()):
                        return None
                    continue
                opened = self.next(match.end())
                if opened >= len(self.code) or self.code[opened] != "(":
                    continue
                args = self.args(opened)
                if (
                    args is None
                    or match.group(1) == "copy"
                    or name in func.params
                    or self.innermost(match.start()) is not func
                    or self.in_loop(func, match.start())
                ):
                    return None
                for start, end in args:
                    if self.code.startswith("...", start):
                        return None
                    kids.append((func, start, end))
        return kids

    def attaches(self, func: Function, name: str) -> bool:

        if self.uses(func, name, r"\s*\.\s*(?:add|attach|copy)\s*\("):
            return True
        if any(CHILDREN_WRITE.match(self.code, m.end()) for m in self.uses(func, name, r"\s*\.\s*children\b")):
            return True
        probe = Traced()
        self.passed(probe, func, name, LEVELS, [])
        return probe.open

    def scaled(self, obj: Traced) -> bool:

        axes: list[tuple[str, str, tuple[str, object]]] = []
        others: set[tuple[str, object]] = set()
        calls = obj.calls
        for func, name, _ in obj.names:
            for match in self.uses(func, name, r"\s*\.\s*scale\s*\.\s*(" + NAME + r")"):
                op = match.group(1)
                if op in ("x", "y", "z"):
                    assign = ASSIGN.match(self.code, match.end())
                    if assign:
                        k = assign.end()
                        chain = name_pattern(name, r"\s*\.\s*scale\s*\.\s*[xyz]" + ASSIGN.pattern)
                        while (link := chain.match(self.code, self.next(k))) is not None and link.group(1) == "=":
                            k = link.end()
                        axes.append((op, assign.group(1), self.key(func, *self.trim(k, self.expression_end(k)), calls)))
                    continue
                opened = self.next(match.end())
                if opened >= len(self.code) or self.code[opened] != "(":
                    continue
                args = self.args(opened)
                if args is None:
                    return True
                if op == "set":
                    if (
                        len(args) != 3
                        or any(self.code.startswith("...", a) for a, _ in args)
                        or not self.same(func, args, calls)
                    ):
                        return True
                    others.add(self.key(func, *args[0], calls))
                elif op in AXIS_SETTERS:
                    if len(args) != 1:
                        return True
                    axes.append((AXIS_SETTERS[op], "=", self.key(func, *args[0], calls)))
                elif op == "setComponent":
                    index = self.number(self.text[args[0][0] : args[0][1]]) if len(args) == 2 else None
                    if index not in (0.0, 1.0, 2.0):
                        return True
                    axes.append(("xyz"[int(index)], "=", self.key(func, *args[1], calls)))
                elif op in VECTOR_WRITES:
                    found = self.vector(func, *args[0]) if len(args) == 1 else None
                    if found is None or not self.same(*found, calls):
                        return True
                    others.add(self.key(found[0], *found[1][0], calls) if op in ("copy", "fromArray") else ("rel", op))
                elif op == "setScalar" and len(args) == 1:
                    others.add(self.key(func, *args[0], calls))
                elif op in RATIO_WRITES:
                    others.add(("rel", op))
                elif op in OTHER_WRITES:
                    return True
            for match in self.uses(func, name, r"\s*\.\s*applyMatrix4\s*\("):
                args = self.args(match.end() - 1)
                if args and self.matrix_scales(func, *args[0], calls):
                    return True
            for match in self.uses(func, name, r"\s*\.\s*matrix(?=\s*\.\s*(?:makeScale|compose|scale)\s*\()"):
                if self.matrix_scales(func, match.start(), self.expression_end(match.start()), calls, 1):
                    return True
        live = [
            (axis, op, value)
            for axis, op, value in axes
            if not (op in ("*=", "/=") and value == ONE) and not (op in ("+=", "-=") and value == ZERO)
        ]
        if not live:
            return False
        groups = {(op, value) for _, op, value in live}
        if len(groups) == 1 and {axis for axis, _, _ in live} == {"x", "y", "z"}:
            return False
        if len(groups) == 1:
            op, value = groups.pop()
            if op == "=" and (others == {value} or (not others and value == ONE)):
                return False
        return True

    def geometry_op(self, func: Function, op: str, opened: int, calls: dict) -> bool:
        args = self.args(opened)
        if not args:
            return False
        if op == "scale":
            return len(args) == 3 and not self.same(func, args, calls)
        return len(args) == 1 and self.matrix_scales(func, *args[0], calls)

    def mesh_stretched(self, obj: Traced) -> bool:

        spans = list(obj.meshes)
        for func, name, _ in obj.names:
            for match in self.uses(func, name, r"\s*\.\s*geometry\s*(?:\.\s*(scale|applyMatrix4)\s*\(|=(?![=>]))"):
                if match.group(1) is None:
                    spans.append((func, match.end(), self.expression_end(match.end())))
                elif self.geometry_op(func, match.group(1), match.end() - 1, obj.calls):
                    return True
        for func, start, end in spans:
            geometry = self.gather(func, [(start, end)], obj.calls)
            for scope, made_start, made_end in geometry.made:
                for op in GEOMETRY_OPS.finditer(self.code, made_start, made_end):
                    if self.at_top(made_start, op.start()) and self.geometry_op(
                        scope, op.group(1), op.end() - 1, geometry.calls
                    ):
                        return True
            for scope, name, _ in geometry.names:
                for match in self.uses(scope, name, r"\s*\.\s*(scale|applyMatrix4)\s*\("):
                    if self.geometry_op(scope, match.group(1), match.end() - 1, geometry.calls):
                        return True
        return False

    def main(self) -> Function | None:
        match = MAIN.search(self.code) or EXPORT.search(self.code)
        close = self.pairs.get(match.end() - 1) if match else None
        if close is None:
            return None
        brace = self.next(close + 1)
        return next((func for func in self.funcs if func.start == brace), None)

    def stretched(self) -> bool:
        main = self.main()
        if main is None:
            return False
        obj = self.gather(main, self.returns(main))
        for level in range(LEVELS + 1):
            if self.scaled(obj):
                return True
            kids = self.children(obj)
            if kids is None or len(kids) > 1:
                return False
            if not kids:
                return self.mesh_stretched(obj)
            if level == LEVELS or obj.meshes:
                return False
            func, start, end = kids[0]
            obj = self.gather(func, [(start, end)], obj.calls)
        return False
