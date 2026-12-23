from __future__ import annotations

from typing import Any

from admin_api.domain.channels import Channel
from admin_api.integrations.http_base import HttpAdapter
from admin_api.integrations.protocols import (
    ExternalRef,
    HealthResult,
    IntegrationError,
    ProvisioningContext,
)
from admin_api.services.ingestion.channel_profiles import ChannelSourceProfile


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

    @staticmethod
    def _project_api_key(payload: Any) -> str | None:
        if not isinstance(payload, dict):
            return None
        data = payload.get("data", payload)
        if not isinstance(data, dict):
            return None
        api_key = data.get("api_key")
        if isinstance(api_key, dict):
            value = api_key.get("key") or api_key.get("value")
        else:
            value = api_key
        return str(value) if value else None

    async def ensure_project(self, ctx: ProvisioningContext) -> ExternalRef:
        name = f"tenant-{ctx.slug}"
        params: dict[str, Any] = {"name": name}
        params.update(self._organisation_params())
        response = await self._request("GET", "/api/v1/projects", params=params)
        if response.status_code == 200:
            for item in self._items(response.json()):
                project_id = self._entity_id(item)
                if project_id:
                    updated = await self._request(
                        "PUT",
                        f"/api/v1/projects/{project_id}",
                        json={"name": name, "config": self._project_config()},
                    )
                    if updated.status_code not in {404, 405}:
                        self._require_success(updated, ok=(200, 201, 204))
                    return ExternalRef(project_id, {"owner_id": str(ctx.tenant_id)})
        elif response.status_code != 404:
            self._require_success(response)
        created = await self._request(
            "POST",
            "/api/v1/projects",
            params=self._organisation_params() or None,
            json={
                "name": name,
                "type": "incoming",
                "config": self._project_config(),
            },
        )
        data = self._require_success(created)
        entity = self._entity(data)
        project_id = self._entity_id(entity)
        if not project_id:
            raise IntegrationError("CONVOY_PROJECT_FAILED", "Convoy did not return a project id")
        metadata: dict[str, Any] = {"owner_id": str(ctx.tenant_id)}
        project_api_key = self._project_api_key(data)
        if project_api_key:
            metadata["project_api_key"] = project_api_key
        return ExternalRef(project_id, metadata)

    async def ensure_endpoint(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        webhook_url: str,
        endpoint_secret: str,
        project_token: str | None = None,
    ) -> ExternalRef:
        name = f"{ctx.slug}-{channel.value}-endpoint"
        base = f"/api/v1/projects/{project_ref.external_id}"
        response = await self._request(
            "GET", f"{base}/endpoints", params={"name": name}, token=project_token
        )
        if response.status_code == 200:
            for item in self._items(response.json()):
                endpoint_id = self._entity_id(item)
                if endpoint_id:
                    updated = await self._request(
                        "PUT",
                        f"{base}/endpoints/{endpoint_id}",
                        token=project_token,
                        json={
                            "name": name,
                            "url": webhook_url,
                            "owner_id": str(ctx.tenant_id),
                            "secret": endpoint_secret,
                        },
                    )
                    if updated.status_code not in {404, 405}:
                        self._require_success(updated, ok=(200, 201, 204))
                    return ExternalRef(
                        endpoint_id,
                        {
                            "channel": channel.value,
                            "url": webhook_url,
                            "owner_id": str(ctx.tenant_id),
                        },
                    )
        elif response.status_code != 404:
            self._require_success(response)
        created = await self._request(
            "POST",
            f"{base}/endpoints",
            token=project_token,
            json={
                "name": name,
                "url": webhook_url,
                "owner_id": str(ctx.tenant_id),
                "secret": endpoint_secret,
            },
        )
        data = self._require_success(created)
        entity = self._entity(data)
        endpoint_id = self._entity_id(entity)
        if not endpoint_id:
            raise IntegrationError("CONVOY_ENDPOINT_FAILED", "Convoy did not return an endpoint id")
        return ExternalRef(
            endpoint_id,
            {
                "channel": channel.value,
                "url": entity.get("url") or webhook_url,
                "owner_id": str(ctx.tenant_id),
            },
        )

    async def ensure_source(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        profile: ChannelSourceProfile,
        hmac_secret: str | None = None,
        project_token: str | None = None,
    ) -> ExternalRef:
        name = f"{ctx.slug}-{channel.value}-source"
        base = f"/api/v1/projects/{project_ref.external_id}"
        response = await self._request(
            "GET", f"{base}/sources", params={"name": name}, token=project_token
        )
        if response.status_code == 200:
            for item in self._items(response.json()):
                source_id = self._entity_id(item)
                if source_id:
                    update_payload: dict[str, Any] = {
                        "name": name,
                        "idempotency_keys": list(profile.idempotency_key_locations),
                    }
                    if hmac_secret:
                        update_payload["verifier"] = profile.verifier_config(hmac_secret)
                    updated = await self._request(
                        "PUT",
                        f"{base}/sources/{source_id}",
                        token=project_token,
                        json=update_payload,
                    )
                    if updated.status_code not in {404, 405}:
                        self._require_success(updated, ok=(200, 201, 204))
                    return ExternalRef(
                        source_id,
                        {
                            "channel": channel.value,
                            "url": item.get("url") or "",
                            "profile_version": profile.profile_version,
                        },
                    )
        elif response.status_code != 404:
            self._require_success(response)
        payload: dict[str, Any] = {
            "name": name,
            "type": "http",
            "idempotency_keys": list(profile.idempotency_key_locations),
        }
        if hmac_secret:
            payload["verifier"] = profile.verifier_config(hmac_secret)
        created = await self._request(
            "POST", f"{base}/sources", json=payload, token=project_token
        )
        data = self._require_success(created)
        entity = self._entity(data)
        source_id = self._entity_id(entity)
        if not source_id:
            raise IntegrationError("CONVOY_SOURCE_FAILED", "Convoy did not return a source id")
        return ExternalRef(
            source_id,
            {
                "channel": channel.value,
                "url": entity.get("url") or "",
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
        project_token: str | None = None,
    ) -> None:
        base = f"/api/v1/projects/{project_ref.external_id}"
        response = await self._request(
            "PUT",
            f"{base}/sources/{source_id}",
            token=project_token,
            json={
                "verifier": profile.verifier_config(hmac_secret),
                "idempotency_keys": list(profile.idempotency_key_locations),
            },
        )
        self._require_success(response, ok=(200, 201, 204))

    async def ensure_subscription(
        self,
        project_ref: ExternalRef,
        source_ref: ExternalRef,
        endpoint_ref: ExternalRef,
        channel: Channel,
        *,
        ctx: ProvisioningContext,
        retry_policy: dict[str, Any] | None = None,
        project_token: str | None = None,
    ) -> ExternalRef:
        base = f"/api/v1/projects/{project_ref.external_id}"
        response = await self._request(
            "GET",
            f"{base}/subscriptions",
            params={
                "source_id": source_ref.external_id,
                "endpoint_id": endpoint_ref.external_id,
            },
            token=project_token,
        )
        if response.status_code == 200:
            for item in self._items(response.json()):
                subscription_id = self._entity_id(item)
                if subscription_id:
                    update_payload: dict[str, Any] = {
                        "name": f"{ctx.slug}-{channel.value}-subscription",
                        "source_id": source_ref.external_id,
                        "endpoint_id": endpoint_ref.external_id,
                    }
                    if retry_policy:
                        update_payload["config"] = {"strategy": retry_policy}
                    updated = await self._request(
                        "PUT",
                        f"{base}/subscriptions/{subscription_id}",
                        token=project_token,
                        json=update_payload,
                    )
                    if updated.status_code not in {404, 405}:
                        self._require_success(updated, ok=(200, 201, 204))
                    return ExternalRef(subscription_id, {"channel": channel.value})
        elif response.status_code != 404:
            self._require_success(response)
        payload: dict[str, Any] = {
            "name": f"{ctx.slug}-{channel.value}-subscription",
            "source_id": source_ref.external_id,
            "endpoint_id": endpoint_ref.external_id,
        }
        if retry_policy:
            payload["config"] = {"strategy": retry_policy}
        created = await self._request(
            "POST", f"{base}/subscriptions", json=payload, token=project_token
        )
        data = self._require_success(created)
        entity = self._entity(data)
        subscription_id = self._entity_id(entity)
        if not subscription_id:
            raise IntegrationError(
                "CONVOY_SUBSCRIPTION_FAILED", "Convoy did not return a subscription id"
            )
        return ExternalRef(subscription_id, {"channel": channel.value})

    async def delete_project(
        self, project_ref: ExternalRef, *, project_token: str | None = None
    ) -> None:
        response = await self._request(
            "DELETE",
            f"/api/v1/projects/{project_ref.external_id}",
            token=project_token,
        )
        if response.status_code == 404:
            return
        self._require_success(response, ok=(200, 201, 204))

    async def list_events(
        self,
        project_id: str,
        *,
        project_token: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        response = await self._request(
            "GET",
            f"/api/v1/projects/{project_id}/events",
            params=params,
            token=project_token,
        )
        self._require_success(response)
        return self._items(response.json())

    async def list_event_deliveries(
        self,
        project_id: str,
        *,
        project_token: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        response = await self._request(
            "GET",
            f"/api/v1/projects/{project_id}/eventdeliveries",
            params=params,
            token=project_token,
        )
        self._require_success(response)
        return self._items(response.json())

    async def health(self) -> HealthResult:
        return await self._health("/health")
