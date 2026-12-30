"""Finds edits that go over all parts and together stretch the whole object."""

from __future__ import annotations

import itertools
import math
import re

from .cases import AXES, EDIT_ALTERNATIVES, EDIT_CONDITIONS, EDIT_FLAG_RATIO, EDIT_SITES, EDIT_TINY, Case, Edit, Loop
from .flow import Flow
from .loops import Loops
from .objects import Objects
from .text import LEVELS, NAME, Function, Span, Traced
from .tree import Tree
from .values import Values
from .vertices import Vertices
from .writes import Writes


class Edits(Flow, Values, Vertices, Loops, Tree, Writes, Objects):
    """Judges every loop over the parts of an object."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self._attaching: dict[int, bool] = {}
        self._single: dict[tuple[int, str], Span | None] = {}
        self._entries: dict[tuple[int, int, int, int], int | None] = {}
        self._depth = 0

    def cases(self) -> list[Case]:
        main = self.main()
        if main is None:
            return []
        obj = self.gather(main, self.returns(main))
        chain = [obj]
        for _ in range(LEVELS):
            kids = None if obj.meshes else self.children(obj)
            if kids is None or len(kids) != 1:
                break
            func, start, end = kids[0]
            obj = self.gather(func, [(start, end)], obj.calls)
            chain.append(obj)
        cases, seen = [], set()
        for holder in chain:
            for loop in self.part_loops(holder):
                if (loop.at, loop.lo) in seen:
                    continue
                seen.add((loop.at, loop.lo))
                sites = holder.calls.get(id(loop.owner), [])
                if loop.owner is main or not 2 <= len(sites) <= EDIT_SITES:
                    case = self.loop_case(main, holder, loop)
                    if case is not None:
                        cases.append(case)
                    continue
                for caller, args in sites:
                    calls = {key: list(value) for key, value in holder.calls.items()}
                    calls[id(loop.owner)] = [(caller, args)]
                    case = self.loop_case(main, holder, loop, calls)
                    if case is not None:
                        at = args[0][0] if args else loop.at
                        case.why = "; ".join(
                            filter(None, [case.why, f"run by the call at L{self.text.count(chr(10), 0, at) + 1}"])
                        )
                        cases.append(case)
        last = chain[-1]
        if last.meshes and self.children(last) == []:
            cases += self.sole_cases(last)
        together = self.together(cases)
        return cases + ([together] if together is not None else [])

    def loop_case(self, main: Function, obj: Traced, loop: Loop, calls: dict | None = None) -> Case | None:
        edits = self.part_edits(loop, obj.calls if calls is None else calls)
        if not edits:
            return None
        line = self.text.count("\n", 0, loop.at) + 1
        notes = list(loop.notes)
        itself = {name for _, name, _ in obj.names}
        for edit in edits:
            edit.guards = [guard for guard in edit.guards if not self.skips_itself(guard, loop.names, itself)]
        if all(("inst", True) in edit.guards for edit in edits):
            notes.append("only the instanced parts")
        selective = sorted({test for edit in edits for test, _ in edit.guards if test != "inst"})
        if len(selective) > EDIT_CONDITIONS:
            notes.append("too many conditions")
        else:
            for values in itertools.product((False, True), repeat=len(selective)):
                truth = dict(zip(selective, values))
                if not any(
                    all(test == "inst" or truth[test] == polarity for test, polarity in edit.guards) for edit in edits
                ):
                    notes.append("only some parts: " + " / ".join(selective)[:80])
                    break
        where = self.entry(loop.owner, loop.fill or loop.end, main)
        if where is None:
            notes.append("not run from the asset function")
        else:
            own = [(loop.at, loop.end)]
            later = self.attachments(main, where, main.end, own)
            if loop.owner is not main:
                later += self.attachments(loop.owner, loop.fill or loop.end, loop.owner.end, own)
            if later:
                notes.append(f"parts are added after it ({later})")
        if (
            loop.reach == "children"
            and any(edit.presence for edit in edits)
            and not re.search(r"(?:" + loop.part + r")\s*\.\s*traverse", self.code[loop.lo : loop.hi])
            and self.nested(obj)
        ):
            notes.append("groups among the children: their parts are not reached")
        return self.verdict(edits, notes, loop.kind, line)

    def verdict(self, edits: list[Edit], notes: list[str], kind: str, line: int) -> Case:

        unreadable = [edit for edit in edits if edit.factors is None]
        if unreadable:
            note = unreadable[0].note
            verdict = "partial" if notes else self.unreadable(note)
            return Case(verdict, kind, line, None, None, "; ".join([note, *notes]))
        tests = sorted({test for edit in edits for test, _ in edit.guards})
        lowest, highest, lowest_factors = math.inf, 0.0, None
        weighed: dict[tuple[float, float, float], float] = {}
        if len(tests) <= EDIT_CONDITIONS + 1:
            for values in itertools.product((False, True), repeat=len(tests)):
                truth = dict(zip(tests, values))
                enabled = [edit for edit in edits if all(truth[test] == polarity for test, polarity in edit.guards)]
                if not enabled:
                    continue
                for combo in itertools.islice(itertools.product(*(edit.factors for edit in enabled)), 64):
                    f = [1.0, 1.0, 1.0]
                    for triple in combo:
                        f = [a * b for a, b in zip(f, triple)]
                    ratio = self.ratio(f)
                    weighed.setdefault(tuple(round(v, 6) for v in f), ratio)
                    if ratio < lowest:
                        lowest, lowest_factors = ratio, tuple(round(v, 6) for v in f)
                    highest = max(highest, ratio)
        alternatives = tuple(sorted(weighed, key=lambda t: (weighed[t], t))[:EDIT_ALTERNATIVES])
        if lowest_factors is None:
            return Case("unknown", kind, line, None, None, "; ".join(["too many conditions", *notes]))
        mirrored = any(v < 0 for v in lowest_factors)
        if notes:
            verdict = "partial"
        elif highest < 1 + EDIT_TINY:
            verdict = "mirror" if mirrored else "uniform"
        elif lowest >= EDIT_FLAG_RATIO - 1e-9:
            verdict = "flag"
        elif lowest > 1 + EDIT_TINY:
            verdict = "grey"
        else:
            verdict = "partial"
            notes.append("some parts keep their proportions")
        return Case(verdict, kind, line, round(lowest, 6), lowest_factors, "; ".join(notes), alternatives)

    @staticmethod
    def unreadable(note: str) -> str:
        return "region" if note.startswith("region") else "remap" if note.startswith("remap") else "unknown"

    def sole_cases(self, obj: Traced) -> list[Case]:

        spans = list(obj.meshes)
        for func, name, _ in obj.names:
            for match in self.uses(func, name, r"\s*\.\s*geometry\s*=(?![=>])"):
                spans.append((func, match.end(), self.expression_end(match.end())))
        cases, seen = [], set()
        targets = []
        for func, start, end in spans:
            geometry = self.gather(func, [(start, end)], obj.calls)
            for scope, name, _ in geometry.names:
                targets.append((scope, name, "", geometry.calls))
                pattern = r"(?<![\w$.])" + re.escape(name) + r"(?![\w$])"
                for edit in self.vertex_edits(scope, scope.start, scope.end, [pattern], geometry.calls):
                    if edit.at in seen or not self.visible(scope, name, edit.at):
                        continue
                    seen.add(edit.at)
                    cases.append(self.sole_case(edit.at, edit.factors, edit.note))
            for scope, made_start, made_end in geometry.made:
                cases += self.merge_cases(scope, made_start, made_end, geometry.calls)
        for func, name, _ in obj.names:
            targets.append((func, name, r"\s*\.\s*geometry", obj.calls))
            pattern = r"(?<![\w$.])" + re.escape(name) + r"\s*\.\s*geometry(?![\w$])"
            for edit in self.vertex_edits(func, func.start, func.end, [pattern], obj.calls):
                if edit.at in seen or not self.visible(func, name, edit.at):
                    continue
                seen.add(edit.at)
                cases.append(self.sole_case(edit.at, edit.factors, edit.note))
        for scope, name, via, calls in targets:
            for match in self.uses(scope, name, via + r"\s*\.\s*(scale|applyMatrix4)\s*\("):
                opened = match.end() - 1
                if match.start() in seen or self.geometry_op(scope, match.group(1), opened, calls):
                    continue
                args = self.args(opened) or []
                if match.group(1) == "scale":
                    three = self.three(scope, args) if len(args) == 1 else None
                    if three is None:
                        continue
                    factors = self.scale_factors(three, calls)
                    note = "" if factors else "unresolved: geometry.scale factors"
                else:
                    if len(args) != 1 or re.fullmatch(
                        re.escape(name) + r"\s*\.\s*matrix(?:World)?", self.code[args[0][0] : args[0][1]].strip()
                    ):
                        continue
                    got = self.matrix_factors(scope, *args[0], calls, at=match.start())
                    if got is None:
                        continue
                    factors, note = (None, "unresolved: matrix scale") if got == "unknown" else (got, "")
                seen.add(match.start())
                cases.append(self.sole_case(match.start(), factors, note))
        return cases

    def sole_case(self, at: int, factors: list | None, note: str) -> Case:

        line = self.text.count("\n", 0, at) + 1
        if factors is None:
            return Case(self.unreadable(note), "sole geometry", line, None, None, note)
        ratio, f = min((self.ratio(list(triple)), tuple(triple)) for triple in factors)
        verdict = (
            "flag"
            if ratio >= EDIT_FLAG_RATIO - 1e-9
            else "grey" if ratio > 1 + EDIT_TINY else "mirror" if any(v < 0 for v in f) else "uniform"
        )
        return Case(
            verdict,
            "sole geometry",
            line,
            round(ratio, 6),
            tuple(round(v, 6) for v in f),
            "",
            tuple(tuple(round(v, 6) for v in triple) for triple in factors[:EDIT_ALTERNATIVES]),
        )

    def merge_cases(self, func: Function, start: int, end: int, calls: dict) -> list[Case]:

        code, cases = self.code, []
        for merge in re.finditer(r"(?<![\w$])(" + NAME + r")\s*\(", code[start:end]):
            if "merge" not in merge.group(1).lower():
                continue
            for a, b in self.args(start + merge.end() - 1) or []:
                array = code[a:b].strip()
                if not re.fullmatch(NAME, array) or array in ("THREE",):
                    continue
                scope = self.owner(func, array)
                at = start + merge.start()
                for loop in self.over_array(scope, array, scope.start, "geometries"):
                    if loop.end > at and self.innermost(loop.at) is self.innermost(at):
                        continue
                    edits = self.part_edits(loop, calls)
                    if not edits:
                        continue
                    notes = list(loop.notes)
                    later = re.findall(
                        r"(?<![\w$.])" + re.escape(array) + r"\s*(?:\.\s*(?:push|unshift|splice|concat)\s*\(|"
                        r"\[[^\]\n]*\]\s*=(?!=))",
                        code[loop.end : at],
                    )
                    if later:
                        notes.append(f"geometries join the list after it ({len(later)})")
                    line = self.text.count("\n", 0, loop.at) + 1
                    cases.append(self.verdict(edits, notes, "merged list", line))
        return cases

    @staticmethod
    def problem(problem: str, axis: int) -> str:
        if problem == "unresolved":
            return f"unresolved: the factor of {AXES[axis]} cannot be read"
        return f"remap: {AXES[axis]} is not its own coordinate times a constant"

    @staticmethod
    def ratio(f: list[float]) -> float:
        sizes = [abs(v) for v in f]
        return max(sizes) / min(sizes) if min(sizes) > 0 else math.inf
