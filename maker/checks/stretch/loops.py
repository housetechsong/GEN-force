"""Loops that visit the parts of an object."""

from __future__ import annotations

import re

from .cases import CHILDREN_COPY, EACH, EMPTY_SET, FOR_COUNT, FOR_OF, SPREAD_EACH, TRAVERSE, Loop
from .text import ASSIGNED, NAME, Function, Traced


class Loops:
    """Loops that visit the parts of an object."""

    def part_loops(self, obj: Traced) -> list[Loop]:

        code, loops = self.code, []
        for func, name, _ in obj.names:
            for match in self.uses(func, name, TRAVERSE):
                loop = self.callback_loop("traverse", match.start(), match.end() - 1, "descendants")
                if loop is not None:
                    loops.append(loop)
                    loops += self.array_loops(loop, "descendants")
            for match in self.uses(func, name, EACH):
                loop = self.callback_loop("children", match.start(), match.end() - 1, "children")
                if loop is not None:
                    loops.append(loop)
            for match in SPREAD_EACH.finditer(code, func.start, func.end):
                if match.group(1) == name and self.visible(func, name, match.start(1)):
                    loop = self.callback_loop("children", match.start(), match.end() - 1, "children")
                    if loop is not None:
                        loops.append(loop)
            copy = re.compile(r"\s*(?:" + CHILDREN_COPY.format(n=re.escape(name)) + r")\s*$")
            for match in FOR_OF.finditer(code, func.start, func.end):
                opened = code.find("(", match.start())
                close = self.pairs.get(opened)
                if close is None:
                    continue
                iterable = copy.match(code, match.end(), close)
                if iterable is None or not self.visible(func, name, match.end() + code[match.end() : close].find(name)):
                    continue
                loop = self.statement_loop("children", match.start(), close, match.group(1), "children")
                if loop is not None:
                    if iterable.group("f") is not None:
                        self.filtered(loop, iterable.start("f"), iterable.end("f"))
                    loops.append(loop)
            for match in self.uses(func, name, r"\s*\.\s*children\s*\.\s*length\b"):
                loop = self.indexed_loop(match.start(), name, "children", "children")
                if loop is not None:
                    loops.append(loop)
            for match in self.uses(func, name, r"\s*\.\s*children\s*\.\s*(?:slice|filter|concat)\s*\("):
                loops += self.copied_loops(match.start(), name)
            spread = r"(?:\[\s*\.\.\.\s*|Array\s*\.\s*from\s*\(\s*)(" + re.escape(name) + r")\s*\.\s*children\s*[\])]"
            for match in re.finditer(spread, code[func.start : func.end]):
                k = func.start + match.start()
                if self.visible(func, name, func.start + match.start(1)):
                    loops += self.copied_loops(k, name)
        return loops

    def callback_loop(self, kind: str, at: int, opened: int, reach: str) -> Loop | None:
        args = self.args(opened)
        if not args:
            return None
        callback = self.function_at(*args[0])
        if callback is None or not callback.params or not callback.params[0] or callback.params[0].startswith("..."):
            return None
        close = self.pairs.get(opened)
        part = r"(?<![\w$.])" + re.escape(callback.params[0]) + r"(?![\w$])"
        return Loop(
            kind,
            at,
            self.innermost(at),
            close + 1,
            callback.start,
            callback.end,
            part,
            True,
            reach,
            [callback.params[0]],
        )

    def statement_loop(self, kind: str, at: int, close: int, var: str, reach: str) -> Loop | None:
        body = self.next(close + 1)
        end = self.statement_end(body, len(self.code))
        if body >= end:
            return None
        part = r"(?<![\w$.])" + re.escape(var) + r"(?![\w$])"
        return Loop(kind, at, self.innermost(at), end, body, end, part, False, reach, [var])

    def indexed_loop(self, k: int, name: str, kind: str, reach: str, array: str | None = None) -> Loop | None:

        opened = self.opener(k - 1)
        if opened is None or self.code[opened] != "(":
            return None
        head = re.compile(r"\bfor\s*$").search(self.code, max(0, opened - 8), opened)
        loop = FOR_COUNT.match(self.code, head.start()) if head else None
        if loop is None:
            return None
        close = self.pairs.get(opened)
        index = loop.group(1)
        if re.sub(r"\s+", "", self.code[loop.start(4) : loop.end(4)]) != (
            name + ".children.length" if array is None else array + ".length"
        ):
            return None
        source = (re.escape(name) + r"\s*\.\s*children") if array is None else re.escape(array)
        element = r"(?<![\w$.])" + source + r"\s*\[\s*" + re.escape(index) + r"\s*\]"
        body = self.next(close + 1)
        end = self.statement_end(body, len(self.code))
        names = re.findall(
            r"(?<![\w$.])(" + NAME + r")\s*=(?![=>])\s*" + element + r"(?!\s*[.\[(])", self.code[body:end]
        )
        part = "(?:" + "|".join([element, *(r"(?<![\w$.])" + re.escape(n) + r"(?![\w$])" for n in names)]) + ")"
        element_name = (name + ".children" if array is None else array) + "[" + index + "]"
        result = Loop(
            kind, head.start(), self.innermost(head.start()), end, body, end, part, False, reach, [element_name, *names]
        )
        if (
            self.number(self.text[loop.start(2) : loop.end(2)]) != 0.0
            or loop.group(3) != "<"
            or re.sub(r"\s+", "", loop.group(5)) not in (index + "++", "++" + index, index + "+=1")
        ):
            result.notes.append("the loop skips some parts (its index range)")
        return result

    def array_loops(self, fill: Loop, reach: str) -> list[Loop]:

        code, loops = self.code, []
        out: list = []
        self.walk(
            fill.lo + 1 if code[fill.lo] == "{" else fill.lo,
            fill.hi - 1 if code[fill.lo] == "{" else fill.hi,
            [],
            out,
            True,
            False,
        )
        for match in re.finditer(
            r"(?<![\w$.])(" + NAME + r")\s*\.\s*push\s*\(\s*(" + NAME + r")\s*\)", code[fill.lo : fill.hi]
        ):
            k = fill.lo + match.start()
            if not re.fullmatch(fill.part, match.group(2)):
                continue
            conds = self.guards_at(out, k) or []
            if any(self.condition(span, fill.names, set(), (), polarity)[0] is not None for span, polarity in conds):
                continue
            array = match.group(1)
            scope = self.owner(self.innermost(k), array)
            loops += self.over_array(scope, array, fill.end, reach)
        return loops

    def copied_loops(self, k: int, name: str) -> list[Loop]:

        code = self.code
        before = self.prev(k - 1)
        if before < 0 or code[before] != "=" or code[before - 1 : before + 1] in ("==", "!=", "<=", ">=", "=>"):
            return []
        bound = re.compile(r"(?<![\w$.])(" + NAME + r")\s*$").search(code, max(0, before - 80), before)
        if bound is None:
            return []
        array = bound.group(1)
        scope = self.owner(self.innermost(k), array)
        if len(self.uses(scope, array, r"\s*=(?![=>])")) != 1:
            return []
        end = self.expression_end(k)
        loops = self.over_array(scope, array, end, "children")
        rest = code[k:end]
        found = re.search(r"\.\s*filter\s*\(", rest)
        if found:
            opened = k + found.end() - 1
            close = self.pairs.get(opened)
            for loop in loops:
                if close is not None:
                    self.filtered(loop, opened + 1, close)
        return loops

    def over_array(self, scope: Function, array: str, filled: int, reach: str) -> list[Loop]:
        code, loops = self.code, []
        for match in self.uses(scope, array, r"\s*\.\s*(?:forEach|map)\s*\("):
            if match.start() < filled:
                continue
            loop = self.callback_loop("array", match.start(), match.end() - 1, reach)
            if loop is not None:
                loop.end = max(loop.end, filled)
                loops.append(self.fill_end(loop, filled))
        for match in FOR_OF.finditer(code, scope.start, scope.end):
            opened = code.find("(", match.start())
            close = self.pairs.get(opened)
            if close is None or match.start() < filled:
                continue
            if re.sub(r"\s+", "", code[match.end() : close]) != array or not self.visible(
                scope, array, match.end() + code[match.end() : close].find(array)
            ):
                continue
            loop = self.statement_loop("array", match.start(), close, match.group(1), reach)
            if loop is not None:
                loops.append(self.fill_end(loop, filled))
        for match in self.uses(scope, array, r"\s*\.\s*length\b"):
            if match.start() < filled:
                continue
            loop = self.indexed_loop(match.start(), array, "array", reach, array)
            if loop is not None:
                loops.append(self.fill_end(loop, filled))
        return loops

    @staticmethod
    def fill_end(loop: Loop, filled: int) -> Loop:
        loop.fill = filled
        return loop

    def filtered(self, loop: Loop, lo: int, hi: int) -> None:

        callback = self.function_at(lo, hi)
        if callback is None or not callback.params:
            loop.notes.append("the children are filtered")
            return
        test = (callback.start, callback.end) if callback.expression else None
        if test is None:
            returns = self.returns(callback)
            test = returns[0] if len(returns) == 1 else None
        if test is None or self.condition(test, [callback.params[0]], set(), (), True)[0] is not None:
            loop.notes.append("only some children are visited (a filter)")

    def function_at(self, start: int, end: int) -> Function | None:

        start, end = self.trim(start, end)
        text = self.code[start:end]
        if re.fullmatch(NAME, text):
            return self.resolve(text, start)
        if not re.match(r"(?:async\s+)?(?:function\b|\(|" + NAME + r"\s*=>)", text):
            return None
        best = None
        for func in self.funcs:
            if start <= func.start < end and (best is None or func.start < best.start):
                best = func
        return best

    def fresh_set(self, name: str, lo: int, hi: int) -> bool:

        scope = self.owner(self.innermost(lo), name)
        assigned = self.uses(scope, name, ASSIGNED)
        if len(assigned) != 1 or not EMPTY_SET.match(self.code, assigned[0].end()):
            return False
        return all(lo <= match.start() < hi for match in self.uses(scope, name, r"\s*\.\s*add\s*\("))
