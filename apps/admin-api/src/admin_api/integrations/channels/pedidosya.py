"""PedidosYa, Partner API: https://developer.pedidosya.com/api-specifications"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from admin_api.domain.channels import Channel
from admin_api.integrations.channels.base import (
    ChannelAction,
    ChannelClient,
    ChannelOrderNotFound,
    Credentials,
    TokenCache,
)
from admin_api.integrations.channels.limits import ChannelLimits
from admin_api.services.ingestion.channel_profiles import PEDIDOSYA_FORMAT, get_channel_profile

# The same for every country, and the only addresses that can receive the credentials.
PRODUCTION_URL = "https://pedidosya.partner.deliveryhero.io"
SANDBOX_URL = "https://sandbox.partner.deliveryhero.io"
PAGE_SIZE = 100
# Without `accepted_for` it does not accept the order.
DEFAULT_MINUTES = 30

_STATUSES = {
    "accept": "ACCEPTED",
    "reject": "CANCELLED",
    "cancel": "CANCELLED",
    "ready": "READY_FOR_PICKUP",
    "dispatched": "DISPATCHED",
}


def _time(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class PedidosYaClient(ChannelClient):
    profile = get_channel_profile(Channel.PEDIDOSYA, PEDIDOSYA_FORMAT)

    def __init__(
        self,
        credentials: Credentials,
        *,
        chain_id: str,
        store_id: str,
        production: bool,
        tokens: TokenCache,
        limits: ChannelLimits,
        sandbox_url: str = "",
    ) -> None:
        super().__init__(credentials, tokens)
        self._limits = limits
        self._chain = f"/v2/chains/{quote(chain_id, safe='')}"
        self._store_orders = f"{self._chain}/vendors/{quote(store_id, safe='')}/orders"
        self.base_url = PRODUCTION_URL if production else (sandbox_url or SANDBOX_URL).rstrip("/")
        self.token_url = f"{self.base_url}/v2/oauth/token"

    def _token_request(self) -> dict[str, Any]:
        return {
            "data": {
                "grant_type": "client_credentials",
                "client_id": self._credentials.client_id,
                "client_secret": self._credentials.client_secret,
            }
        }

    def _token_header(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    async def _request(
        self, method: str, path: str, *, recovery: bool = False, **options: Any
    ) -> httpx.Response:
        await self._limits.take_pedidosya(self._credentials.client_id, recovery=recovery)
        return await self._call(method, path, **options)

    async def _order(self, method: str, order_id: str, **options: Any) -> httpx.Response:
        path = f"{self._chain}/orders/{quote(order_id, safe='')}"
        response = await self._request(method, path, **options)
        if response.status_code == 404:
            raise ChannelOrderNotFound()
        return response

    async def _supports(self, action: ChannelAction) -> bool:
        if action.kind in ("reject", "cancel"):
            return True
        own_delivery = action.delivery_by == "merchant"
        if action.delivery_by == "customer":
            # The buyer picks it up, but the rules are still the ones of its type of transport.
            order = self._json(await self._order("GET", action.order_id))
            own_delivery = order.get("transport_type") == "VENDOR_DELIVERY"
        return own_delivery != (action.kind == "ready")

    async def _apply(self, action: ChannelAction) -> httpx.Response:
        body: dict[str, Any] = {
            "order_id": action.order_id,
            "status": _STATUSES[action.kind],
            # Never NOT_FOUND: when all of them have it, the order is cancelled.
            "items": [{**item, "status": "IN_CART"} for item in action.items],
        }
        if action.kind == "accept":
            ready_at = datetime.now(UTC) + timedelta(minutes=action.minutes or DEFAULT_MINUTES)
            body["accepted_for"] = _time(ready_at)
        if action.kind in ("reject", "cancel"):
            body["cancellation"] = {"reason": action.reason or ""}
        return await self._order("PUT", action.order_id, json=body)

    async def _state(self, order_id: str) -> str:
        return str(self._json(await self._order("GET", order_id)).get("status"))

    async def get_status(self, order_id: str) -> str:
        return await self._state(order_id)

    async def list_orders(self, since: datetime, until: datetime) -> list[dict[str, Any]]:
        orders: list[dict[str, Any]] = []
        page = total = 1
        while page <= total:
            params: dict[str, str | int] = {
                "start_time": _time(since),
                "end_time": _time(until),
                "page_size": PAGE_SIZE,
                "page": page,
            }
            data = self._json(
                await self._request("GET", self._store_orders, recovery=True, params=params)
            )
            orders += data.get("orders") or []
            total = int(data.get("total_pages") or 0)
            page += 1
        return orders

    async def order_history(self, order_id: str) -> list[dict[str, Any]]:
        """Only how it is now, which has everything."""
        return [self._json(await self._order("GET", order_id, recovery=True))]

    async def check_store(self) -> bool:
        response = await self._request("GET", self._store_orders, params={"page_size": 1})
        # Also when the chain or the store is not even a valid identifier.
        if response.status_code in (400, 404):
            return False
        self._json(response)
        return True
