from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote

import httpx

from admin_api.integrations.http_base import HttpAdapter
from admin_api.integrations.protocols import HealthResult, IntegrationError


@dataclass(frozen=True)
class NovuTrigger:
    """One notification through one channel."""

    workflow: str
    subscriber_id: str
    transaction_id: str
    tenant_id: str
    payload: dict[str, str]
    email: str | None = None
    phone: str | None = None
    # Novu channel name and integration identifier. Without an explicit identifier
    # Novu would use its primary integration, which can belong to another tenant.
    integration: tuple[str, str] | None = None


@dataclass(frozen=True)
class NovuOutcome:
    subscriber_id: str
    state: Literal["pending", "sent", "error"]
    error: str = ""
    # As Novu calls it. Empty when it does not tell.
    channel: str = ""


@dataclass(frozen=True)
class SavedIntegration:
    created: bool
    # Novu makes the first integration of a channel the primary one of every tenant.
    primary: bool = False


class NovuAdapter(HttpAdapter):
    def __init__(self, *, base_url: str, secret_key: str | None = None) -> None:
        super().__init__(
            base_url=base_url, scope="novu", token=secret_key, token_prefix="ApiKey "
        )

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.token)

    async def _call(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        response = await self._request(method, path, params=params, json=json, headers=headers)
        # 409: the same idempotency key is still being processed.
        if response.status_code in {409, 429}:
            raise IntegrationError("NOVU_UNAVAILABLE", "novu asked to retry later", transient=True)
        # A wrong key is a platform problem; it says nothing about the notification.
        if response.status_code == 401:
            raise IntegrationError("NOVU_UNAUTHORIZED", "novu rejected the key", transient=True)
        return response

    @staticmethod
    def _data(payload: Any) -> Any:
        return payload.get("data") if isinstance(payload, dict) else None

    async def trigger(self, notification: NovuTrigger) -> None:
        to = {"subscriberId": notification.subscriber_id}
        if notification.email:
            to["email"] = notification.email
        if notification.phone:
            to["phone"] = notification.phone
        body: dict[str, Any] = {
            "name": notification.workflow,
            "to": to,
            "payload": notification.payload,
            "transactionId": notification.transaction_id,
            "context": {"tenant": notification.tenant_id},
        }
        if notification.integration:
            channel, identifier = notification.integration
            body["overrides"] = {channel: {"integrationIdentifier": identifier}}
        response = await self._call(
            "POST",
            "/v1/events/trigger",
            json=body,
            headers={"Idempotency-Key": notification.transaction_id},
        )
        if response.status_code == 422 and "is being reused" in response.text:
            # This attempt was already accepted with other content; it must not be sent again.
            return
        data = self._data(self._require_success(response))
        if not isinstance(data, dict) or data.get("status") != "processed":
            raise IntegrationError("NOVU_REQUEST_FAILED", "novu did not process the trigger")

    async def get_outcome(self, transaction_id: str) -> NovuOutcome | None:
        """Return None when Novu has no record of the transaction."""
        params = {"transactionId": transaction_id}
        # The activity goes first: what it reports is already in the messages read after it.
        activity = self._items(
            self._require_success(await self._call("GET", "/v1/notifications", params=params))
        )
        if not activity:
            return None
        jobs = activity[0].get("jobs") or []
        messages = self._items(
            self._require_success(await self._call("GET", "/v1/messages", params=params))
        )
        if messages:
            message = messages[0]
            subscriber = self._subscriber(message)
            channel = str(message.get("channel") or "")
            if message.get("status") == "error":
                return NovuOutcome(
                    subscriber, "error", str(message.get("errorText") or ""), channel
                )
            # Novu stores the message as "sent" before the provider answers. Only the step
            # tells whether it was accepted.
            completed = any(job.get("status") == "completed" for job in jobs)
            sent = completed and message.get("status") == "sent"
            return NovuOutcome(subscriber, "sent" if sent else "pending", channel=channel)
        # A step that fails before reaching a provider only appears in the activity feed.
        for job in jobs:
            for detail in job.get("executionDetails") or []:
                text = str(detail.get("detail") or "")
                if detail.get("status") == "Failed" or "configured channel" in text:
                    return NovuOutcome(
                        self._subscriber(activity[0]), "error", text, str(job.get("type") or "")
                    )
        return NovuOutcome(self._subscriber(activity[0]), "pending")

    @staticmethod
    def _subscriber(item: dict[str, Any]) -> str:
        return str((item.get("subscriber") or {}).get("subscriberId") or "")

    async def is_online(self, subscriber_id: str) -> bool:
        response = await self._call("GET", f"/v2/subscribers/{quote(subscriber_id, safe='')}")
        if response.status_code == 404:
            return False
        payload = self._require_success(response)
        subscriber = self._data(payload) or payload
        return subscriber.get("isOnline") is True

    async def create_inbox_token(
        self, *, subscriber_id: str, tenant_id: str, expires_in: int
    ) -> str:
        """A token for the browser. It only opens the inbox of this subscriber."""
        response = await self._call(
            "POST",
            f"/v2/subscribers/{quote(subscriber_id, safe='')}/tokens",
            json={"context": {"tenant": tenant_id}, "expiresIn": expires_in},
        )
        data = self._data(self._require_success(response))
        if not isinstance(data, dict) or not data.get("token"):
            raise IntegrationError("NOVU_REQUEST_FAILED", "novu did not return a token")
        return str(data["token"])

    async def list_integrations(self) -> list[dict[str, Any]]:
        return self._items(self._require_success(await self._call("GET", "/v1/integrations")))

    async def upsert_integration(
        self,
        *,
        identifier: str,
        provider: str,
        channel: str,
        credentials: dict[str, Any],
    ) -> SavedIntegration:
        """Create or replace an integration. The credentials are replaced as a whole."""
        body = {
            "name": identifier,
            "identifier": identifier,
            "providerId": provider,
            "channel": channel,
            "active": True,
            "check": False,
            "credentials": credentials,
        }
        existing = await self._integration_id(identifier)
        if existing is None:
            response = await self._call("POST", "/v1/integrations", json=body)
        else:
            response = await self._call("PUT", f"/v1/integrations/{existing}", json=body)
        saved = self._data(self._require_success(response))
        return SavedIntegration(
            created=existing is None,
            primary=isinstance(saved, dict) and saved.get("primary") is True,
        )

    async def _integration_id(self, identifier: str) -> str | None:
        for item in await self.list_integrations():
            if item.get("identifier") == identifier:
                return str(item["_id"])
        return None

    async def delete_integration(self, identifier: str) -> bool:
        existing = await self._integration_id(identifier)
        if existing is None:
            return False
        response = await self._call("DELETE", f"/v1/integrations/{existing}")
        self._require_success(response, ok=(200, 204, 404))
        return True

    async def _telegram_endpoints(self, subscriber_id: str) -> list[dict[str, Any]]:
        response = await self._call(
            "GET",
            "/v1/channel-endpoints",
            params={"subscriberId": subscriber_id, "limit": 100},
        )
        return [
            item
            for item in self._items(self._require_success(response))
            if item.get("type") == "telegram_chat"
        ]

    async def _delete_endpoint(self, item: dict[str, Any]) -> None:
        response = await self._call("DELETE", f"/v1/channel-endpoints/{item['identifier']}")
        self._require_success(response, ok=(200, 204, 404))

    async def create_telegram_link(
        self, *, subscriber_id: str, integration_identifier: str, tenant_id: str
    ) -> str:
        """Start a new link. A previous chat is forgotten, so it does not count as linked."""
        response = await self._call(
            "POST",
            "/v1/integrations/channel-endpoints/link",
            json={
                "subscriberId": subscriber_id,
                "integrationIdentifier": integration_identifier,
                "context": {"tenant": tenant_id},
            },
        )
        data = self._data(self._require_success(response))
        if not isinstance(data, dict) or not data.get("url"):
            raise IntegrationError("NOVU_REQUEST_FAILED", "novu did not return a Telegram link")
        for item in await self._telegram_endpoints(subscriber_id):
            await self._delete_endpoint(item)
        return str(data["url"])

    async def is_telegram_linked(self, *, subscriber_id: str, integration_identifier: str) -> bool:
        return any(
            item.get("integrationIdentifier") == integration_identifier
            for item in await self._telegram_endpoints(subscriber_id)
        )

    async def set_telegram_chat(
        self, *, subscriber_id: str, integration_identifier: str, tenant_id: str, chat_id: str
    ) -> None:
        """Leave the given chat as the only Telegram destination of the subscriber."""
        found = False
        for item in await self._telegram_endpoints(subscriber_id):
            same = (
                item.get("integrationIdentifier") == integration_identifier
                and str((item.get("endpoint") or {}).get("chatId")) == chat_id
            )
            if same and not found:
                found = True
                continue
            await self._delete_endpoint(item)
        if found:
            return
        response = await self._call(
            "POST",
            "/v1/channel-endpoints",
            json={
                "subscriberId": subscriber_id,
                "createSubscriberIfMissing": True,
                "integrationIdentifier": integration_identifier,
                "type": "telegram_chat",
                "endpoint": {"chatId": chat_id},
                "context": {"tenant": tenant_id},
            },
        )
        self._require_success(response)

    async def health(self) -> HealthResult:
        return await self._health("/v1/health-check")
