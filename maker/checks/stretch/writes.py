"""Edits of position, scale and matrix, and what they do to a part."""

from __future__ import annotations

import re

from .cases import AXES, CHAINED_AXIS, Edit, Loop
from .text import KEYWORDS, NAME, Function, Span


class Writes:
    """Edits of position, scale and matrix, and what they do to a part."""

    def part_edits(self, loop: Loop, calls: dict, depth: int = 0) -> list[Edit]:

        code, lo, hi, part = self.code, loop.lo, loop.hi, loop.part
        func = self.innermost(lo) if code[lo] == "{" or loop.callback else loop.owner
        aliases: list[str] = []
        for _ in range(2):
            source = (
                "(?:"
                + "|".join([r"(?:" + part + r")\s*\.\s*geometry", *(r"(?<![\w$.])" + re.escape(a) for a in aliases)])
                + ")"
            )
            for match in re.finditer(
                r"(?<![\w$.])("
                + NAME
                + r")\s*=(?![=>])\s*"
                + source
                + r"(\s*\.\s*clone\s*\(\s*\))?(?![\w$]|\s*[.\[(])",
                code[lo:hi],
            ):
                alias = match.group(1)
                if alias in aliases or (
                    match.group(2)
                    and not re.search(
                        r"(?:" + part + r")\s*\.\s*geometry\s*=(?![=>])\s*" + re.escape(alias) + r"(?![\w$])",
                        code[lo:hi],
                    )
                ):
                    continue
                aliases.append(alias)
        geometries = [
            r"(?:" + part + r")\s*\.\s*geometry(?![\w$])",
            *(r"(?<![\w$.])" + re.escape(a) + r"(?![\w$])" for a in aliases),
        ]
        if loop.reach == "geometries":
            geometries = [part]
        geometry = "(?:" + "|".join(geometries) + ")"
        plain = set(aliases)
        for match in re.finditer(
            r"(?<![\w$.])(" + NAME + r")\s*=(?![=>])\s*" + geometry + r"(?:\s*\.\s*[A-Za-z_$][\w$]*"
            r"|\s*\[[^\]\n]*\]|\s*\(\s*['\"][^'\"]*['\"]\s*\))*\s*(?=[;,\n)])",
            self.text[lo:hi],
        ):
            if code[lo + match.start(1)] == self.text[lo + match.start(1)]:
                plain.add(match.group(1))
        edits: list[Edit] = []
        for match in re.finditer(geometry + r"\s*\??\.\s*(?P<op>scale|applyMatrix4)\s*\(", code[lo:hi]):
            k = lo + match.start()
            args = self.args(lo + match.end() - 1)
            if not args:
                continue
            scope = self.innermost(k)
            if match.group("op") == "scale":
                three = self.three(scope, args)
                if three is None:
                    continue
                triple = self.scale_factors(three, calls)
                edits.append(Edit(k, triple, "" if triple else "unresolved: geometry.scale factors"))
            else:
                own = re.fullmatch(r"(?:" + part + r")\s*\.\s*matrix(?:World)?", code[args[0][0] : args[0][1]].strip())
                if len(args) != 1 or own:
                    continue
                got = self.matrix_factors(scope, *args[0], calls, within=(lo, hi), at=k)
                if got is not None:
                    edits.append(self.matrix_edit(k, got, "matrix scale"))
        for match in re.finditer(r"(?:" + part + r")\s*\.\s*applyMatrix4\s*\(", code[lo:hi]):
            k = lo + match.start()
            args = self.args(lo + match.end() - 1)
            if args and len(args) == 1:
                got = self.matrix_factors(self.innermost(k), *args[0], calls, within=(lo, hi), at=k)
                if got is not None:
                    edits.append(self.matrix_edit(k, got, "part matrix scale"))
        edits += self.vertex_edits(func, lo, hi, geometries, calls)
        for match in re.finditer(
            r"(?:" + part + r")\s*\.\s*scale\s*\.\s*(?P<op>set|x|y|z|setX|setY|setZ|multiply)\b", code[lo:hi]
        ):
            edit = self.node_scale(lo + match.start(), lo + match.end(), match.group("op"), calls)
            if edit is not None:
                edits.append(edit)
        for match in re.finditer(r"(?:" + part + r")\s*\.\s*setMatrixAt\s*\(", code[lo:hi]):
            edits += self.instance_edits(lo + match.start(), lo + match.end() - 1, lo, hi, calls)
        if depth < 2:
            edits += self.helper_edits(loop, geometries, calls, depth)
        edits = [edit for edit in edits if edit.factors is None or any(t != (1.0, 1.0, 1.0) for t in edit.factors)]
        out: list = []
        self.walk(lo + 1 if code[lo] == "{" else lo, hi - 1 if code[lo] == "{" else hi, [], out, loop.callback, False)
        dedup = {
            name
            for name in re.findall(r"(?<![\w$.])(" + NAME + r")\s*\.\s*add\s*\(", code[lo:hi])
            if self.fresh_set(name, lo, hi)
        }
        holders = [*loop.names, *aliases]
        for edit in edits:
            if not lo <= edit.at < hi:
                continue
            conds = self.guards_at(out, edit.at) or []
            for span, polarity in conds:
                test, presence, flip = self.condition(span, holders, dedup, tuple(plain), polarity)
                edit.presence = edit.presence or presence
                if test is not None:
                    edit.guards.append((test, polarity != flip))
        return edits

    def three(self, scope: Function, args: list[Span]) -> tuple[Function, list[Span] | None] | None:

        if len(args) == 3:
            return scope, args
        if len(args) == 1 and self.code.startswith("...", args[0][0]):
            found = self.vector(scope, self.next(args[0][0] + 3), args[0][1])
            return found if found is not None else (scope, None)
        return None

    def scale_factors(self, three: tuple[Function, list[Span] | None] | None, calls: dict) -> list | None:

        if three is None or not three[1]:
            return None
        triple = self.triples(*three, calls)
        if triple is None and self.same(three[0], three[1], calls):
            return [(1.0, 1.0, 1.0)]
        return triple

    @staticmethod
    def matrix_edit(k: int, got, what: str) -> Edit:
        return Edit(k, None, "unresolved: " + what) if got == "unknown" else Edit(k, got)

    def node_scale(self, k: int, after: int, op: str, calls: dict) -> Edit | None:
        scope = self.innermost(k)
        if op in AXES:
            assign = re.compile(r"\s*([*/]?=)(?![=>])").match(self.code, after)
            if assign is None:
                return None
            start = assign.end()
            while (link := CHAINED_AXIS.match(self.code, start)) is not None:
                start = link.end()
            end = self.expression_end(start)
            got = self.values(scope, start, end, calls)
            if got is None:
                return Edit(k, None, "unresolved: part scale")
            axis = AXES.index(op)
            alternatives = []
            for value in got:
                f = value if assign.group(1) != "/=" else (1.0 / value if value else 0.0)
                triple = [1.0, 1.0, 1.0]
                triple[axis] = f
                alternatives.append(tuple(triple))
            return Edit(k, alternatives)
        opened = self.next(after)
        args = self.args(opened) if opened < len(self.code) and self.code[opened] == "(" else None
        if not args:
            return None
        if op == "set":
            triple = self.scale_factors(self.three(scope, args), calls)
            return Edit(k, triple, "" if triple else "unresolved: part scale")
        if op == "multiply":
            vector = self.vector(scope, *args[0]) if len(args) == 1 else None
            triple = self.triples(*vector, calls) if vector else None
            return Edit(k, triple, "" if triple else "unresolved: part scale")
        got = self.values(scope, *args[0], calls) if len(args) == 1 else None
        if got is None:
            return Edit(k, None, "unresolved: part scale")
        axis = "XYZ".index(op[-1])
        return Edit(k, [tuple(v if i == axis else 1.0 for i in range(3)) for v in got])

    def instance_edits(self, k: int, opened: int, lo: int, hi: int, calls: dict) -> list[Edit]:

        args = self.args(opened)
        if not args or len(args) != 2:
            return []
        scope = self.innermost(k)
        text = self.code[args[1][0] : args[1][1]].strip()
        found = []
        inline = re.match(r"(" + NAME + r")\s*\.\s*(?:premultiply|multiply)\s*\(", text)
        names = [inline.group(1)] if inline else ([text] if re.fullmatch(NAME, text) else [])
        spans = []
        if inline:
            inner = self.args(args[1][0] + inline.end() - 1)
            spans += inner or []
        for name in names:
            pattern = r"(?<![\w$.])" + re.escape(name) + r"\s*\.\s*(?:premultiply|multiply|multiplyMatrices)\s*\("
            for match in re.finditer(pattern, self.code[lo:hi]):
                inner = self.args(lo + match.end() - 1)
                spans += inner or []
        for span in spans:
            got = self.matrix_factors(scope, *span, calls, within=(lo, hi), at=span[0])
            if got is not None:
                found.append(self.matrix_edit(k, got, "instance scale"))
        return found

    def helper_edits(self, loop: Loop, geometries: list[str], calls: dict, depth: int) -> list[Edit]:

        code, edits = self.code, []
        lo, hi = loop.lo, loop.hi
        target = "(?:" + "|".join([loop.part, *geometries]) + ")"
        for match in re.finditer(r"(?<![\w$.])(" + NAME + r")\s*\(", code[lo:hi]):
            name = match.group(1)
            if name in KEYWORDS:
                continue
            k = lo + match.start()
            helper = self.resolve(name, k)
            if helper is None or helper.loose:
                continue
            args = self.args(lo + match.end() - 1) or []
            for index, (a, b) in enumerate(args):
                if (
                    index >= len(helper.params)
                    or not helper.params[index]
                    or not re.fullmatch(target, code[a:b].strip())
                ):
                    continue
                param = helper.params[index]
                bound = {key: list(value) for key, value in calls.items()}
                bound.setdefault(id(helper), []).append((self.innermost(k), args))
                is_part = re.fullmatch(loop.part, code[a:b].strip()) is not None
                part = r"(?<![\w$.])" + re.escape(param) + r"(?![\w$])"
                inner = Loop(
                    loop.kind,
                    k,
                    helper,
                    helper.end,
                    helper.start,
                    helper.end,
                    part if is_part else r"(?!x)x",
                    True,
                    loop.reach,
                    [param],
                )
                found = self.part_edits(inner, bound, depth + 1) if is_part else []
                if not is_part:
                    for op in re.finditer(
                        r"(?<![\w$.])" + re.escape(param) + r"\s*\.\s*(scale|applyMatrix4)\s*\(",
                        code[helper.start : helper.end],
                    ):
                        at = helper.start + op.start()
                        inner_args = self.args(helper.start + op.end() - 1)
                        if not inner_args:
                            continue
                        three = self.three(helper, inner_args) if op.group(1) == "scale" else None
                        if three is not None:
                            triple = self.scale_factors(three, bound)
                            found.append(Edit(at, triple, "" if triple else "unresolved: geometry.scale factors"))
                        elif op.group(1) == "applyMatrix4" and len(inner_args) == 1:
                            got = self.matrix_factors(helper, *inner_args[0], bound)
                            if got is not None:
                                found.append(self.matrix_edit(at, got, "matrix scale"))
                    found += self.vertex_edits(
                        helper, helper.start, helper.end, [r"(?<![\w$.])" + re.escape(param) + r"(?![\w$])"], bound
                    )
                    out: list = []
                    self.walk(helper.start + 1, helper.end - 1, [], out, True, False)
                    for edit in found:
                        for span, polarity in self.guards_at(out, edit.at) or []:
                            test, presence, flip = self.condition(span, [param], set(), (), polarity)
                            edit.presence = edit.presence or presence
                            if test is not None:
                                edit.guards.append((test, polarity != flip))
                for edit in found:
                    edit.at = k
                edits += found
        return edits
