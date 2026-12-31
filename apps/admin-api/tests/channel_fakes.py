"""The real channels, for the tests of the connection. None of them is called."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from admin_api.domain.channels import Channel
from admin_api.integrations.channels.base import (
    ChannelCredentialsRejected,
    ChannelOrderNotFound,
    ChannelRateLimited,
    ChannelUnavailable,
    Credentials,
)
from admin_api.integrations.channels.pedidosya import PedidosYaClient
from admin_api.integrations.channels.rappi import WEBHOOK_EVENTS, RappiClient
from admin_api.services.connections.credentials import ChannelClients

PROFILES = {Channel.RAPPI: RappiClient.profile, Channel.PEDIDOSYA: PedidosYaClient.profile}


@dataclass
class FakeChannels:
    """`wrong` is a secret that no channel accepts, and `unknown` a store that does not exist."""

    down: bool = False
    rejected: set[str] = field(default_factory=lambda: {"wrong"})
    unknown: set[str] = field(default_factory=lambda: {"unknown"})
    # The event of Rappi whose registration fails.
    failing_event: str | None = None
    calls: list[tuple[str, str]] = field(default_factory=list)
    # The address of each event of a store.
    notices: dict[str, dict[str, str]] = field(default_factory=dict)
    given: int = 0
    # What each store lists, and what happened with each order.
    orders: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    history: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # Stores that already used their limit.
    limited: set[str] = field(default_factory=set)
    since: list[Any] = field(default_factory=list)

    def install(self, monkeypatch: Any) -> FakeChannels:
        monkeypatch.setattr(
            ChannelClients, "build",
            lambda _clients, connection, credentials: FakeClient(self, connection, credentials),
        )
        return self


class FakeClient:
    def __init__(self, channels: FakeChannels, connection: Any, credentials: Credentials) -> None:
        self._channels, self._secret = channels, credentials.client_secret
        self.store_id, self.channel = connection.store_id, connection.channel
        self.profile = PROFILES[connection.channel]
        self.accepted = False

    def _call(self, name: str) -> None:
        self._channels.calls.append((name, self.store_id))
        if self._channels.down:
            raise ChannelUnavailable()
        if self._secret in self._channels.rejected:
            raise ChannelCredentialsRejected()
        self.accepted = True

    async def check_store(self) -> bool:
        self._call("check")
        return self.store_id not in self._channels.unknown

    async def register(self, address: str, secrets: dict[str, str]) -> None:
        self._call("register")
        if self.channel != Channel.RAPPI:
            return
        for event, path in WEBHOOK_EVENTS.items():
            if event == self._channels.failing_event:
                raise ChannelUnavailable()
            self._channels.given += 1
            secrets[event] = f"signing-{self._channels.given}"
            self._channels.notices.setdefault(self.store_id, {})[event] = f"{address}/{path}"

    async def list_orders(self, since: Any, until: Any) -> list[dict[str, Any]]:
        self._call("list")
        self._channels.since.append(since)
        if self.store_id in self._channels.limited:
            raise ChannelRateLimited(30)
        return self._channels.orders.get(self.store_id, [])

    async def order_history(self, order_id: str) -> list[dict[str, Any]]:
        self._call(f"history {order_id}")
        if order_id not in self._channels.history:
            raise ChannelOrderNotFound()
        return self._channels.history[order_id]

    async def unregister(self) -> None:
        self._call("unregister")
        self._channels.notices.pop(self.store_id, None)


SECRET = "the-secret-of-the-channel"
WEBHOOK_SECRET = "the-secret-of-the-notices"


def connection_body(channel: str = "rappi", **changes: Any) -> dict[str, Any]:
    body = {
        "environment": "sandbox", "country": "AR", "store_id": f"{channel}-1",
        "client_id": "the-client", "client_secret": SECRET, "expected_configured_at": None,
    }
    if channel == "pedidosya":
        body |= {"chain_id": "chain-1", "webhook_secret": WEBHOOK_SECRET}
    return body | changes
