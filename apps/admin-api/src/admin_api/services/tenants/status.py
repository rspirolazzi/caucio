from __future__ import annotations

from admin_api.core.errors import ConflictError, ErrorCode
from admin_api.domain.tenant import Tenant, TenantStatus


def ensure_provisioned(tenant: Tenant) -> None:
    """Before that, the tenant has no instance or it may be incomplete."""
    if tenant.status in {TenantStatus.PROVISIONING, TenantStatus.PROVISIONING_FAILED}:
        raise ConflictError(
            code=ErrorCode.INVALID_TENANT_STATUS,
            detail="The provisioning of the tenant has not finished",
        )
