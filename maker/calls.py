"""Sends requests to the models, waits when a service is busy, asks another model when one is out of order, and books
what each request costs."""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any, Protocol

import httpx
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError
from witness_client import ExchangePending, RenderUnavailable, WitnessError

from . import budget, edits
from . import settings as s

Content = list[dict[str, Any]]


class Models(Protocol):
    def create(self, *, request_id: int, **params: Any) -> Any: ...


class CallFailed(Exception):
    """A request failed for good. The photo has to be tried again later."""


DROPPED = (httpx.TransportError, ConnectionError, TimeoutError)  # lost connections that arrive as they are

# After these the photo must be tried again later. Most other errors end with the best version so far.
SERVICE_DOWN = (ExchangePending, WitnessError, RenderUnavailable)
TRY_LATER = (APIConnectionError, CallFailed, *SERVICE_DOWN, *(DROPPED if s.CALL_DROP_WAITS else ()))


class _Lost(Exception):
    """The provider failed and the failure is on record, so a replay will meet it too. Another model may take over."""


@dataclass
class Call:
    id: int
    model: str
    effort: str
    instructions: str
    content: Content
    cap: int  # most output tokens to ask for
    answer: dict[str, Any] | None = None  # format of a JSON answer
    kind: str = ""  # "edit" or "whole" for a request that improves a module
    numbered: bool = False  # the edits refer to line numbers, and the complete ones count when the rest is cut off
    held: int = 0  # output tokens to set aside, 0 for the usual amount
    limit: float = budget.USABLE  # how far this request may use up the credits
    after: tuple[float, ...] = ()  # costs of the questions that follow it
    alone: bool = False  # when it is lost, no other model takes over
    losable: bool = False  # waits only shortly for a busy provider
    patient: bool = False  # waits long although another model could take over
    spare: Call | None = None  # what is sent when this one is lost
    reserved: float = 0.0

    @property
    def _chars(self) -> int:
        return len(self.instructions) + sum(len(part.get("text", "")) for part in self.content)

    @property
    def _images(self) -> int:
        return sum(part["type"] == "input_image" for part in self.content)

    @property
    def expected_input(self) -> int:
        return budget.input_tokens(self._chars, self._images)

    def estimate(self, output: int) -> float:
        return budget.cost(self.model, self.expected_input, output)

    @property
    def usual_cost(self) -> float:
        return self.estimate(budget.expected_output(self.model, self.cap))

    @property
    def planned_cost(self) -> float:
        return self.estimate(min(self.held, self.cap)) if self.held else self.usual_cost

    @property
    def full_cost(self) -> float:
        return self.estimate(self.cap)

    @property
    def careful_cost(self) -> float:
        """Like `full_cost`, but expecting more input."""
        tokens = budget.input_tokens(self._chars, self._images, budget.CHARS_PER_TOKEN_CAREFUL)
        return budget.cost(self.model, tokens, self.cap)

    @property
    def last_cost(self) -> float:
        """What a request that may use the last credits sets aside."""
        return max(self.careful_cost, self.full_cost)

    @property
    def uses_last_credits(self) -> bool:
        return self.limit == budget.USABLE_LAST


def spare_id(number: int) -> int:
    if s.ID_COMPARE <= number < s.ID_LINES:
        return number + 500
    return number + (50 if number % 100 == 0 else 20000)


class Desk:
    """All requests of one photo go through here."""

    def __init__(self, models: Models, pool: ThreadPoolExecutor) -> None:
        self.budget = budget.Budget()
        self.cut_off: set[int] = set()  # ids of requests whose reply hit the output cap
        self.last_output: dict[str, int] = {}  # by kind of request
        self.unseen_input = 0  # by how many tokens the input of a rewrite was larger than expected, at most
        self.lost: set[str] = set()  # models that are out of order
        self.finisher_losses = 0
        self._capture_retries = s.CALL_CAPTURE_RETRIES
        self._lock = threading.Lock()
        self._models, self._pool = models, pool

    def fits(self, call: Call, after: Sequence[float] = ()) -> bool:
        """Whether the call fits now, with the questions that follow it, and also when it uses its whole output cap."""
        planned = self.budget.allows([call.planned_cost], keep_calls=len(after), keep_credits=sum(after))
        return planned and self.fits_in_full(call)

    def fits_in_full(self, call: Call, others: Sequence[float] = ()) -> bool:
        return self.budget.allows([*others, call.full_cost], limit=budget.USABLE_HARD)

    def fits_last(self, costs: Sequence[float]) -> bool:
        return self.budget.allows(costs, limit=budget.USABLE_LAST)

    def capped(self, kind: str, cap: int) -> int:
        last = self.last_output.get(kind)
        return min(cap, max(s.CAP_FLOOR, int(s.CAP_SLOPE * last + s.CAP_MARGIN))) if last else cap

    # ---- sending ----

    def send_one(self, call: Call) -> Any:
        return self.send([call])[0]

    def send(self, calls: Sequence[Call]) -> list[Any]:
        """The replies, with None for a request that did not fit the budget or got no usable reply."""
        for call in calls:
            self._prepare(call)
        waiting = [self._pool.submit(self._send, call) if admitted else None for call, admitted in self._admit(calls)]
        replies: list[Any] = []
        spares: dict[int, Call] = {}
        for at, future in enumerate(waiting):
            try:
                replies.append(future.result() if future else None)
            except _Lost:
                replies.append(None)
                spare = calls[at].spare
                if spare is not None:
                    spares[at] = spare
        if spares:
            for at, reply in zip(spares, self.send(self._affordable(list(spares.values()))), strict=True):
                replies[at] = reply
        return replies

    def _prepare(self, call: Call) -> None:
        """Avoids models that are out of order, and decides who takes over when this request is lost."""
        if call.model in self.lost:
            call.model = {s.SOL: s.SOL_OLD, s.FINISHER: s.CAREFUL}.get(call.model, call.model)
        if call.alone:
            call.losable = True
        elif call.spare is None and (call.model != s.SOL_OLD or call.effort == "max"):
            call.spare = self._spare(call)
            call.losable, call.patient = True, _waits_long(call)

    @staticmethod
    def _spare(call: Call) -> Call:
        model, effort, cap = s.SOL_OLD, call.effort, call.cap
        if call.model == s.FINISHER:
            model = s.CAREFUL
        elif effort == "max":
            effort, cap = "xhigh", min(cap, s.OUTPUT_BY_EFFORT["xhigh"])
        return replace(
            call, id=spare_id(call.id), model=model, effort=effort, cap=cap, kind="",
            spare=None, losable=True, patient=_waits_long(call), reserved=0.0,
        )  # fmt: skip

    def _affordable(self, spares: list[Call]) -> list[Call]:
        """CAREFUL costs as much as FINISHER. When the credits have become too short for it, SOL_OLD takes over."""
        fitting = self._fitting(spares)
        return [
            spare if fit or spare.model != s.CAREFUL else self._spare(spare)
            for spare, fit in zip(spares, fitting, strict=True)
        ]

    def _fitting(self, calls: Sequence[Call]) -> list[bool]:
        """Which of these requests fit together when each uses its whole output cap."""
        accepted: list[float] = []
        fitting = []
        for call in calls:
            cost = call.full_cost
            fitting.append(self.budget.allows([*accepted, cost], limit=budget.USABLE_HARD))
            if fitting[-1]:
                accepted.append(cost)
        return fitting

    def _admit(self, calls: Sequence[Call]) -> list[tuple[Call, bool]]:
        admitted = []
        for call, fit in zip(calls, self._fitting(calls), strict=True):
            last = call.uses_last_credits
            call.reserved = call.last_cost if last else call.planned_cost
            admitted.append((call, (fit or last) and self.budget.reserve(call.reserved, call.limit)))
        return admitted

    def _send(self, call: Call) -> Any:
        params: dict[str, Any] = {
            "model": call.model,
            "store": False,
            "service_tier": "default",
            "reasoning": {"effort": call.effort},
            "max_output_tokens": min(call.cap, s.OUTPUT_HARD_LIMIT),
            "instructions": call.instructions,
            "input": [{"role": "user", "content": call.content}],
        }
        if call.answer is not None:
            params["text"] = call.answer
        usage, lost = None, False
        try:
            reply = self._patiently(call, params)
            usage = reply.usage
            if usage is None:
                raise CallFailed(f"call {call.id}: reply without usage")
            return reply if self._usable(call, reply) else None
        except _Lost:
            lost = True
            self._note_loss(call)
            raise
        except APIConnectionError:
            raise
        except APIError as error:
            raise CallFailed(f"call {call.id}: {error}") from error
        except ValueError as error:
            if not any(sign in str(error).lower() for sign in s.CALL_LOGIN_SIGNS):
                raise
            raise CallFailed(f"call {call.id}: {error}") from error
        finally:
            if lost:
                self.budget.release(call.reserved)
            else:
                self.budget.settle(call.reserved, self._charge(call, usage))

    def _note_loss(self, call: Call) -> None:
        if call.patient:  # it waited long, so the model is really out of order
            self.lost.add(call.model)
        if call.model == s.FINISHER:
            with self._lock:
                self.finisher_losses += 1
                if self.finisher_losses >= s.FINISHER_LOSSES:
                    self.lost.add(s.FINISHER)

    def _usable(self, call: Call, reply: Any) -> bool:
        if call.kind:
            unseen = int(getattr(reply.usage, "input_tokens", 0) or 0) - call.expected_input
            self.unseen_input = max(self.unseen_input, unseen)
        reason = getattr(reply.incomplete_details, "reason", None) if reply.status == "incomplete" else None
        if reason == "max_output_tokens":
            self.cut_off.add(call.id)
            if call.kind:
                self.last_output.pop(call.kind, None)
        elif call.kind and call.model == s.SOL and call.effort != "max":
            self.last_output[call.kind] = int(getattr(reply.usage, "output_tokens", 0) or 0)
        if reply.status == "completed":
            return True
        # Line edits that were complete before the reply was cut off can still be used.
        return call.numbered and call.id in self.cut_off and edits.count_line_edits(reply.output_text) > 0

    @staticmethod
    def _charge(call: Call, usage: Any) -> float:
        if usage is not None:
            return budget.cost(call.model, getattr(usage, "input_tokens", 0), getattr(usage, "output_tokens", 0))
        return max(call.reserved, call.full_cost) if call.held else call.reserved

    # ---- waiting ----

    def _patiently(self, call: Call, params: dict[str, Any]) -> Any:
        waits = iter(s.CALL_OVERLOAD_WAITS_SPARED if call.losable and not call.patient else s.CALL_OVERLOAD_WAITS)
        drops, timeouts = iter(s.CALL_DROP_WAITS), 0
        while True:
            try:
                return self._models.create(request_id=call.id, **params)
            except APITimeoutError:  # the request goes on, and the same id joins it again
                timeouts += 1
                if timeouts == s.CALL_TIMEOUT_TRIES:
                    raise
            except DROPPED:
                wait = next(drops, None)
                if wait is None:
                    raise
                time.sleep(wait)
            except APIError as error:
                wait = next(drops, None) if _is_dropped(error) else None
                if wait is not None:  # the same id goes on where the request stopped, and nothing is charged twice
                    time.sleep(wait)
                    continue
                if call.spare is not None and not call.patient and s.CALL_CAPTURE_FAILED in str(error):
                    if self._takes_capture_retry():
                        continue
                    raise _Lost(f"call {call.id}: {error}") from error
                wait = next(waits, None)
                if wait is None or not any(sign in str(error) for sign in s.CALL_OVERLOAD_SIGNS):
                    if call.losable and _on_record(error):
                        raise _Lost(f"call {call.id}: {error}") from error
                    raise
                time.sleep(wait)

    def _takes_capture_retry(self) -> bool:
        with self._lock:
            if self._capture_retries <= 0:
                return False
            self._capture_retries -= 1
            return True


def _waits_long(call: Call) -> bool:
    """Questions wait long, so that the same model answers all of them."""
    return call.answer is not None and call.effort != "max"


def _is_dropped(error: APIError) -> bool:
    known = (*s.CALL_OVERLOAD_SIGNS, *s.CALL_LOGIN_SIGNS)
    return isinstance(error, APIConnectionError) and not any(sign.lower() in str(error).lower() for sign in known)


def _on_record(error: APIError) -> bool:
    return isinstance(error, APIStatusError) or any(sign in str(error) for sign in s.CALL_RECORDED_FAILURES)
