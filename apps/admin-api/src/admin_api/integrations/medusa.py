from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import replace
from typing import Any

import httpx

from admin_api.core.config import Settings
from admin_api.integrations.protocols import (
    ContainerSpec,
    DockerRuntime,
    ExternalRef,
    HealthResult,
    IntegrationError,
    ProvisioningContext,
    UserResult,
    UserSpec,
)


class MedusaAdapter:
    def __init__(self, settings: Settings, docker_runtime: DockerRuntime) -> None:
        self.settings = settings
        self.docker_runtime = docker_runtime
        self._tokens: dict[str, str] = {}

    def _headers(
        self, instance_ref: ExternalRef, *, internal_token: str | None = None
    ) -> dict[str, str]:
        token = internal_token or self._tokens.get(instance_ref.external_id)
        if token is None and self.settings.medusa_admin_api_token is not None:
            token = self.settings.medusa_admin_api_token.get_secret_value()
        if token is None:
            return {}
        return {self.settings.medusa_internal_token_header: token}

    def _base_url(self, instance_ref: ExternalRef) -> str:
        return f"http://{instance_ref.external_id}:9000"

    async def ensure_instance(
        self,
        ctx: ProvisioningContext,
        runtime_spec: ContainerSpec,
        *,
        internal_token: str | None = None,
        replace_existing: bool = False,
    ) -> ExternalRef:
        environment = dict(runtime_spec.environment)
        if internal_token is None and self.settings.medusa_admin_api_token is not None:
            environment["MEDUSA_INTERNAL_TOKEN"] = (
                self.settings.medusa_admin_api_token.get_secret_value()
            )
        spec = replace(runtime_spec, environment=environment)
        if replace_existing:
            ref = await self.docker_runtime.replace_container(spec)
        else:
            ref = await self.docker_runtime.ensure_container(spec)
        if internal_token is not None:
            self._tokens[ref.external_id] = internal_token
        return ref

    async def run_bootstrap(self, instance_ref: ExternalRef) -> None:
        deadline = time.monotonic() + self.settings.medusa_health_timeout_seconds
        while time.monotonic() < deadline:
            result = await self.health(instance_ref)
            if result.healthy:
                return
            await asyncio.sleep(self.settings.medusa_health_interval_seconds)
        raise IntegrationError(
            "MEDUSA_HEALTH_TIMEOUT",
            "Medusa did not become healthy before the timeout",
            transient=True,
        )

    async def ensure_initial_users(
        self, instance_ref: ExternalRef, ctx: ProvisioningContext, users: list[UserSpec]
    ) -> list[UserResult]:
        results: list[UserResult] = []
        url = f"{self._base_url(instance_ref)}/internal/panel-users"
        try:
            async with httpx.AsyncClient(
                timeout=20.0, headers=self._headers(instance_ref)
            ) as client:
                for user in users:
                    response = await client.post(
                        url,
                        json={
                            "email": str(user.email),
                            "role": user.role.value,
                            # Nobody receives it: the operator makes another one to give.
                            "password": secrets.token_urlsafe(32),
                            "must_change_password": True,
                        },
                    )
                    if response.status_code >= 500:
                        raise IntegrationError(
                            "MEDUSA_USER_CREATION_FAILED",
                            "Medusa could not create an initial user",
                            transient=True,
                        )
                    if response.status_code not in {200, 201}:
                        raise IntegrationError(
                            "MEDUSA_USER_CREATION_FAILED",
                            "Medusa rejected an initial user",
                        )
                    data = response.json()
                    external_id = data.get("id")
                    if not external_id:
                        raise IntegrationError(
                            "MEDUSA_USER_CREATION_FAILED",
                            "Medusa did not return a user id",
                        )
                    results.append(
                        UserResult(
                            external_id=str(external_id),
                            email=str(user.email),
                            role=user.role,
                        )
                    )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc
        return results

    async def delete_initial_users(
        self, instance_ref: ExternalRef, users: list[UserResult | str]
    ) -> None:
        emails = {item if isinstance(item, str) else item.email for item in users}
        try:
            async with httpx.AsyncClient(
                timeout=20.0, headers=self._headers(instance_ref)
            ) as client:
                for email in emails:
                    response = await client.delete(
                        f"{self._base_url(instance_ref)}/internal/panel-users/{email}"
                    )
                    if response.status_code not in {200, 204, 404}:
                        if response.status_code >= 500:
                            raise IntegrationError(
                                "MEDUSA_USER_DELETE_FAILED",
                                "Medusa could not delete an initial user",
                                transient=True,
                            )
                        raise IntegrationError(
                            "MEDUSA_USER_DELETE_FAILED",
                            "Medusa rejected the initial user deletion",
                        )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc

    async def delete_instance(self, instance_ref: ExternalRef) -> None:
        await self.docker_runtime.remove_container(instance_ref.external_id)

    async def _send(
        self,
        method: str,
        instance_ref: ExternalRef,
        path: str,
        internal_token: str | None,
        **options: Any,
    ) -> httpx.Response:
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                headers=self._headers(instance_ref, internal_token=internal_token),
            ) as client:
                return await client.request(
                    method, f"{self._base_url(instance_ref)}{path}", **options
                )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc

    async def list_panel_users(
        self, instance_ref: ExternalRef, *, internal_token: str | None = None
    ) -> list[dict[str, Any]]:
        response = await self._send("GET", instance_ref, "/internal/panel-users", internal_token)
        if response.status_code == 404:
            # Older instances only have the route to create them.
            raise IntegrationError("MEDUSA_OUTDATED", "Medusa cannot list the panel users")
        try:
            users = response.json()["users"] if response.status_code == 200 else None
        except (ValueError, KeyError, TypeError):
            users = None
        if not isinstance(users, list):
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE",
                f"Medusa returned HTTP {response.status_code} without the panel users",
                transient=True,
            )
        return users

    async def set_merchant_name(
        self, instance_ref: ExternalRef, name: str, *, internal_token: str | None = None
    ) -> None:
        response = await self._send(
            "PUT", instance_ref, "/internal/merchant-profile", internal_token, json={"name": name}
        )
        if response.status_code == 204:
            return
        # Older instances do not have the route, and while suspended they block it.
        if response.status_code == 404 or "TENANT_SUSPENDED" in response.text:
            raise IntegrationError("MEDUSA_OUTDATED", "Medusa cannot change the name")
        raise IntegrationError(
            "MEDUSA_UNAVAILABLE",
            f"Medusa returned HTTP {response.status_code} to the change of name",
            transient=response.status_code >= 500,
        )

    async def _access(
        self, method: str, instance_ref: ExternalRef, internal_token: str | None, **options: Any
    ) -> bool:
        response = await self._send(
            method, instance_ref, "/internal/access", internal_token, **options
        )
        if response.status_code != 200:
            raise IntegrationError(
                "MEDUSA_ACCESS_FAILED",
                f"Medusa returned HTTP {response.status_code}",
                transient=response.status_code >= 500,
            )
        return response.json().get("suspended") is True

    async def is_suspended(
        self, instance_ref: ExternalRef, *, internal_token: str | None = None
    ) -> bool:
        return await self._access("GET", instance_ref, internal_token)

    async def set_suspended(
        self, instance_ref: ExternalRef, suspended: bool, *, internal_token: str | None = None
    ) -> None:
        await self._access("PUT", instance_ref, internal_token, json={"suspended": suspended})

    async def report_ingestion_failure(
        self,
        instance_ref: ExternalRef,
        payload: dict[str, Any],
        *,
        internal_token: str | None = None,
    ) -> None:
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                headers=self._headers(instance_ref, internal_token=internal_token),
            ) as client:
                response = await client.post(
                    f"{self._base_url(instance_ref)}/internal/notifications/ingestion-failures",
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc
        if response.status_code != 202:
            raise IntegrationError(
                "INGESTION_FAILURE_NOT_REPORTED",
                f"Medusa returned HTTP {response.status_code}",
                transient=response.status_code >= 500,
            )

    def _order_state_error(self, response: httpx.Response) -> IntegrationError:
        if response.status_code >= 500:
            return IntegrationError(
                "MEDUSA_UNAVAILABLE",
                "Medusa returned a server error",
                transient=True,
            )
        try:
            data = response.json()
        except ValueError:
            data = {}
        code = str(data.get("code") or "ORDER_STATE_FAILED")
        detail = str(data.get("detail") or data.get("message") or "Medusa rejected the request")
        if response.status_code in {401, 403}:
            return IntegrationError("MEDUSA_UNAUTHORIZED", detail)
        if response.status_code == 404:
            return IntegrationError("STATE_NOT_FOUND", detail)
        if response.status_code == 409:
            return IntegrationError(code, detail)
        if response.status_code == 422:
            return IntegrationError(code, detail)
        return IntegrationError(code, detail)

    async def get_order_state_catalog(
        self,
        instance_ref: ExternalRef,
        *,
        version: int | None = None,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, int] = {}
        if version is not None:
            params["version"] = version
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                headers=self._headers(instance_ref, internal_token=internal_token),
            ) as client:
                response = await client.get(
                    f"{self._base_url(instance_ref)}/internal/order-states",
                    params=params,
                )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc
        if response.status_code != 200:
            raise self._order_state_error(response)
        return dict(response.json())

    async def list_order_state_versions(
        self,
        instance_ref: ExternalRef,
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                headers=self._headers(instance_ref, internal_token=internal_token),
            ) as client:
                response = await client.get(
                    f"{self._base_url(instance_ref)}/internal/order-states/versions"
                )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc
        if response.status_code != 200:
            raise self._order_state_error(response)
        return dict(response.json())

    async def create_order_state_catalog(
        self,
        instance_ref: ExternalRef,
        payload: dict[str, Any],
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                headers=self._headers(instance_ref, internal_token=internal_token),
            ) as client:
                response = await client.post(
                    f"{self._base_url(instance_ref)}/internal/order-states",
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc
        if response.status_code not in {200, 201}:
            raise self._order_state_error(response)
        return dict(response.json())

    async def get_order_status_history(
        self,
        instance_ref: ExternalRef,
        order_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, str | int] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                headers=self._headers(instance_ref, internal_token=internal_token),
            ) as client:
                response = await client.get(
                    f"{self._base_url(instance_ref)}/internal/orders/{order_id}/status-history",
                    params=params,
                )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc
        if response.status_code != 200:
            raise self._order_state_error(response)
        return dict(response.json())

    async def transition_order_status(
        self,
        instance_ref: ExternalRef,
        order_id: str,
        payload: dict[str, Any],
        *,
        internal_token: str | None = None,
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                timeout=20.0,
                headers=self._headers(instance_ref, internal_token=internal_token),
            ) as client:
                response = await client.post(
                    f"{self._base_url(instance_ref)}/internal/orders/{order_id}/transitions",
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc
        if response.status_code != 200:
            raise self._order_state_error(response)
        return dict(response.json())

    async def list_order_alerts(
        self,
        instance_ref: ExternalRef,
        *,
        channel: str | None = None,
        resolved: bool | None = None,
        limit: int = 50,
    ) -> list[dict]:
        params: dict[str, str | int] = {"limit": limit}
        if channel:
            params["channel"] = channel
        if resolved is not None:
            params["resolved"] = str(resolved).lower()
        try:
            async with httpx.AsyncClient(
                timeout=20.0, headers=self._headers(instance_ref)
            ) as client:
                response = await client.get(
                    f"{self._base_url(instance_ref)}/internal/orders/alerts",
                    params=params,
                )
        except httpx.HTTPError as exc:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa is unreachable", transient=True
            ) from exc
        if response.status_code >= 500:
            raise IntegrationError(
                "MEDUSA_UNAVAILABLE", "Medusa returned a server error", transient=True
            )
        if response.status_code != 200:
            raise IntegrationError(
                "MEDUSA_ALERTS_FAILED", "Medusa rejected the alerts query"
            )
        data = response.json()
        return list(data.get("items", [])) if isinstance(data, dict) else []

    async def health(self, instance_ref: ExternalRef) -> HealthResult:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self._base_url(instance_ref)}/health")
        except httpx.HTTPError:
            return HealthResult("medusa", False, error_code="MEDUSA_UNAVAILABLE")
        return HealthResult("medusa", response.status_code == 200)
