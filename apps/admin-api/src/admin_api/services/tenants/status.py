from __future__ import annotations

from admin_api.core.errors import ConflictError, ErrorCode
from admin_api.domain.tenant import Tenant, TenantStatus


def ensure_active(tenant: Tenant) -> None:
    """For what a suspended tenant cannot change until it is reactivated."""
    if tenant.status == TenantStatus.SUSPENDED:
        raise ConflictError(code=ErrorCode.TENANT_SUSPENDED, detail="The tenant is suspended")
    if tenant.status != TenantStatus.ACTIVE:
        raise ConflictError(
            code=ErrorCode.INVALID_TENANT_STATUS, detail="The tenant is not active"
        )


def ensure_provisioned(tenant: Tenant) -> None:
    """Before that, the tenant has no instance or it may be incomplete."""
    if tenant.status in {TenantStatus.PROVISIONING, TenantStatus.PROVISIONING_FAILED}:
        raise ConflictError(
            code=ErrorCode.INVALID_TENANT_STATUS,
            detail="The provisioning of the tenant has not finished",
        )
