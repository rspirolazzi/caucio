from __future__ import annotations

import httpx

from admin_api.core.config import Settings
from admin_api.integrations.medusa import MedusaAdapter
from admin_api.integrations.protocols import (
    ExternalRef,
    HealthResult,
    ProvisioningContext,
)


class HttpHealthProbe:
    def __init__(self, settings: Settings, medusa: MedusaAdapter) -> None:
        self.settings = settings
        self.medusa = medusa

    async def _check_url(
        self, component: str, url: str, headers: dict[str, str] | None = None
    ) -> HealthResult:
        if not url:
            return HealthResult(component, False, error_code=f"{component.upper()}_UNAVAILABLE")
        try:
            async with httpx.AsyncClient(timeout=5.0, headers=headers or {}) as client:
                response = await client.get(url)
        except httpx.HTTPError:
            return HealthResult(component, False, error_code=f"{component.upper()}_UNAVAILABLE")
        return HealthResult(component, 200 <= response.status_code < 300)

    async def check_component(
        self, component: str, ctx: ProvisioningContext, medusa_ref: ExternalRef | None = None
    ) -> HealthResult:
        if component == "medusa":
            if medusa_ref is None:
                return HealthResult("medusa", False, error_code="MEDUSA_NOT_PROVISIONED")
            return await self.medusa.health(medusa_ref)

        keygate_token = self.settings.keygate_api_token
        convoy_token = self.settings.convoy_api_token
        n8n_token = self.settings.n8n_api_key
        if component == "keygate":
            return await self._check_url(
                "keygate",
                self.settings.keygate_base_url.rstrip("/") + "/health",
                {"Authorization": f"Bearer {keygate_token.get_secret_value()}"}
                if keygate_token
                else None,
            )
        if component == "convoy":
            return await self._check_url(
                "convoy",
                self.settings.convoy_base_url.rstrip("/") + "/health",
                {"Authorization": f"Bearer {convoy_token.get_secret_value()}"}
                if convoy_token
                else None,
            )
        if component == "n8n":
            return await self._check_url(
                "n8n",
                self.settings.n8n_base_url.rstrip("/") + "/healthz",
                {"X-N8N-API-KEY": n8n_token.get_secret_value()} if n8n_token else None,
            )
        return HealthResult(component, False, error_code="UNKNOWN_COMPONENT")

    async def check_all(
        self, ctx: ProvisioningContext, medusa_ref: ExternalRef | None = None
    ) -> list[HealthResult]:
        return [
            await self.check_component(component, ctx, medusa_ref)
            for component in ("keygate", "convoy", "n8n", "medusa")
        ]
