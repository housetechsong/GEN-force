"""How parts are attached, detached and passed to helpers."""

from __future__ import annotations

import re

from .cases import CLEAR, MESH_START, NOT_NODE_MADE, NOT_NODES
from .text import ASSIGNED, CALLEE, DECLARED_FUNCTION, KEYWORDS, NAME, Function, Span, Traced


class Tree:
    """How parts are attached, detached and passed to helpers."""

    def attachments(self, func: Function, lo: int, hi: int, skip: list[Span] | None = None, depth: int = 0) -> int:

        code, count = self.code, 0
        skip = [
            *(skip or []),
            *(
                (f.start, f.end)
                for f in self.funcs[1:]
                if f is not func and lo <= f.start < hi and f.name and self.declared(f)
            ),
        ]
        skip += self.rebuilds(lo, hi)
        adds = (
            r"(?<![\w$])(" + NAME + r")\s*\.\s*(?:add|attach)\s*(?:\.\s*(?:apply|call)\s*)?\(|\.\s*children\s*\.\s*"
            r"(?:push|unshift|splice)\s*\("
        )
        for match in re.finditer(adds, code[lo:hi]):
            k = lo + match.start()
            if any(a <= k < b for a, b in skip):
                continue
            receiver = match.group(1)
            if receiver and (self.is_set(receiver, k) or self.not_a_node(receiver, k)):
                continue
            count += 1
        for match in re.finditer(r"(?<![\w$.])(" + NAME + r")\s*\.\s*(?:repeat|ring|group|seam)\s*\(", code[lo:hi]):
            if self.factory(match.group(1)) and not any(a <= lo + match.start() < b for a, b in skip):
                count += 1
        if depth < 3:
            found = [
                (lo + m.start(1), m.group(1), False)
                for m in re.finditer(r"(?<![\w$.])(" + NAME + r")\s*\(", code[lo:hi])
            ]
            found += [
                (lo + m.start(1), m.group(1), True)
                for m in re.finditer(r"\.\s*(" + NAME + r")\s*\(", code[lo:hi])
                if any(f.method for f in self.named.get(m.group(1), ()))
            ]
            for k, name, method in sorted(found):
                if (
                    name in KEYWORDS
                    or any(a <= k < b for a, b in skip)
                    or DECLARED_FUNCTION.search(code, max(0, k - 16), k)
                ):
                    continue
                if method:
                    methods = [f for f in self.named.get(name, ()) if f.method]
                    target = methods[0] if len(methods) == 1 else None
                else:
                    target = self.resolve(name, k)
                if target is None or target is func:
                    continue
                if id(target) not in self._attaching:
                    self._attaching[id(target)] = False
                    self._attaching[id(target)] = (
                        not self.rebuilder(target)
                        and self.attachments(target, target.start, target.end, None, depth + 1) > 0
                    )
                if self._attaching[id(target)]:
                    count += 1
        return count

    def rebuilds(self, lo: int, hi: int) -> list[Span]:

        code, spans = self.code, []
        removal = re.compile(
            r"\.\s*(?:remove|removeFromParent)\s*\(|\.\s*children\s*\.\s*(?:length\s*=(?!=)|splice\s*\()"
        )
        for match in re.finditer(r"\b(?:for|while)\s*\(", code[lo:hi]):
            k = lo + match.start()
            close = self.pairs.get(lo + match.end() - 1)
            if close is None:
                continue
            body = self.next(close + 1)
            end = self.statement_end(body, hi)
            if removal.search(code, body, end):
                spans.append((k, end))
        for func in self.funcs[1:]:
            if (
                lo <= func.start < hi
                and not (func.name and self.declared(func))
                and removal.search(code, func.start, func.end)
            ):
                spans.append((func.start, func.end))
        for clear in CLEAR.finditer(code, lo, hi):
            if clear.group(1) and self.is_set(clear.group(1), clear.start()):
                continue
            spans.append((clear.start(), hi))
            break
        return spans

    def not_a_node(self, name: str, k: int) -> bool:

        before = self.prev(k - 1)
        if before >= 0 and self.code[before] == ".":
            return name in NOT_NODES
        scope = self.owner(self.innermost(k), name)
        assigned = self.uses(scope, name, ASSIGNED)
        return bool(assigned) and all(NOT_NODE_MADE.match(self.code, match.end()) for match in assigned)

    def rebuilder(self, func: Function) -> bool:

        code = self.code
        removes = re.compile(r"\.\s*(?:remove|removeFromParent|clear)\s*\(").search(code, func.start, func.end)
        visits = re.compile(r"\.\s*children\b|\.\s*traverse(?:Visible)?\s*\(").search(code, func.start, func.end)
        return bool(removes and visits)

    def call_sites(self, func: Function) -> list[tuple[Function, int]]:

        code = self.code
        head = self.header(func)
        if head is not None:
            before = self.prev(head - 1)
            if before >= 0 and code[before] in "(,":
                opened = self.opener(head - 1)
                if opened is not None and code[opened] == "(" and opened in self.pairs:
                    callee = CALLEE.search(code, max(0, opened - 80), opened)
                    if callee and callee.group(2) not in KEYWORDS:
                        return [(self.innermost(opened), self.pairs[opened] + 1)]
        if not func.name or func.method:
            return []
        sites = []
        for match in re.finditer(r"(?<![\w$.])" + re.escape(func.name) + r"\s*\(", code):
            k = match.start()
            if DECLARED_FUNCTION.search(code, max(0, k - 16), k) or func.start <= k < func.end:
                continue
            close = self.pairs.get(match.end() - 1)
            if close is None or self.resolve(func.name, k) is not func:
                continue
            after = self.next(close + 1)
            if after < len(code) and code[after] == "{":
                continue
            sites.append((self.innermost(k), close + 1))
        return sites

    def entry(self, func: Function, pos: int, main: Function, depth: int = 0) -> int | None:

        if func is main:
            return pos
        if depth >= 4 or func.parent is None:
            return None
        key = (id(func), pos, id(main), depth)
        if key in self._entries:
            return self._entries[key]
        best = None
        for caller, end in self.call_sites(func):
            got = self.entry(caller, end, main, depth + 1)
            if got is not None and (best is None or got > best):
                best = got
        self._entries[key] = best
        return best

    def nested(self, obj: Traced) -> bool:

        for func, name, _ in obj.names:
            for match in self.uses(func, name, r"\s*\.\s*add\s*\("):
                for start, end in self.args(match.end() - 1) or []:
                    text = self.code[start:end].strip()
                    scope = self.innermost(start)
                    if re.fullmatch(NAME, text):
                        if self.attaches(self.owner(scope, text), text):
                            return True
                    elif not MESH_START.match(text):
                        child = self.gather(scope, [(start, end)], obj.calls)
                        if any(self.attaches(f, n) for f, n, _ in child.names):
                            return True
        return False
