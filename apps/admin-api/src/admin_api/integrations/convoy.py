from __future__ import annotations

import itertools
from typing import Any

from admin_api.domain.channels import Channel
from admin_api.integrations.http_base import HttpAdapter
from admin_api.integrations.protocols import (
    ExternalRef,
    HealthResult,
    IntegrationError,
    ProvisioningContext,
    RecordList,
)
from admin_api.services.ingestion.channel_profiles import ChannelSourceProfile

# Every tenant shares this project. The free edition of Convoy allows only two.
PROJECT_NAME = "platform-ingestion"
PAGE_SIZE = 100
# Limit for the events and deliveries of one channel.
MAX_PAGES = 10


def _record(item: dict[str, Any]) -> dict[str, Any]:
    """Flatten the fields of an event or delivery that Convoy nests in other objects."""
    metadata = item.get("metadata")
    source = item.get("source_metadata")
    found = {
        "id": item.get("uid"),
        "num_trials": metadata.get("num_trials") if isinstance(metadata, dict) else None,
        "source_id": source.get("uid") if isinstance(source, dict) else None,
        "last_error": item.get("description"),
    }
    return {**{key: value for key, value in found.items() if value not in (None, "")}, **item}


class ConvoyAdapter(HttpAdapter):
    def __init__(
        self,
        *,
        base_url: str,
        token: str | None,
        organisation_id: str = "",
        retry_policy: dict[str, Any] | None = None,
        signature_config: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(base_url=base_url, scope="convoy", token=token)
        self.organisation_id = organisation_id
        self.retry_policy = retry_policy or {
            "type": "exponential",
            "duration": 30,
            "retry_count": 5,
        }
        self.signature_config = signature_config or {
            "header": "X-Convoy-Signature",
            "versions": [{"hash": "SHA256", "encoding": "hex"}],
        }

    def _project_config(self) -> dict[str, Any]:
        return {
            "strategy": self.retry_policy,
            "signature": self.signature_config,
            "replay_attacks_prevention_enabled": True,
            "add_event_id_trace_headers": True,
        }

    def _organisation_params(self) -> dict[str, str]:
        return {"orgID": self.organisation_id} if self.organisation_id else {}

    @staticmethod
    def _entity(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            return {}
        data = payload.get("data", payload)
        if not isinstance(data, dict):
            return {}
        for key in ("project", "source", "endpoint", "subscription"):
            value = data.get(key)
            if isinstance(value, dict):
                return value
        return data

    @staticmethod
    def _entity_id(entity: dict[str, Any]) -> str | None:
        for key in ("id", "uid", "project_id", "source_id", "endpoint_id", "subscription_id"):
            value = entity.get(key)
            if value:
                return str(value)
        return None

    async def _find(
        self, path: str, name: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """Convoy ignores the name in the query of a list, so it is compared here."""
        records = await self._list(path, params, max_pages=None)
        return next((item for item in records if item.get("name") == name), None)

    async def _save(self, method: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        response = await self._request(method, path, json=body)
        return self._entity(self._require_success(response, ok=(200, 201, 202)))

    async def _ensure(
        self, path: str, body: dict[str, Any], error_code: str
    ) -> tuple[str, dict[str, Any]]:
        """Update the entity that has this name, or create it."""
        found = await self._find(path, body["name"])
        if found:
            entity_id = str(self._entity_id(found))
            await self._save("PUT", f"{path}/{entity_id}", body)
            return entity_id, found
        created = await self._save("POST", path, body)
        created_id = self._entity_id(created)
        if not created_id:
            raise IntegrationError(error_code, "Convoy did not return an id")
        return created_id, created

    async def ensure_project(self) -> ExternalRef:
        """The caller has to avoid two calls at the same time: names are not unique in Convoy."""
        body = {"name": PROJECT_NAME, "config": self._project_config()}
        found = await self._find("/api/v1/projects", PROJECT_NAME, self._organisation_params())
        if found:
            project_id = str(self._entity_id(found))
            await self._save("PUT", f"/api/v1/projects/{project_id}", body)
            return ExternalRef(project_id)
        created = await self._request(
            "POST",
            "/api/v1/projects",
            params=self._organisation_params() or None,
            json={**body, "type": "incoming"},
        )
        if created.status_code == 400 and "project limit" in created.text:
            raise IntegrationError(
                "CONVOY_PROJECT_LIMIT", "The Convoy license does not allow more projects"
            )
        # The answer has a key for the whole project. It is not stored: nothing needs it.
        created_id = self._entity_id(self._entity(self._require_success(created)))
        if not created_id:
            raise IntegrationError("CONVOY_PROJECT_FAILED", "Convoy did not return a project id")
        return ExternalRef(created_id)

    async def ensure_endpoint(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        webhook_url: str,
        endpoint_secret: str,
    ) -> ExternalRef:
        endpoint_id, _ = await self._ensure(
            f"/api/v1/projects/{project_ref.external_id}/endpoints",
            {
                "name": f"{ctx.slug}-{channel.value}-endpoint",
                "url": webhook_url,
                "owner_id": str(ctx.tenant_id),
                "secret": endpoint_secret,
            },
            "CONVOY_ENDPOINT_FAILED",
        )
        return ExternalRef(
            endpoint_id,
            {"channel": channel.value, "url": webhook_url, "owner_id": str(ctx.tenant_id)},
        )

    async def ensure_source(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        profile: ChannelSourceProfile,
        hmac_secret: str | None = None,
    ) -> ExternalRef:
        body: dict[str, Any] = {
            "name": f"{ctx.slug}-{channel.value}-source",
            "type": "http",
            "idempotency_keys": list(profile.idempotency_key_locations),
        }
        if hmac_secret:
            body["verifier"] = profile.verifier_config(hmac_secret)
        source_id, source = await self._ensure(
            f"/api/v1/projects/{project_ref.external_id}/sources",
            body,
            "CONVOY_SOURCE_FAILED",
        )
        return ExternalRef(
            source_id,
            {
                "channel": channel.value,
                "url": source.get("url") or "",
                "profile_version": profile.profile_version,
            },
        )

    async def update_source(
        self,
        project_ref: ExternalRef,
        source_id: str,
        *,
        profile: ChannelSourceProfile,
        hmac_secret: str,
    ) -> None:
        path = f"/api/v1/projects/{project_ref.external_id}/sources/{source_id}"
        response = await self._request("GET", path)
        source = self._entity(self._require_success(response))
        await self._save(
            "PUT",
            path,
            {
                # Convoy requires both in every update.
                "name": source.get("name"),
                "type": source.get("type") or "http",
                "verifier": profile.verifier_config(hmac_secret),
                "idempotency_keys": list(profile.idempotency_key_locations),
            },
        )

    async def ensure_subscription(
        self,
        project_ref: ExternalRef,
        source_ref: ExternalRef,
        endpoint_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        retry_policy: dict[str, Any] | None = None,
    ) -> ExternalRef:
        path = f"/api/v1/projects/{project_ref.external_id}/subscriptions"
        body: dict[str, Any] = {
            "name": f"{ctx.slug}-{channel.value}-subscription",
            "source_id": source_ref.external_id,
            "endpoint_id": endpoint_ref.external_id,
        }
        subscription_id, _ = await self._ensure(path, body, "CONVOY_SUBSCRIPTION_FAILED")
        if retry_policy:
            # Convoy ignores the retries when it creates a subscription. It only updates them.
            retries = {**retry_policy, "duration": f"{retry_policy['duration']}s"}
            await self._save("PUT", f"{path}/{subscription_id}", {**body, "retry_config": retries})
        return ExternalRef(subscription_id, {"channel": channel.value})

    async def _set_endpoint_status(
        self, project_ref: ExternalRef, endpoint_id: str, *, method: str, action: str, done: set[str]
    ) -> None:
        """Read the state first: a repeated pause activates the endpoint again."""
        path = f"/api/v1/projects/{project_ref.external_id}/endpoints/{endpoint_id}"
        response = await self._request("GET", path)
        if response.status_code == 404:
            raise IntegrationError("CONVOY_ENDPOINT_NOT_FOUND", "The Convoy endpoint is missing")
        status = self._entity(self._require_success(response)).get("status")
        if status in done:
            return
        changed = self._entity(
            self._require_success(await self._request(method, f"{path}/{action}"), ok=(200, 202))
        )
        if changed.get("status") not in done:
            raise IntegrationError(
                "CONVOY_ENDPOINT_NOT_CHANGED", "Convoy did not change the endpoint status"
            )

    async def pause_endpoint(self, project_ref: ExternalRef, endpoint_id: str) -> None:
        await self._set_endpoint_status(
            project_ref, endpoint_id, method="PUT", action="pause", done={"paused", "inactive"}
        )

    async def activate_endpoint(self, project_ref: ExternalRef, endpoint_id: str) -> None:
        await self._set_endpoint_status(
            project_ref, endpoint_id, method="POST", action="activate", done={"active"}
        )

    async def delete_tenant(self, project_ref: ExternalRef, slug: str) -> None:
        """Delete what this tenant has in the shared project, also what was never recorded."""
        await self._delete_channels(project_ref, slug, tuple(Channel))

    async def delete_channel(self, project_ref: ExternalRef, slug: str, channel: Channel) -> None:
        """Also what a creation left half done. Nothing to delete is not an error."""
        await self._delete_channels(project_ref, slug, (channel,))

    async def _delete_channels(
        self, project_ref: ExternalRef, slug: str, channels: tuple[Channel, ...]
    ) -> None:
        for kind in ("subscription", "source", "endpoint"):
            path = f"/api/v1/projects/{project_ref.external_id}/{kind}s"
            names = {f"{slug}-{channel.value}-{kind}" for channel in channels}
            for item in await self._list(path, None, max_pages=None):
                if item.get("name") not in names:
                    continue
                response = await self._request("DELETE", f"{path}/{self._entity_id(item)}")
                # Convoy answers 400 for an endpoint that does not exist.
                if response.status_code == 404 or "not found" in response.text:
                    continue
                self._require_success(response, ok=(200, 201, 202, 204))

    async def list_events(
        self, project_id: str, *, source_id: str, params: dict[str, Any] | None = None
    ) -> RecordList:
        return await self._list(
            f"/api/v1/projects/{project_id}/events", {**(params or {}), "sourceId": source_id}
        )

    async def list_event_deliveries(
        self, project_id: str, *, endpoint_id: str, params: dict[str, Any] | None = None
    ) -> RecordList:
        """Convoy does not filter deliveries by source. Each channel has its own endpoint."""
        return await self._list(
            f"/api/v1/projects/{project_id}/eventdeliveries",
            {**(params or {}), "endpointId": endpoint_id},
        )

    async def _list(
        self, path: str, params: dict[str, Any] | None, *, max_pages: int | None = MAX_PAGES
    ) -> RecordList:
        """The newest records first."""
        query = {"perPage": PAGE_SIZE, "direction": "next", **(params or {})}
        records = RecordList()
        for number in itertools.count(1):
            response = await self._request("GET", path, params=query)
            self._require_success(response)
            payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            page = data if isinstance(data, dict) else {}
            records += [_record(item) for item in self._items(page.get("content") or payload)]
            pagination = page.get("pagination") or {}
            cursor = pagination.get("next_page_cursor")
            if not pagination.get("has_next_page") or not cursor:
                break
            if number == max_pages:
                records.truncated = True
                break
            query["next_page_cursor"] = cursor
        return records

    async def health(self) -> HealthResult:
        return await self._health("/health")
