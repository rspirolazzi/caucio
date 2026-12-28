from __future__ import annotations

from admin_api.core.errors import AppError, ConflictError, ErrorCode
from admin_api.integrations.protocols import IntegrationError

_REJECTIONS = {
    "USER_ALREADY_EXISTS": (
        409, ErrorCode.USER_ALREADY_EXISTS, "The tenant already has a user with this email",
    ),
    "MAX_USERS_REACHED": (
        422, ErrorCode.MAX_USERS_REACHED, "The tenant has no room for more users",
    ),
    "PANEL_USER_NOT_FOUND": (404, ErrorCode.PANEL_USER_NOT_FOUND, "The user does not exist"),
    "STALE_DATA": (409, ErrorCode.STALE_DATA, "The role changed after the operator read it"),
    # Suspended while the request was on its way.
    "TENANT_SUSPENDED": (409, ErrorCode.TENANT_SUSPENDED, "The tenant is suspended"),
}


def instance_error(exc: IntegrationError) -> AppError:
    """What the operator sees when the Medusa of a tenant did not do what was asked."""
    if exc.code in _REJECTIONS:
        status_code, code, detail = _REJECTIONS[exc.code]
        return AppError(status_code=status_code, code=code, detail=detail)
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
