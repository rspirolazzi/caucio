from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import replace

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

    def _headers(self, instance_ref: ExternalRef) -> dict[str, str]:
        token = self._tokens.get(instance_ref.external_id)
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
    ) -> ExternalRef:
        environment = dict(runtime_spec.environment)
        if internal_token is None and self.settings.medusa_admin_api_token is not None:
            environment["MEDUSA_INTERNAL_TOKEN"] = (
                self.settings.medusa_admin_api_token.get_secret_value()
            )
        spec = replace(runtime_spec, environment=environment)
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
                    temporary_password = f"Tmp-{uuid.uuid4().hex}"
                    response = await client.post(
                        url,
                        json={
                            "email": str(user.email),
                            "role": user.role.value,
                            "password": temporary_password,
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
                            temporary_password=temporary_password,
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
