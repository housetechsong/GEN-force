"""Which statements run together, and under which conditions."""

from __future__ import annotations

import itertools
import math
import re

from .cases import (
    EDIT_ALTERNATIVES,
    EDIT_FLAG_RATIO,
    EDIT_TINY,
    HAS_KIND,
    KEYWORD,
    LACKS_KIND,
    PRESENCE,
    Case,
    depth_limited,
)
from .text import CONTINUES, LEADS, NAME, Function, Span


class Flow:
    """Which statements run together, and under which conditions."""

    def stepped(self, func: Function, name: str) -> bool:

        pattern = re.compile(r"(?:\+\+|--)\s*(" + re.escape(name) + r")(?![\w$])")
        return any(self.visible(func, name, m.start(1)) for m in pattern.finditer(self.code, func.start, func.end))

    def together(self, cases: list[Case]) -> Case | None:

        whole = [case for case in cases if case.verdict in ("flag", "grey") and case.factors is not None]
        if len(whole) < 2:
            return None
        options = [list(case.alternatives) or [case.factors] for case in whole]
        if math.prod(len(o) for o in options) > 4 * EDIT_ALTERNATIVES:
            options = [[case.factors] for case in whole]
        lowest, lowest_factors = math.inf, None
        for combo in itertools.product(*options):
            f = [1.0, 1.0, 1.0]
            for triple in combo:
                f = [a * b for a, b in zip(f, triple)]
            ratio = self.ratio(f)
            if ratio < lowest:
                lowest, lowest_factors = ratio, tuple(round(v, 6) for v in f)
        if lowest_factors is None or lowest <= 1 + EDIT_TINY:
            return None
        verdict = "flag" if lowest >= EDIT_FLAG_RATIO - 1e-9 else "grey"
        return Case(
            verdict,
            "loops together",
            min(case.line for case in whole),
            round(lowest, 6),
            lowest_factors,
            f"{len(whole)} loops, each over every part, multiplied",
        )

    @depth_limited
    def statement_end(self, k: int, hi: int) -> int:

        code, n = self.code, min(hi, len(self.code))
        if k >= n:
            return n
        if code[k] == "{":
            close = self.pairs.get(k)
            return min(close + 1, n) if close is not None else n
        match = KEYWORD.match(code, k)
        if match and match.group(1):
            close = self.pairs.get(match.end() - 1)
            if close is None:
                return n
            end = self.statement_end(self.next(close + 1), hi)
            if match.group(1) == "if":
                after = self.next(end)
                if self.word_at(after, "else"):
                    return self.statement_end(self.next(after + 4), hi)
            return end
        if match and match.group(2):
            end = self.statement_end(self.next(k + len(match.group(2))), hi)
            if match.group(2) == "do":
                tail = re.compile(r"\s*while\s*\(").match(code, end)
                close = self.pairs.get(tail.end() - 1) if tail else None
                return close + 1 if close is not None else end
            if match.group(2) == "try":
                while True:
                    tail = re.compile(r"\s*(?:catch\s*(?:\([^)]*\))?\s*|finally\s*)\{").match(code, end)
                    close = self.pairs.get(tail.end() - 1) if tail else None
                    if close is None:
                        break
                    end = close + 1
            return end
        if match and match.group(3):
            brace = code.find("{", match.end())
            close = self.pairs.get(brace) if brace >= 0 else None
            return close + 1 if close is not None else n
        j = k
        while j < n:
            c = code[j]
            if c in "([{":
                close = self.pairs.get(j)
                if close is None:
                    return n
                j = close + 1
                continue
            if c == ";":
                return j + 1
            if c in ")]}":
                return j
            if c == "\n":
                head = code[k:j].rstrip()
                after = self.next(j)
                if head and head[-1] not in CONTINUES and (after >= n or code[after] not in LEADS):
                    return j
            j += 1
        return n

    def word_at(self, k: int, word: str) -> bool:
        end = k + len(word)
        code = self.code
        return code.startswith(word, k) and not (end < len(code) and (code[end].isalnum() or code[end] in "_$"))

    def statements(self, lo: int, hi: int) -> list[Span]:
        out, k = [], self.next(lo)
        while k < hi:
            if self.code[k] in ";,":
                k = self.next(k + 1)
                continue
            if self.code[k] in ")]}":
                break
            end = max(self.statement_end(k, hi), k + 1)
            out.append((k, end))
            k = self.next(end)
        return out

    @depth_limited
    def walk(self, lo: int, hi: int, conds: list, out: list, callback: bool, inner: bool) -> None:

        conds = list(conds)
        for s0, s1 in self.statements(lo, hi):
            code = self.code
            if code[s0] == "{":
                self.walk(s0 + 1, s1 - 1, conds, out, callback, inner)
                continue
            match = KEYWORD.match(code, s0)
            word = (
                (match.group(1) or match.group(2) or (match.group(3) and "function") or match.group(4))
                if match
                else None
            )
            if word == "if":
                close = self.pairs.get(match.end() - 1)
                if close is None:
                    continue
                cond = (match.end(), close)
                body = self.next(close + 1)
                end = self.statement_end(body, s1)
                self.walk_one(body, end, conds + [(cond, True)], out, callback, inner)
                after = self.next(end)
                otherwise = self.word_at(after, "else") and after < s1
                if otherwise:
                    self.walk_one(self.next(after + 4), s1, conds + [(cond, False)], out, callback, inner)
                if not otherwise and self.leaves(body, end, callback, inner):
                    conds = conds + [(cond, False)]
                continue
            if word in ("for", "while", "with", "do"):
                if word == "do":
                    body = self.next(s0 + 2)
                else:
                    close = self.pairs.get(match.end() - 1)
                    if close is None:
                        continue
                    body = self.next(close + 1)
                out.append((s0, body, conds))
                self.walk_one(body, self.statement_end(body, s1), conds, out, callback, inner or word != "with")
                continue
            if word == "try":
                block = self.next(s0 + 3)
                if block < s1 and self.code[block] == "{" and block in self.pairs:
                    self.walk(block + 1, self.pairs[block], conds, out, callback, inner)
                    rest = self.next(self.pairs[block] + 1)
                    if rest < s1:
                        out.append((rest, s1, conds + [((rest, rest), True)]))
                    continue
            if word in ("switch", "try", "else"):
                out.append((s0, s1, conds + [((s0, s0), True)]))
                continue
            if word == "function":
                continue
            out.append((s0, s1, conds))

    def walk_one(self, lo: int, hi: int, conds: list, out: list, callback: bool, inner: bool) -> None:
        if lo < hi and self.code[lo] == "{":
            self.walk(lo + 1, hi - 1, conds, out, callback, inner)
        else:
            self.walk(lo, hi, conds, out, callback, inner)

    @depth_limited
    def leaves(self, lo: int, hi: int, callback: bool, inner: bool) -> bool:

        if lo < hi and self.code[lo] == "{":
            parts = self.statements(lo + 1, hi - 1)
            return bool(parts) and self.leaves(*parts[-1], callback, inner)
        match = re.compile(r"(return|continue|break)\b").match(self.code, lo)
        if not match:
            return False
        return match.group(1) == "return" or not inner

    def guards_at(self, out: list, k: int) -> list | None:

        code = self.code
        for s0, s1, conds in out:
            if not s0 <= k < s1:
                continue
            found, left, j = list(conds), s0, s0
            while j < k:
                c = code[j]
                if c in "([{" and j in self.pairs:
                    if self.pairs[j] >= k:
                        break
                    j = self.pairs[j] + 1
                    continue
                if code.startswith("&&", j) or code.startswith("||", j):
                    found.append(((left, j), code[j] == "&"))
                    j += 2
                    left = j
                    continue
                if c == "?" and not code.startswith("?.", j) and not code.startswith("??", j):
                    colon = self.ternary(j + 1, s1)
                    found.append(((left, j), colon is None or k < colon))
                    if colon is not None and k > colon:
                        j = colon + 1
                    else:
                        j += 1
                    left = j
                    continue
                if (
                    c == "="
                    and not code.startswith("==", j)
                    and code[j - 1] not in "=!<>"
                    and not code.startswith("=>", j)
                ):
                    left = j + 1
                j += 1
            return found
        return None

    def ternary(self, start: int, end: int) -> int | None:

        k, depth = start, 0
        while k < end:
            c = self.code[k]
            if c in "([{" and k in self.pairs:
                k = self.pairs[k] + 1
                continue
            if c == "?" and not self.code.startswith("?.", k):
                depth += 1
            elif c == ":":
                if depth == 0:
                    return k
                depth -= 1
            k += 1
        return None

    def atoms(self, start: int, end: int, negated: bool = False) -> list[tuple[str, bool]]:

        while start < end and self.text[start].isspace():
            start += 1
        while end > start and self.text[end - 1].isspace():
            end -= 1
        code, cuts, k = self.code, [], start
        while k < end:
            c = code[k]
            if c in "([{" and k in self.pairs:
                k = self.pairs[k] + 1
                continue
            if code.startswith("&&", k) or code.startswith("||", k):
                cuts.append(k)
                k += 2
                continue
            k += 1
        if cuts:
            out, last = [], start
            for cut in cuts:
                out += self.atoms(last, cut, negated)
                last = cut + 2
            return out + self.atoms(last, end, negated)
        while start < end and code[start] == "!" and not code.startswith("!=", start):
            negated = not negated
            start = self.next(start + 1)
        if start < end and code[start] == "(" and self.pairs.get(start) == end - 1:
            return self.atoms(start + 1, end - 1, negated)
        return [(re.sub(r"\s+", "", self.text[start:end]), negated)] if start < end else []

    def condition(
        self, span: Span, holders: list[str], dedup: set[str], plain: tuple[str, ...] = (), polarity: bool | None = None
    ) -> tuple[str | None, bool, bool]:

        if span[0] == span[1]:
            return f"@{span[0]}", False, False
        atoms = self.atoms(*span)
        if polarity is not None and len(atoms) == 1:
            atom, negated = atoms[0]
            kind = self.kind_test(atom, holders, dedup, plain)
            if kind is not None:
                if (polarity != negated) == (kind == "has"):
                    return None, True, False
                return atom, False, negated
        tests, presence = [], False
        for atom, negated in atoms:
            if atom in plain or self.is_presence(atom, holders, dedup):
                presence = True
                continue
            tests.append((atom, negated))
        if not tests:
            return None, presence, False
        holder = "(?:" + "|".join(re.escape(h) for h in holders) + ")"
        if len(tests) == 1:
            atom, negated = tests[0]
            return ("inst" if re.fullmatch(holder + r"\.isInstancedMesh", atom) else atom), presence, negated
        return "&".join(sorted(("!" if n else "") + a for a, n in tests)), presence, False

    @staticmethod
    def is_presence(test: str, holders: list[str], dedup: set[str]) -> bool:
        holder = "(?:" + "|".join(re.escape(h) for h in holders) + ")"
        if re.fullmatch(holder + r"(?:\.[A-Za-z_$][\w$]*)+", test) and PRESENCE.search(test):
            return True
        if re.fullmatch(r"Array\.isArray\(" + holder + r"\.material\)", test):
            return True
        if re.fullmatch(holder + r"\.type(?:===|==|!==|!=)(['\"])\w*\1", test):
            return True
        found = re.fullmatch(r"(" + NAME + r")\.has\(.*\)", test)
        return bool(found and found.group(1) in dedup)

    @staticmethod
    def kind_test(test: str, holders: list[str], dedup: set[str], plain: tuple[str, ...]) -> str | None:

        if test in plain:
            return "has"
        holder = "(?:" + "|".join(re.escape(h) for h in holders) + ")"
        found = re.fullmatch(holder + r"((?:\.[A-Za-z_$][\w$]*)+)", test)
        if found:
            props = found.group(1).split(".")[1:]
            if props == ["count"]:
                return "lacks"
            return "has" if props[-1] in HAS_KIND else "lacks" if props[-1] in LACKS_KIND else None
        typed = re.fullmatch(holder + r"\.type(===|==|!==|!=)(['\"])(\w*)\2", test)
        if typed:
            mesh = typed.group(3) in ("Mesh", "SkinnedMesh")
            return "has" if mesh != typed.group(1).startswith("!") else "lacks"
        found = re.fullmatch(r"(" + NAME + r")\.has\(.*\)", test)
        return "lacks" if found and found.group(1) in dedup else None

    def top_question(self, start: int, end: int) -> int | None:
        k = start
        while k < end:
            c = self.code[k]
            if c in "([{" and k in self.pairs:
                k = self.pairs[k] + 1
                continue
            if c == "?" and not self.code.startswith("?.", k) and not self.code.startswith("??", k):
                return k
            k += 1
        return None

    @staticmethod
    def skips_itself(guard: tuple[str, bool], parts: list[str], itself: set[str]) -> bool:

        test, polarity = guard
        found = re.fullmatch(r"(" + NAME + r")(===|==|!==|!=)(" + NAME + r")", test)
        if not found:
            return False
        a, op, b = found.groups()
        if not ((a in parts and b in itself) or (b in parts and a in itself)):
            return False
        return polarity == op.startswith("!")

    def header(self, func: Function) -> int | None:

        code = self.code
        k = self.prev(func.start - 1)
        if k > 0 and code[k] == ">" and code[k - 1] == "=":
            k = self.prev(k - 2)
            if k >= 0 and code[k] == ")":
                opened = self.pairs.get(k)
                return opened
            word = re.search(NAME + "$", code[max(0, k - 64) : k + 1])
            return k + 1 - len(word.group()) if word else None
        if k >= 0 and code[k] == ")":
            opened = self.pairs.get(k)
            if opened is None:
                return None
            word = re.compile(r"\bfunction\b\s*\*?\s*(?:" + NAME + r")?\s*$").search(code, max(0, opened - 80), opened)
            return word.start() if word else None
        return None
