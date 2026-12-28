from __future__ import annotations

from typing import Any

from admin_api.integrations.http_base import HttpAdapter
from admin_api.integrations.protocols import (
    ExternalRef,
    HealthResult,
    IntegrationError,
    LicenseResult,
    LicenseState,
    PlanInfo,
    ProvisioningContext,
)

# Keygate has no separate "customer" resource in its public admin API. A
# tenant is represented by the license's external_customer_id instead.
_KEYGATE_PLANS = "/api/v1/admin/plans"
_KEYGATE_ENTITLEMENTS = "/api/v1/admin/entitlements"
_KEYGATE_LICENSES = "/api/v1/admin/licenses"
_KEYGATE_LICENSE_KEY = "/api/v1/admin/licenses/{id}/key"
_KEYGATE_LICENSE_REVOKE = "/api/v1/admin/licenses/{id}/revoke"

PLAN_SLUG_PREFIX = "plan-"
SOURCE_LIMIT = "max_sources"
# There is nothing left to suspend.
_UNUSABLE_STATUSES = {"suspended", "revoked", "expired", "canceled"}


def _source_limit(plan: dict[str, Any]) -> int | None:
    for entitlement in plan.get("entitlements") or []:
        if entitlement.get("feature") == SOURCE_LIMIT:
            value = str(entitlement.get("value") or "")
            return int(value) if value.isascii() and value.isdigit() else None
    return None


class KeygateAdapter(HttpAdapter):
    def __init__(
        self,
        *,
        base_url: str,
        token: str | None,
        product_id: str = "",
        license_email: str = "",
    ) -> None:
        super().__init__(base_url=base_url, scope="keygate", token=token)
        self.product_id = product_id
        self.license_email = license_email

    def _data(self, payload: Any) -> dict[str, Any]:
        if isinstance(payload, dict):
            data = payload.get("data")
            if isinstance(data, dict):
                return data
            return payload
        return {}

    def _records(self, payload: Any, key: str) -> list[dict[str, Any]]:
        records = self._data(payload).get(key)
        if isinstance(records, list):
            return [item for item in records if isinstance(item, dict)]
        return []

    async def _plans(self) -> list[dict[str, Any]]:
        if not self.product_id:
            raise IntegrationError("KEYGATE_CONFIG_MISSING", "KEYGATE_PRODUCT_ID is required")
        response = await self._request(
            "GET", _KEYGATE_PLANS, params={"product_id": self.product_id}
        )
        return self._records(self._require_success(response), "plans")

    async def ensure_plan(self, plan_code: str, *, name: str, max_sources: int) -> bool:
        """Create the plan or its limit if missing. It never changes what already exists."""
        slug = f"{PLAN_SLUG_PREFIX}{plan_code}"
        plan = next((item for item in await self._plans() if item.get("slug") == slug), None)
        if plan is not None and any(
            entitlement.get("feature") == SOURCE_LIMIT
            for entitlement in plan.get("entitlements") or []
        ):
            return False
        if plan is None:
            created = await self._request(
                "POST",
                _KEYGATE_PLANS,
                json={
                    "product_id": self.product_id,
                    "name": name,
                    "slug": slug,
                    "license_type": "perpetual",
                },
            )
            plan = self._data(self._require_success(created))
        if not plan.get("id"):
            raise IntegrationError("KEYGATE_REQUEST_FAILED", "Keygate did not return a plan id")
        self._require_success(
            await self._request(
                "POST",
                _KEYGATE_ENTITLEMENTS,
                json={
                    "plan_id": plan["id"],
                    "feature": SOURCE_LIMIT,
                    "value_type": "int",
                    "value": str(max_sources),
                },
            )
        )
        return True

    async def list_plans(self) -> list[PlanInfo]:
        """The active plans of the platform. The product may have others."""
        return [
            PlanInfo(slug.removeprefix(PLAN_SLUG_PREFIX), str(plan["id"]), _source_limit(plan))
            for plan in await self._plans()
            if (slug := str(plan.get("slug") or "")).startswith(PLAN_SLUG_PREFIX)
            and plan.get("id")
            and plan.get("active", True)
        ]

    async def get_plan(self, plan_code: str) -> PlanInfo:
        for plan in await self.list_plans():
            if plan.code == plan_code:
                return plan
        raise IntegrationError("KEYGATE_PLAN_NOT_FOUND", f"Keygate has no active plan {plan_code}")

    async def get_license(self, license_ref: ExternalRef) -> LicenseState | None:
        response = await self._request("GET", f"{_KEYGATE_LICENSES}/{license_ref.external_id}")
        if response.status_code == 404:
            return None
        data = self._data(self._require_success(response))
        plan = data.get("plan") or {}
        slug = str(plan.get("slug") or "")
        return LicenseState(
            status=str(data.get("status") or ""),
            plan_code=slug.removeprefix(PLAN_SLUG_PREFIX) or None,
            max_sources=_source_limit(plan),
            usable=data.get("key_usable") is True,
        )

    async def _existing_license(self, license_ref: ExternalRef) -> LicenseState:
        state = await self.get_license(license_ref)
        if state is None:
            raise IntegrationError("KEYGATE_LICENSE_NOT_FOUND", "The license is not in Keygate")
        return state

    async def suspend_license(self, license_ref: ExternalRef) -> None:
        # Keygate answers a repeated suspension with an error, so the state is read first.
        if (await self._existing_license(license_ref)).status in _UNUSABLE_STATUSES:
            return
        self._require_success(
            await self._request(
                "POST", f"{_KEYGATE_LICENSES}/{license_ref.external_id}/suspend"
            )
        )

    async def reinstate_license(self, license_ref: ExternalRef) -> None:
        state = await self._existing_license(license_ref)
        if state.status == "revoked":
            raise IntegrationError("KEYGATE_LICENSE_REVOKED", "The license is revoked")
        usable = state.usable
        if state.status == "suspended":
            response = await self._request(
                "POST", f"{_KEYGATE_LICENSES}/{license_ref.external_id}/reinstate"
            )
            usable = self._data(self._require_success(response)).get("usable") is True
        if not usable:
            # For example, its expiry date passed while it was suspended.
            raise IntegrationError("KEYGATE_LICENSE_NOT_USABLE", "The license is not usable")

    async def change_plan(self, license_ref: ExternalRef, plan: PlanInfo) -> None:
        response = await self._request(
            "POST",
            f"{_KEYGATE_LICENSES}/{license_ref.external_id}/change-plan",
            json={"plan_id": plan.external_id},
        )
        if response.status_code == 404:
            raise IntegrationError("KEYGATE_LICENSE_NOT_FOUND", "The license is not in Keygate")
        self._require_success(response)

    async def ensure_customer(self, ctx: ProvisioningContext) -> ExternalRef:
        external_id = str(ctx.tenant_id)
        return ExternalRef(external_id, {"external_ref": external_id})

    async def ensure_license(
        self, customer_ref: ExternalRef, ctx: ProvisioningContext
    ) -> LicenseResult:
        if not self.product_id or not self.license_email:
            raise IntegrationError(
                "KEYGATE_CONFIG_MISSING",
                "KEYGATE_PRODUCT_ID and KEYGATE_LICENSE_EMAIL are required",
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
            # A failed provisioning revokes its license, and Keygate still lists it.
            item = next(
                (
                    found
                    for found in self._records(response.json(), "licenses")
                    if found.get("status") != "revoked"
                ),
                None,
            )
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
                "plan_id": (await self.get_plan(ctx.plan_code)).external_id,
                # Keygate sends the license key to this address.
                "email": self.license_email,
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
