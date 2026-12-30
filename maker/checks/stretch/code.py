"""Functions, scopes and simple values in a module."""

from __future__ import annotations

import math
import re

from .text import (
    ARGUMENTS,
    ARROW,
    ASSIGNED,
    BOUND,
    CONTINUES,
    DECLARED_FUNCTION,
    DEFAULT,
    FUNCTION,
    IDENTIFIER,
    KEYWORDS,
    LEADS,
    LOOP,
    MATH,
    MATH_CALLS,
    METHOD,
    NAME,
    NUMBER,
    RETURN,
    VECTOR_CHANGE,
    Function,
    Span,
    bracket_pairs,
    name_pattern,
    without_text,
)


class Code:
    """A module with its functions, loops and simple values."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.code = without_text(text)
        self.pairs = bracket_pairs(self.code)
        self.funcs = self._functions()
        self.named: dict[str, list[Function]] = {}
        for func in self.funcs[1:]:
            if func.name:
                self.named.setdefault(func.name, []).append(func)
        self.loops = self._loops()
        self.param_names = {p.lstrip(".") for func in self.funcs for p in func.params}
        self._declares: dict[tuple[int, str], bool] = {}
        self._constants: dict[str, float | None] = {}
        self._factories: dict[str, bool] = {}

    def factory(self, name: str) -> bool:

        if name not in self._factories:
            self._factories[name] = bool(
                re.search(r"(?<![\w$.])" + re.escape(name) + r"\s*=\s*factory404\s*\(", self.code)
            )
        return self._factories[name]

    def next(self, k: int) -> int:
        n = len(self.code)
        while k < n and self.code[k].isspace():
            k += 1
        return k

    def prev(self, k: int) -> int:
        while k >= 0 and self.code[k].isspace():
            k -= 1
        return k

    def trim(self, start: int, end: int) -> Span:
        while start < end and self.code[start].isspace():
            start += 1
        while end > start and self.code[end - 1].isspace():
            end -= 1
        return start, end

    def expression_end(self, k: int) -> int:

        code, n, start = self.code, len(self.code), k
        while k < n:
            c = code[k]
            if c in "([{":
                close = self.pairs.get(k)
                if close is None:
                    return n
                k = close + 1
                continue
            if c in ",;)]}":
                return k
            if c == "\n":
                head = code[start:k].rstrip()
                after = self.next(k)
                if head and head[-1] not in CONTINUES and (after >= n or code[after] not in LEADS):
                    return k
            k += 1
        return n

    def split(self, opened: int, close: int) -> list[Span]:

        code, spans, start, k = self.code, [], opened + 1, opened + 1
        while k < close:
            c = code[k]
            if c in "([{" and k in self.pairs:
                k = self.pairs[k] + 1
                continue
            if c == ",":
                spans.append(self.trim(start, k))
                start = k + 1
            k += 1
        spans.append(self.trim(start, close))
        if spans and spans[-1][0] == spans[-1][1]:
            spans.pop()
        return spans

    def args(self, opened: int) -> list[Span] | None:
        close = self.pairs.get(opened)
        return self.split(opened, close) if close is not None and self.code[opened] == "(" else None

    def opener(self, k: int) -> int | None:

        while k >= 0:
            c = self.code[k]
            if c in ")]}":
                opened = self.pairs.get(k)
                if opened is None:
                    return None
                k = opened - 1
                continue
            if c in "([{":
                return k
            k -= 1
        return None

    def at_top(self, start: int, k: int) -> bool:

        while start < k:
            if self.code[start] in "([{" and start in self.pairs:
                close = self.pairs[start]
                if close >= k:
                    return False
                start = close + 1
            else:
                start += 1
        return True

    def _params(self, opened: int, close: int) -> tuple[tuple[str, ...], tuple[Span | None, ...]]:
        names, defaults = [], []
        for start, end in self.split(opened, close):
            rest = self.code.startswith("...", start)
            name = IDENTIFIER.match(self.code, self.next(start + 3) if rest else start, end)
            default = DEFAULT.match(self.code, name.end(), end) if name and not rest else None
            names.append(("..." if rest else "") + name.group() if name else "")
            defaults.append(self.trim(default.end(), end) if default else None)
        return tuple(names), tuple(defaults)

    def _bound(self, header: int) -> str:
        found = BOUND.search(self.code, max(0, header - 80), header)
        return found.group(1) if found and found.group(1) not in KEYWORDS else ""

    def _functions(self) -> list[Function]:
        code, pairs, n = self.code, self.pairs, len(self.code)
        found: dict[int, Function] = {}
        for match in FUNCTION.finditer(code):
            opened = match.end() - 1
            close = pairs.get(opened)
            brace = self.next(close + 1) if close is not None else n
            if brace < n and code[brace] == "{" and brace in pairs:
                name = match.group(1) or self._bound(match.start())
                method = not match.group(1) and bool(
                    re.search(r":\s*$", code[max(0, match.start() - 40) : match.start()])
                )
                found.setdefault(brace, Function(name, *self._params(opened, close), brace, pairs[brace] + 1, method))
        for match in ARROW.finditer(code):
            at = self.prev(match.start() - 1)
            if at < 0:
                continue
            if code[at] == ")":
                opened = pairs.get(at)
                if opened is None:
                    continue
                header, (params, defaults) = opened, self._params(opened, at)
            else:
                word = re.search(NAME + "$", code[max(0, at - 64) : at + 1])
                if word is None:
                    continue
                header, params, defaults = at + 1 - len(word.group()), (word.group(),), (None,)
            body = self.next(match.end())
            if body >= n:
                continue
            expression = not (code[body] == "{" and body in pairs)
            end = self.expression_end(body) if expression else pairs[body] + 1
            name = self._bound(header)
            method = bool(name) and bool(re.search(r":\s*(?:async\s+)?$", code[max(0, header - 40) : header]))
            found.setdefault(body, Function(name, params, defaults, body, end, method, expression))
        for match in METHOD.finditer(code):
            if match.group(1) in KEYWORDS or DECLARED_FUNCTION.search(code, max(0, match.start() - 16), match.start()):
                continue
            opened = match.end() - 1
            close = pairs.get(opened)
            if close is None:
                continue
            brace = close + 1
            while brace < n and code[brace] in " \t":
                brace += 1
            if brace < n and code[brace] == "{" and brace in pairs:
                found.setdefault(
                    brace, Function(match.group(1), *self._params(opened, close), brace, pairs[brace] + 1, True)
                )
        module = Function("", (), (), 0, n + 1)
        funcs = [module, *sorted(found.values(), key=lambda f: (f.start, -f.end))]
        stack: list[Function] = []
        for func in funcs:
            while stack and stack[-1].end <= func.start:
                stack.pop()
            func.parent = stack[-1] if stack else None
            func.loose = any(p.startswith("...") for p in func.params) or (
                func is not module and bool(ARGUMENTS.search(code, func.start, func.end))
            )
            stack.append(func)
        return funcs

    def _loops(self) -> list[Span]:
        code, n, spans = self.code, len(self.code), []
        for match in LOOP.finditer(code):
            if match.group().startswith("do"):
                body = self.next(match.end())
            else:
                close = self.pairs.get(match.end() - 1)
                if close is None:
                    continue
                body = self.next(close + 1)
            if body >= n or code[body] == ";":
                continue
            if code[body] == "{" and body in self.pairs:
                spans.append((body, self.pairs[body] + 1))
            else:
                end = body
                while end < n and code[end] != ";":
                    end = self.pairs[end] + 1 if code[end] in "([{" and end in self.pairs else end + 1
                spans.append((body, end + 1))
        return spans

    def innermost(self, k: int) -> Function:
        best = self.funcs[0]
        for func in self.funcs:
            if func.start > k:
                break
            if k < func.end:
                best = func
        return best

    def in_loop(self, func: Function, k: int) -> bool:
        return any(func.start <= start <= k < end for start, end in self.loops)

    def declares(self, func: Function, name: str) -> bool:
        key = (id(func), name)
        if key not in self._declares:
            declared = re.compile(
                r"\b(?:const|let|var|function|class)\s+" + re.escape(name) + r"(?![\w$])|"
                r"\b(?:const|let|var)\s*[\[{][^=;]*(?<![\w$.])" + re.escape(name) + r"(?![\w$])[^=;]*[\]}]\s*="
            )
            self._declares[key] = (
                name in func.params
                or "..." + name in func.params
                or bool(declared.search(self.code, func.start, func.end))
            )
        return self._declares[key]

    def visible(self, func: Function, name: str, k: int) -> bool:

        inner: Function | None = self.innermost(k)
        while inner is not None and inner is not func:
            if self.declares(inner, name):
                return False
            inner = inner.parent
        return inner is func

    def owner(self, func: Function, name: str) -> Function:

        scope: Function | None = func
        while scope is not None:
            if self.declares(scope, name):
                return scope
            scope = scope.parent
        return self.funcs[0]

    def uses(self, func: Function, name: str, suffix: str) -> list[re.Match[str]]:
        return [
            m
            for m in name_pattern(name, suffix).finditer(self.code, func.start, func.end)
            if self.visible(func, name, m.start())
        ]

    def single_value(self, func: Function, name: str) -> Span | None:

        assigned = self.uses(func, name, ASSIGNED)
        if len(assigned) != 1 or self.uses(func, name, VECTOR_CHANGE):
            return None
        return assigned[0].end(), self.expression_end(assigned[0].end())

    def resolve(self, name: str, k: int) -> Function | None:

        best, depth = None, -1
        for func in self.named.get(name, ()):
            scope = func.parent
            if func.method or scope is None or not scope.start <= k < scope.end:
                continue
            if scope.start >= depth:
                best, depth = func, scope.start
        return best

    def returns(self, func: Function) -> list[Span]:
        if func.expression:
            return [self.trim(func.start, func.end)]
        spans = []
        for match in RETURN.finditer(self.code, func.start, func.end):
            if self.innermost(match.start()) is func:
                start = self.next(match.end())
                span = self.trim(start, self.expression_end(start))
                if span[0] < span[1]:
                    spans.append(span)
        return spans

    def number(self, text: str, depth: int = 0) -> float | None:

        tokens: list[object] = []
        k, n = 0, len(text)
        while k < n:
            match = NUMBER.match(text, k)
            if match is None or match.end() == k:
                return None
            number, operator, name = match.groups()
            if number is not None:
                tokens.append(float(int(number, 16)) if number[:2] in ("0x", "0X") else float(number))
            elif operator is not None:
                tokens.append(operator)
            elif name is not None:
                tokens.append(("name", re.sub(r"\s+", "", name)))
            k = match.end()
        position = [0]

        def peek() -> object:
            return tokens[position[0]] if position[0] < len(tokens) else None

        def take() -> object:
            position[0] += 1
            return tokens[position[0] - 1]

        def expression() -> float:
            value = term()
            while peek() in ("+", "-"):
                value = value + term() if take() == "+" else value - term()
            return value

        def term() -> float:
            value = unary()
            while peek() in ("*", "/", "%"):
                operator, right = take(), unary()
                value = (
                    value * right if operator == "*" else value / right if operator == "/" else math.fmod(value, right)
                )
            return value

        def unary() -> float:
            if peek() in ("-", "+"):
                return -unary() if take() == "-" else unary()
            value = atom()
            if peek() == "**":
                take()
                value = value ** unary()
            return value

        def atom() -> float:
            token = take()
            if isinstance(token, float):
                return token
            if token == "(":
                value = expression()
                if take() != ")":
                    raise ValueError
                return value
            if isinstance(token, tuple):
                name = token[1]
                if name in MATH:
                    return MATH[name]
                if name in MATH_CALLS and take() == "(":
                    value = expression()
                    if take() != ")":
                        raise ValueError
                    return float(MATH_CALLS[name](value))
                if "." not in name:
                    value = self.constant(name, depth)
                    if value is not None:
                        return value
            raise ValueError

        try:
            value = expression()
            if position[0] != len(tokens) or isinstance(value, complex) or not math.isfinite(value):
                return None
            return float(value)
        except (ValueError, ZeroDivisionError, OverflowError, IndexError, TypeError):
            return None

    def constant(self, name: str, depth: int) -> float | None:

        if depth >= 3 or name in self.param_names:
            return None
        if name not in self._constants:
            self._constants[name] = None
            declared = list(re.finditer(r"\b(?:const|let|var)\s+" + re.escape(name) + ASSIGNED, self.code))
            assigned = re.findall(r"(?<![\w$.])" + re.escape(name) + r"\s*(?:[-+*/%]?=(?![=>])|\+\+|--)", self.code)
            if len(declared) == 1 and len(assigned) == 1:
                start = declared[0].end()
                self._constants[name] = self.number(self.text[start : self.expression_end(start)], depth + 1)
        return self._constants[name]

    def key(self, func: Function, start: int, end: int, calls: dict, depth: int = 0) -> tuple[str, object]:

        text = self.text[start:end].strip()
        if depth < 2 and text in func.params and re.fullmatch(NAME, text) and calls.get(id(func)):
            index, found = func.params.index(text), set()
            for caller, args in calls[id(func)]:
                if index < len(args):
                    found.add(self.key(caller, *args[index], calls, depth + 1))
                elif func.defaults[index] is not None:
                    found.add(self.key(func, *func.defaults[index], calls, depth + 1))
                else:
                    found.add(("t", "undefined"))
            if len(found) == 1:
                return found.pop()
        value = self.number(text)
        return ("n", round(value, 9)) if value is not None else ("t", re.sub(r"\s+", "", text))

    def same(self, func: Function, spans: list[Span], calls: dict) -> bool:
        return len({self.key(func, start, end, calls) for start, end in spans}) == 1
