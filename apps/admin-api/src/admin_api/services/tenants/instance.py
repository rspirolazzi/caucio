from __future__ import annotations

from admin_api.core.errors import AppError, ConflictError, ErrorCode
from admin_api.integrations.protocols import IntegrationError


def instance_error(exc: IntegrationError) -> AppError:
    """What the operator sees when the Medusa of a tenant did not do what was asked."""
    if exc.code == "MEDUSA_OUTDATED":
        return ConflictError(
            code=ErrorCode.TENANT_INSTANCE_OUTDATED,
            detail="The instance of the tenant is older than this function",
        )
    return AppError(
        status_code=503,
        code=ErrorCode.TENANT_INSTANCE_UNAVAILABLE,
        detail="The instance of the tenant did not answer",
    )
