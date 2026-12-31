"""Rappi: https://dev-portal.dev.rappi.com/api/"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx

from admin_api.domain.channels import Channel
from admin_api.integrations.channels.base import (
    NOT_NOTIFIED,
    ActionResult,
    ChannelAction,
    ChannelActionNotAllowed,
    ChannelClient,
    ChannelOrderNotFound,
    ChannelRateLimited,
    Credentials,
    TokenCache,
)
from admin_api.integrations.channels.limits import ChannelLimits
from admin_api.services.ingestion.channel_profiles import RAPPI_FORMAT, get_channel_profile

# The only addresses that can receive the credentials.
PRODUCTION_URLS = {
    "AR": "https://services.rappi.com.ar",
    "BR": "https://services.rappi.com.br",
    "CL": "https://services.rappi.cl",
    "CO": "https://services.rappi.com",
    "CR": "https://services.rappi.co.cr",
    "EC": "https://services.rappi.com.ec",
    "MX": "https://services.mxgrability.rappi.com",
    "PE": "https://services.rappi.pe",
    "UY": "https://services.rappi.com.uy",
}
SANDBOX_URL = "https://microservices.dev.rappi.com"
PRODUCTION_TOKEN_URL = "https://rests-integrations.auth0.com/oauth/token"
SANDBOX_TOKEN_URL = "https://rests-integrations-dev.auth0.com/oauth/token"
AUDIENCE = "https://int-public-api-v2/api"
API = "/api/v2/restaurants-integrations-public-api"

# Each event that Rappi announces, and the end of the address that receives it.
WEBHOOK_EVENTS = {
    "NEW_ORDER": "new-order",
    "ORDER_EVENT_CANCEL": "order-event-cancel",
    "ORDER_OTHER_EVENT": "order-other-event",
    "PING": "ping",
}

# The order is not waiting for an answer, and has no events. It was rejected or it expired: Rappi
# does not say which one.
NOT_OFFERED = "NOT_OFFERED"

# Rappi requires a text. It is never written by a person: it could have data of the buyer.
_REASONS = {
    "ITEM_OUT_OF_STOCK": "Sin stock",
    "ITEM_NOT_FOUND": "El producto no existe",
    "ITEM_WRONG_PRICE": "Precio incorrecto",
    "ORDER_MISSING_ADDRESS_INFORMATION": "Falta la dirección",
    "ORDER_MISSING_INFORMATION": "Faltan datos",
    "ORDER_TOTAL_INCORRECT": "Total incorrecto",
}
_NO_REASON = "No podemos prepararlo ahora"


class RappiClient(ChannelClient):
    profile = get_channel_profile(Channel.RAPPI, RAPPI_FORMAT)

    def __init__(
        self,
        credentials: Credentials,
        *,
        country: str,
        store_id: str,
        production: bool,
        tokens: TokenCache,
        limits: ChannelLimits,
        sandbox_url: str = "",
    ) -> None:
        super().__init__(credentials, tokens)
        self._store_id = store_id
        self._limits = limits
        if production:
            self.token_url, self.base_url = PRODUCTION_TOKEN_URL, PRODUCTION_URLS[country]
        elif sandbox_url:
            self.base_url = sandbox_url.rstrip("/")
            self.token_url = f"{self.base_url}/oauth/token"
        else:
            self.token_url, self.base_url = SANDBOX_TOKEN_URL, SANDBOX_URL

    def _token_request(self) -> dict[str, Any]:
        return {
            "json": {
                "client_id": self._credentials.client_id,
                "client_secret": self._credentials.client_secret,
                "audience": AUDIENCE,
                "grant_type": "client_credentials",
            }
        }

    def _token_header(self, token: str) -> dict[str, str]:
        return {"x-authorization": f"bearer {token}"}

    async def _order(
        self, method: str, order_id: str, path: str, **options: Any
    ) -> httpx.Response:
        response = await self._call(
            method, f"{API}/orders/{quote(order_id, safe='')}/{path}", **options
        )
        if response.status_code == 404:
            raise ChannelOrderNotFound()
        return response

    async def _supports(self, action: ChannelAction) -> bool:
        if action.kind == "cancel":
            raise ChannelActionNotAllowed()
        return action.kind != "dispatched"

    async def _apply(self, action: ChannelAction) -> httpx.Response:
        if action.kind == "accept":
            # Without minutes, Rappi uses the ones of the order.
            return await self._order("PUT", action.order_id, f"take/{action.minutes or ''}")
        if action.kind == "ready":
            return await self._order("POST", action.order_id, "ready-for-pickup")
        body: dict[str, Any] = {"reason": _REASONS.get(action.reason or "", _NO_REASON)}
        if action.reason:
            body["cancel_type"] = action.reason
        if action.item_ids:
            body["items_ids"] = list(action.item_ids)
        return await self._order("PUT", action.order_id, "reject", json=body)

    async def _state(self, order_id: str) -> str | None:
        """The last event that changes the state: the others are about the courier."""
        events = await self.order_history(order_id)
        return str(events[-1]["event"]) if events else None

    async def order_history(self, order_id: str) -> list[dict[str, Any]]:
        events = self._json(await self._order("GET", order_id, "events"))
        known = [
            event
            for event in events
            if isinstance(event, dict) and event.get("event") in self.profile.status_map
        ]
        # The documentation does not promise any order. The dates have a fixed format.
        return sorted(known, key=lambda event: str(event.get("event_time")))

    def _after_refusal(self, action: ChannelAction, raw_status: str | None) -> ActionResult:
        if action.kind == "ready" and raw_status is not None:
            # Depending on the store, Rappi marks it by itself and refuses this call.
            return NOT_NOTIFIED
        if action.kind == "reject" and raw_status is None and action.attempt > 1:
            # An order is only processed once, so the answer that was lost had rejected it.
            return ActionResult(True)
        return super()._after_refusal(action, raw_status or NOT_OFFERED)

    async def get_status(self, order_id: str) -> str:
        if status := await self._state(order_id):
            return status
        try:
            waiting = [self.order_id(order) for order in await self._waiting_orders()]
        except ChannelRateLimited:
            # The recovery asks all the time. This is only asked about orders that expired, so the
            # last list already had to have it.
            last = await self._limits.recall_rappi_list(
                self._credentials.client_id, self._store_id
            )
            if last is None:
                raise
            waiting = last
        return "SENT" if order_id in waiting else NOT_OFFERED

    @staticmethod
    def order_id(order: dict[str, Any]) -> str:
        detail = order.get("order_detail")
        return str(detail.get("order_id")) if isinstance(detail, dict) else ""

    async def _waiting_orders(self) -> list[dict[str, Any]]:
        """`GET orders` gives each order only once, so a lost answer would lose the order."""
        await self._limits.take_rappi_list(self._credentials.client_id)
        response = await self._call(
            "GET", f"{API}/orders/status/sent", params={"storeId": self._store_id}
        )
        orders = [order for order in self._json(response) if isinstance(order, dict)]
        await self._limits.remember_rappi_list(
            self._credentials.client_id, self._store_id, [self.order_id(order) for order in orders]
        )
        return orders

    async def list_orders(self, since: datetime, until: datetime) -> list[dict[str, Any]]:
        """Only the ones without an answer: Rappi does not tell about the others."""
        return await self._waiting_orders()

    async def check_store(self) -> bool:
        response = await self._call("GET", f"{API}/stores-pa")
        if response.status_code == 404:
            return False
        stores = self._json(response)
        return any(str(store.get("rappiId")) == self._store_id for store in stores)

    async def register(self, address: str, secrets: dict[str, str]) -> None:
        for event, path in WEBHOOK_EVENTS.items():
            secrets[event] = await self.register_webhook(event, f"{address}/{path}")

    async def unregister(self) -> None:
        for event in WEBHOOK_EVENTS:
            response = await self._call(
                "DELETE",
                f"{API}/webhook/{event}/remove-stores",
                json={"stores": [self._store_id]},
            )
            # 404 when the store had none.
            if response.status_code != 404:
                self._json(response)

    async def register_webhook(self, event: str, url: str) -> str:
        """The secret with which Rappi will sign the notices of this event."""
        response = await self._call(
            "POST",
            f"{API}/webhook",
            json={"event": event, "data": [{"url": url, "stores": [self._store_id]}]},
        )
        return str(self._json(response)["secret"])
