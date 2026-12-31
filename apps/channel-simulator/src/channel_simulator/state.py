"""What the simulator remembers, only in memory."""

from __future__ import annotations

import asyncio
import json
import secrets
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import httpx

from channel_simulator.failures import Failures, Kind

Channel = Literal["rappi", "pedidosya"]
DeliveryBy = Literal["channel", "merchant", "customer"]


def now() -> datetime:
    return datetime.now(UTC)


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class Webhook:
    url: str
    secret: str


@dataclass
class Store:
    channel: Channel
    store_id: str
    name: str
    country: str
    client_id: str
    client_secret: str
    # Only in PedidosYa.
    chain_id: str | None = None
    # By event in Rappi. PedidosYa has only one, `order`.
    webhooks: dict[str, Webhook] = field(default_factory=dict)
    # Rappi turns off a store that does not answer its PING.
    enabled: bool = True
    checked_at: datetime | None = None


@dataclass
class Order:
    channel: Channel
    order_id: str
    store_id: str
    delivery_by: DeliveryBy
    # As the channel sends it.
    body: dict[str, Any]
    # In the words of the channel.
    status: str
    created_at: datetime = field(default_factory=now)
    events: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class State:
    # The channel gives 4 minutes. The tests need less.
    rappi_expiry_seconds: float = 240.0
    # 0 never asks.
    rappi_ping_seconds: float = 60.0
    # Between queries of orders of one account. 0 is without limit, also in the next one.
    rappi_list_seconds: float = 45.0
    pedidosya_per_minute: int = 60
    # How long a notice waits for the next one of its order, to arrive after it.
    shuffle_seconds: float = 30.0
    # Where to connect instead of the host of the address, which can exist only for a browser.
    deliver_to: str = ""
    transport: httpx.AsyncBaseTransport | None = None
    stores: dict[tuple[str, str], Store] = field(default_factory=dict)
    orders: dict[tuple[str, str], Order] = field(default_factory=dict)
    # Token and the client that asked for it.
    tokens: dict[str, tuple[str, str]] = field(default_factory=dict)
    # Never the headers nor the bodies of the requests for tokens.
    received: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=5000))
    sent: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=5000))
    failures: Failures = field(default_factory=Failures)
    _tasks: set[asyncio.Task[None]] = field(default_factory=set)
    # By order, the notices that wait for another one to go first.
    _held: dict[str, asyncio.Event] = field(default_factory=dict)

    def new_token(self, channel: Channel, client_id: object, client_secret: object) -> str | None:
        if self.failures.on(channel, "credentials"):
            return None
        for store in self.stores.values():
            if (store.channel, store.client_id, store.client_secret) == (
                channel,
                client_id,
                client_secret,
            ):
                token = secrets.token_urlsafe(32)
                self.tokens[token] = (channel, store.client_id)
                return token
        return None

    def stores_of(self, channel: Channel, token: str) -> list[Store]:
        """Empty if the token is not valid."""
        if self.failures.on(channel, "credentials"):
            return []
        owner = self.tokens.get(token)
        return [
            store
            for store in self.stores.values()
            if store.channel == channel and owner == (channel, store.client_id)
        ]

    def record(
        self,
        channel: Channel,
        action: str,
        order_id: str,
        status_code: int,
        body: Any,
        failure: Kind | None = None,
    ) -> None:
        self.received.append(
            {
                "at": iso(now()),
                "channel": channel,
                "action": action,
                "order_id": order_id,
                "status_code": status_code,
                "body": body,
                # What was asked to fail in this request.
                "failure": failure,
            }
        )

    def start(self, work: Coroutine[Any, Any, None]) -> None:
        """As in the channel, the notice does not wait for the answer nor the other way round."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def settle(self) -> None:
        while self._tasks:
            await asyncio.gather(*self._tasks)

    async def notify(
        self,
        store: Store,
        event: str,
        body: dict[str, Any],
        sign: Callable[[bytes, str], dict[str, str]],
    ) -> None:
        """Only once: what is lost is recovered by asking the channel."""
        order_id = body.get("order_id") or body.get("order_detail", {}).get("order_id")
        ahead_of = await self._hold(store.channel, order_id)
        for _ in range(2 if self.failures.take(store.channel, "repeat_notices") else 1):
            response = await self.post(store, event, body, sign)
            if event in store.webhooks:
                self.sent.append(
                    {
                        "at": iso(now()),
                        "channel": store.channel,
                        "event": body.get("event") or body.get("status") or "new_order",
                        "order_id": order_id,
                        "status_code": response.status_code if response is not None else None,
                    }
                )
        if ahead_of:
            ahead_of.set()

    async def _hold(self, channel: Channel, order_id: str) -> asyncio.Event | None:
        """Waits for the next notice of the order, or gives the one that waits for this."""
        if waiting := self._held.pop(order_id, None):
            return waiting
        if self.failures.take(channel, "shuffle_notices"):
            self._held[order_id] = mine = asyncio.Event()
            try:
                await asyncio.wait_for(mine.wait(), self.shuffle_seconds)
            except TimeoutError:
                self._held.pop(order_id, None)
        return None

    async def post(
        self,
        store: Store,
        event: str,
        body: dict[str, Any],
        sign: Callable[[bytes, str], dict[str, str]],
    ) -> httpx.Response | None:
        webhook = store.webhooks.get(event)
        if webhook is None:
            return None
        content = json.dumps(body, ensure_ascii=False).encode("utf-8")
        url = httpx.URL(webhook.url)
        headers = {
            "Content-Type": "application/json",
            "Host": url.netloc.decode("ascii"),
            **sign(content, webhook.secret),
        }
        if self.deliver_to:
            target = httpx.URL(self.deliver_to)
            url = url.copy_with(scheme=target.scheme, host=target.host, port=target.port)
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                return await client.post(url, content=content, headers=headers)
        except httpx.HTTPError:
            return None
