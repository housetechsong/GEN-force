"""Edits of the vertices of a geometry."""

from __future__ import annotations

import re

from .cases import AXIS_WRITES, FOR_COUNT, Edit
from .text import NAME, Function


class Vertices:
    """Edits of the vertices of a geometry."""

    def vertex_edits(self, func: Function, lo: int, hi: int, geometries: list[str], calls: dict) -> list[Edit]:

        code, raw = self.code, self.text
        geometry = "(?:" + "|".join(geometries) + ")"
        attribute = [
            geometry + r"\s*\.\s*attributes\s*\.\s*position(?![\w$])",
            geometry + r"""\s*\.\s*attributes\s*\[\s*['"]position['"]\s*\]""",
            geometry + r"""\s*\.\s*getAttribute\s*\(\s*['"]position['"]\s*\)""",
        ]
        names: set[str] = set()
        for pattern in attribute:
            for match in re.finditer(
                r"(?<![\w$.])(" + NAME + r")\s*=(?![=>])\s*" + pattern + r"(?!\s*[.\[])", raw[lo:hi]
            ):
                if code[lo + match.start(1)] == raw[lo + match.start(1)]:
                    names.add(match.group(1))
        handle = (
            "(?:" + "|".join([*attribute, *(r"(?<![\w$.])" + re.escape(a) + r"(?![\w$])" for a in sorted(names))]) + ")"
        )
        arrays: set[str] = set()
        for match in re.finditer(
            r"(?<![\w$.])(" + NAME + r")\s*=(?![=>])\s*" + handle + r"\s*\.\s*array(?![\w$])", raw[lo:hi]
        ):
            if code[lo + match.start(1)] == raw[lo + match.start(1)]:
                arrays.add(match.group(1))
        if not names and not arrays and not re.search(handle, raw[lo:hi]):
            return []
        edits = []
        for head in re.finditer(r"\bfor\s*\(", code[lo:hi]):
            at = lo + head.start()
            close = self.pairs.get(lo + head.end() - 1)
            loop = FOR_COUNT.match(code, at)
            if close is None or loop is None or loop.end() != close + 1 or close >= hi:
                continue
            body = self.next(close + 1)
            end = self.statement_end(body, hi)
            if not re.search(
                r"\.\s*(?:setX|setY|setZ|setXYZ|setComponent|fromBufferAttribute)\s*\(|\]\s*[-+*/]?=(?!=)",
                code[body:end],
            ):
                continue
            index, first, less = loop.group(1), raw[loop.start(2) : loop.end(2)].strip(), loop.group(3)
            bound = re.sub(r"\s+", "", raw[loop.start(4) : loop.end(4)])
            step = re.sub(r"\s+", "", raw[loop.start(5) : loop.end(5)])
            ctx = {
                "func": self.innermost(body),
                "calls": calls,
                "index": index,
                "handle": handle,
                "arrays": arrays,
                "stride": False,
                "offset": 0,
            }
            whole = self.counts_vertices(bound, handle, arrays, at) and less == "<"
            if step in (index + "+=3",) and any(bound == a + ".length" for a in arrays):
                start = self.number(first)
                ctx["stride"], ctx["offset"] = True, int(start) if start in (0.0, 1.0, 2.0) else 0
                whole = whole and start in (0.0, 1.0, 2.0)
            elif step in (index + "++", "++" + index, index + "+=1"):
                whole = whole and self.number(first) == 0.0
            else:
                whole = False
            edit = self.vertex_writes(body, end, ctx)
            if edit is None:
                continue
            if not whole and edit.factors is not None:
                edit.factors, edit.note = None, "region: the loop does not visit every vertex"
            edit.at = at
            edits.append(edit)
        return edits

    def counts_vertices(self, bound: str, handle: str, arrays: set[str], at: int) -> bool:
        if re.fullmatch(handle + r"\.count", bound):
            return True
        if any(bound in (a + ".length", a + ".length/3") for a in arrays):
            return True
        if re.fullmatch(NAME, bound):
            single = self.single_value(self.owner(self.innermost(at), bound), bound)
            if single is not None:
                return bool(re.fullmatch(handle + r"\.count", re.sub(r"\s+", "", self.text[single[0] : single[1]])))
        return False

    def vertex_writes(self, body: int, end: int, ctx: dict) -> Edit | None:

        code = self.code
        lo, hi = (body + 1, end - 1) if code[body] == "{" else (body, end)
        out: list = []
        self.walk(lo, hi, [], out, False, False)
        env: dict = {}
        factors: list[float | None] = [None, None, None]
        note, first = "", None
        writer = re.compile(r"(?:" + ctx["handle"] + r")\s*\.\s*(?P<method>setX|setY|setZ|setXYZ|setComponent)\s*\(")
        index = re.escape(ctx["index"])
        ctx["bases"] = re.findall(
            r"(?:const|let|var)\s+(" + NAME + r")\s*=\s*(?:" + index + r"\s*\*\s*3|3\s*\*\s*" + index + r")\s*[;,\n]",
            code[lo:hi],
        )
        element = re.compile(
            r"(?<![\w$.])(" + ("|".join(re.escape(a) for a in sorted(ctx["arrays"])) or "(?!x)x") + r")\s*\["
        )
        for s0, s1, conds in out:
            write = writer.match(self.text, s0)
            item = element.match(code, s0)
            if write:
                first = s0 if first is None else first
                args = self.args(write.end() - 1) or []
                if conds:
                    note = note or "region: some vertices only"
                    continue
                if not args or re.sub(r"\s+", "", code[args[0][0] : args[0][1]]) != ctx["index"]:
                    note = note or "remap: not written at the loop's vertex"
                    continue
                method = write.group("method")
                if method == "setXYZ":
                    targets = list(enumerate(args[1:4])) if len(args) == 4 else []
                elif method == "setComponent":
                    axis = self.number(self.text[args[1][0] : args[1][1]]) if len(args) == 3 else None
                    targets = [(int(axis), args[2])] if axis in (0.0, 1.0, 2.0) else []
                else:
                    targets = [(AXIS_WRITES[method], args[1])] if len(args) == 2 else []
                if not targets:
                    note = note or "remap: a write that cannot be read"
                for axis, span in targets:
                    factor, problem = self.axis_factor(self.linear(span[0], span[1], env, ctx), axis)
                    if factor is None:
                        note = note or self.problem(problem, axis)
                        continue
                    factors[axis] = factor if factors[axis] is None else factors[axis] * factor
                continue
            if item:
                first = s0 if first is None else first
                opened = item.end() - 1
                close = self.pairs.get(opened)
                assign = re.compile(r"\s*([-+*/]?=)(?![=>])").match(code, close + 1) if close is not None else None
                if assign is None:
                    continue
                axis = self.element(item.group(1), opened, close, ctx)
                if conds:
                    note = note or "region: some vertices only"
                    continue
                if axis is None:
                    note = note or "remap: an array write that cannot be read"
                    continue
                rest = self.trim(assign.end(), s1)
                rest = (rest[0], rest[1] - 1) if code[rest[1] - 1] == ";" else rest
                op = assign.group(1)
                if op in ("*=", "/=", "+=", "-="):
                    form = self.linear(*rest, env, ctx)
                    constant = form is not None and all(key == "c" or abs(v) < 1e-12 for key, v in form.items())
                    value = form.get("c", 0.0) if constant else None
                    if not constant:
                        factor, problem = None, "remap"
                    elif op in ("+=", "-="):
                        factor, problem = 1.0, ""
                    elif value != value:
                        factor, problem = None, "unresolved"
                    elif abs(value) < 1e-12:
                        factor, problem = None, "remap"
                    else:
                        factor, problem = (value if op == "*=" else 1.0 / value), ""
                else:
                    factor, problem = self.axis_factor(self.linear(*rest, env, ctx), axis)
                if factor is None:
                    note = note or self.problem(problem, axis)
                    continue
                factors[axis] = factor if factors[axis] is None else factors[axis] * factor
                continue
            self.track(s0, s1, conds, env, ctx)
            self.forget_passed(s0, s1, env)
        if first is None:
            return None
        if note:
            return Edit(first, None, note)
        if all(f is None for f in factors):
            return None
        return Edit(first, [tuple(1.0 if f is None else round(f, 9) for f in factors)])

    def mentions_vertex(self, opened: int, close: int, env: dict, ctx: dict) -> bool:

        inner = self.code[opened + 1 : close]
        if re.search(r"\.\s*(?:getX|getY|getZ|getComponent)\s*\(", inner):
            return True
        if re.search(ctx["handle"], self.text[opened + 1 : close]):
            return True
        names = {key.split(".")[0] for key in env}
        return any(re.search(r"(?<![\w$.])" + re.escape(name) + r"(?![\w$])", inner) for name in names) or any(
            re.search(r"(?<![\w$.])" + re.escape(a) + r"\s*\[", inner) for a in ctx["arrays"]
        )

    def coordinate(self, at: int, text: str, opened: int, close: int, ctx: dict) -> int | None:

        found = re.fullmatch(r"(.+)\.(getX|getY|getZ|getComponent)", text)
        if not found or not re.fullmatch(ctx["handle"], found.group(1)):
            return None
        args = self.split(opened, close)
        if not args or re.sub(r"\s+", "", self.code[args[0][0] : args[0][1]]) != ctx["index"]:
            return None
        if found.group(2) == "getComponent":
            axis = self.number(self.text[args[1][0] : args[1][1]]) if len(args) == 2 else None
            return int(axis) if axis in (0.0, 1.0, 2.0) else None
        return "XYZ".index(found.group(2)[-1])
