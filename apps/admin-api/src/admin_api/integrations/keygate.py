from __future__ import annotations

from typing import Any

from admin_api.integrations.http_base import HttpAdapter
from admin_api.integrations.protocols import (
    ExternalRef,
    HealthResult,
    IntegrationError,
    LicenseResult,
    ProvisioningContext,
)

# Keygate has no separate "customer" resource in its public admin API. A
# tenant is represented by the license's external_customer_id instead.
_KEYGATE_LICENSES = "/api/v1/admin/licenses"
_KEYGATE_LICENSE_KEY = "/api/v1/admin/licenses/{id}/key"
_KEYGATE_LICENSE_REVOKE = "/api/v1/admin/licenses/{id}/revoke"


class KeygateAdapter(HttpAdapter):
    def __init__(
        self,
        *,
        base_url: str,
        token: str | None,
        product_id: str = "",
        plan_id: str = "",
    ) -> None:
        super().__init__(base_url=base_url, scope="keygate", token=token)
        self.product_id = product_id
        self.plan_id = plan_id

    def _data(self, payload: Any) -> dict[str, Any]:
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, dict):
                return data
            return payload
        return {}

    def _licenses(self, payload: Any) -> list[dict[str, Any]]:
        licenses = self._data(payload).get("licenses")
        if isinstance(licenses, list):
            return [item for item in licenses if isinstance(item, dict)]
        return []

    async def ensure_customer(self, ctx: ProvisioningContext) -> ExternalRef:
        external_id = str(ctx.tenant_id)
        return ExternalRef(external_id, {"external_ref": external_id})

    async def ensure_license(
        self, customer_ref: ExternalRef, ctx: ProvisioningContext
    ) -> LicenseResult:
        if not self.product_id or not self.plan_id:
            raise IntegrationError(
                "KEYGATE_CONFIG_MISSING",
                "KEYGATE_PRODUCT_ID and KEYGATE_PLAN_ID are required",
            )

        response = await self._request(
            "GET",
            _KEYGATE_LICENSES,
            params={
                "product_id": self.product_id,
                "external_customer_id": customer_ref.external_id,
            },
        )
        item: dict[str, Any] | None = None
        if response.status_code == 200:
            items = self._licenses(response.json())
            item = items[0] if items else None
        elif response.status_code != 404:
            self._require_success(response)

        if item is not None:
            license_id = item.get("id")
            if license_id:
                license_key = await self._license_key(str(license_id), item)
                return LicenseResult(
                    ExternalRef(str(license_id), {"plan_code": ctx.plan_code}),
                    license_key,
                )

        created = await self._request(
            "POST",
            _KEYGATE_LICENSES,
            json={
                "product_id": self.product_id,
                "plan_id": self.plan_id,
                "email": ctx.contact_email
                or f"tenant-{ctx.tenant_id}@caucio.local",
                "external_customer_id": customer_ref.external_id,
                "notes": f"Tenant {ctx.slug}",
            },
        )
        data = self._require_success(created, ok=(200, 201))
        created_data = self._data(data)
        license_id = created_data.get("id")
        created_key = created_data.get("license_key")
        if not license_id:
            raise IntegrationError(
                "KEYGATE_REQUEST_FAILED", "Keygate did not return a license id"
            )
        if not created_key:
            created_key = await self._license_key(str(license_id), created_data)
        return LicenseResult(
            ExternalRef(str(license_id), {"plan_code": ctx.plan_code}),
            str(created_key),
        )

    async def _license_key(
        self, license_id: str, item: dict[str, Any]
    ) -> str:
        key = item.get("license_key")
        if key:
            return str(key)
        response = await self._request(
            "GET", _KEYGATE_LICENSE_KEY.format(id=license_id)
        )
        data = self._require_success(response)
        key = self._data(data).get("license_key")
        if not key:
            raise IntegrationError(
                "KEYGATE_REQUEST_FAILED", "Keygate did not return a license key"
            )
        return str(key)

    async def revoke_license(self, license_ref: ExternalRef) -> None:
        response = await self._request(
            "POST",
            _KEYGATE_LICENSE_REVOKE.format(id=license_ref.external_id),
        )
        if response.status_code == 404:
            return
        self._require_success(response, ok=(200, 201, 204))

    async def delete_customer(self, customer_ref: ExternalRef) -> None:
        # The license keeps Keygate's external_customer_id; there is no
        # customer object to delete. Rollback revokes the license separately.
        return None

    async def health(self) -> HealthResult:
        return await self._health("/health")
