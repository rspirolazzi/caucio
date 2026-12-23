from __future__ import annotations

from admin_api.integrations.http_base import HttpAdapter
from admin_api.integrations.protocols import (
    ExternalRef,
    HealthResult,
    IntegrationError,
    LicenseResult,
    ProvisioningContext,
)


class KeygateAdapter(HttpAdapter):
    def __init__(self, *, base_url: str, token: str | None) -> None:
        super().__init__(base_url=base_url, scope="keygate", token=token)

    async def ensure_customer(self, ctx: ProvisioningContext) -> ExternalRef:
        response = await self._request(
            "GET", "/customers", params={"external_ref": str(ctx.tenant_id)}
        )
        if response.status_code == 200:
            items = self._items(response.json())
            if items:
                item = items[0]
                external_id = item.get("id") or item.get("customer_id")
                if external_id:
                    return ExternalRef(str(external_id), {"external_ref": str(ctx.tenant_id)})
        elif response.status_code != 404:
            self._require_success(response)

        created = await self._request(
            "POST",
            "/customers",
            json={
                "name": ctx.tenant_name,
                "external_ref": str(ctx.tenant_id),
                "country_code": ctx.country_code,
            },
        )
        data = self._require_success(created)
        if not isinstance(data, dict) or not data.get("id"):
            raise IntegrationError("KEYGATE_REQUEST_FAILED", "Keygate did not return a customer id")
        return ExternalRef(str(data["id"]), {"external_ref": str(ctx.tenant_id)})

    async def ensure_license(
        self, customer_ref: ExternalRef, ctx: ProvisioningContext
    ) -> LicenseResult:
        response = await self._request(
            "GET",
            "/licenses",
            params={"customer_id": customer_ref.external_id, "plan_code": ctx.plan_code},
        )
        item: dict | None = None
        if response.status_code == 200:
            items = self._items(response.json())
            item = items[0] if items else None
        elif response.status_code != 404:
            self._require_success(response)

        if item is None:
            created = await self._request(
                "POST",
                "/licenses",
                json={"customer_id": customer_ref.external_id, "plan_code": ctx.plan_code},
            )
            data = self._require_success(created)
            if not isinstance(data, dict):
                raise IntegrationError("KEYGATE_REQUEST_FAILED", "Invalid Keygate license response")
            item = data

        license_id = item.get("id") or item.get("license_id")
        license_key = item.get("license_key")
        if not license_id or not license_key:
            raise IntegrationError(
                "KEYGATE_LICENSE_INVALID", "Keygate did not return a usable license"
            )
        return LicenseResult(
            ExternalRef(str(license_id), {"plan_code": ctx.plan_code}),
            str(license_key),
        )

    async def revoke_license(self, license_ref: ExternalRef) -> None:
        response = await self._request(
            "POST", f"/licenses/{license_ref.external_id}/revoke"
        )
        if response.status_code == 404:
            return
        self._require_success(response, ok=(200, 201, 204))

    async def delete_customer(self, customer_ref: ExternalRef) -> None:
        response = await self._request("DELETE", f"/customers/{customer_ref.external_id}")
        if response.status_code == 404:
            return
        self._require_success(response, ok=(200, 201, 204))

    async def health(self) -> HealthResult:
        return await self._health("/health")
