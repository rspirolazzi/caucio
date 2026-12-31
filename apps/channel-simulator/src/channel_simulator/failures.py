"""What goes wrong when a person asks for it, and the limits that the channels always have."""

from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from fastapi import Request
from fastapi.responses import JSONResponse, Response

if TYPE_CHECKING:
    from channel_simulator.state import Channel, State

Kind = Literal[
    "delay",
    "error",
    "lost_answer",
    "rate_limit",
    "credentials",
    "repeat_notices",
    "shuffle_notices",
]
RETRY_AFTER_SECONDS = 5

# What a merchant asks for in an order. The queries only have their own limits: the platform asks
# all the time, and it would use up a failure that has to happen once.
_RAPPI = re.compile(r"/orders/([^/]+)/(take|reject|ready-for-pickup)(?:/\d*)?$")
_PEDIDOSYA = re.compile(r"^/v2/chains/[^/]+/orders/([^/]+)$")


@dataclass
class Failures:
    # How many times are left. None is until somebody turns it off.
    active: dict[tuple[Channel, Kind], int | None] = field(default_factory=dict)
    delay_seconds: float = 10.0
    _calls: dict[str, deque[float]] = field(default_factory=dict)

    def on(self, channel: Channel, kind: Kind) -> bool:
        return (channel, kind) in self.active

    def take(self, channel: Channel, kind: Kind) -> bool:
        """Whether it has to fail now."""
        if not self.on(channel, kind):
            return False
        left = self.active[channel, kind]
        if left is not None:
            if left <= 1:
                del self.active[channel, kind]
            else:
                self.active[channel, kind] = left - 1
        return True

    def wait_for_limit(self, name: str, times: int, seconds: float) -> int | None:
        """The seconds that are left if it was already asked too many times."""
        now = time.monotonic()
        calls = self._calls.setdefault(name, deque())
        while calls and calls[0] <= now - seconds:
            calls.popleft()
        if times and len(calls) >= times:
            return int(calls[0] + seconds - now) + 1
        calls.append(now)
        return None


def too_many(seconds: int) -> JSONResponse:
    return JSONResponse(
        {"message": "Too Many Requests"}, status_code=429, headers={"Retry-After": str(seconds)}
    )


async def _answer(request: Request) -> tuple[Channel, str, str, Any] | None:
    """The channel, the action, the order and the body, if it is the answer of a merchant."""
    path = request.url.path
    if request.method in ("PUT", "POST") and (found := _RAPPI.search(path)):
        return "rappi", found[2].partition("-")[0], found[1], None
    if request.method == "PUT" and (found := _PEDIDOSYA.search(path)):
        try:
            body = await request.json()
        except ValueError:
            body = None
        action = str(body.get("status")) if isinstance(body, dict) else ""
        return "pedidosya", action, found[1], body
    return None


async def fail_on_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    answer = await _answer(request)
    if answer is None:
        return await call_next(request)
    channel, action, order_id, body = answer
    state: State = request.app.state.simulator
    failures = state.failures
    delayed = failures.take(channel, "delay")
    if delayed:
        await asyncio.sleep(failures.delay_seconds)
    if failures.take(channel, "rate_limit"):
        state.record(channel, action, order_id, 429, body, "rate_limit")
        return too_many(RETRY_AFTER_SECONDS)
    if failures.take(channel, "error"):
        state.record(channel, action, order_id, 500, body, "error")
        return JSONResponse({"message": "Internal Server Error"}, status_code=500)
    response = await call_next(request)
    failure: Kind | None = "delay" if delayed else None
    if response.status_code < 400 and failures.take(channel, "lost_answer"):
        # As when something in the middle gives up: the channel did it, and nobody knows.
        failure = "lost_answer"
        response = JSONResponse({"message": "Gateway Timeout"}, status_code=504)
    if failure:
        for item in reversed(state.received):
            if item["order_id"] == order_id:
                item["failure"] = failure
                break
    return response
