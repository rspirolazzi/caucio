from __future__ import annotations

from typing import Any

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from admin_api.core.config import Settings, get_settings
from admin_api.core.errors import ForbiddenError, UnauthorizedError
from admin_api.core.security import OperatorPrincipal, authenticate_token
from admin_api.db.session import get_session
from admin_api.integrations.factory import build_integration_stack

bearer_scheme = HTTPBearer(
    scheme_name="bearerAuth",
    bearerFormat="JWT",
    auto_error=False,
    description="JWT de operador con el permiso platform_admin",
)


async def get_operator(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> OperatorPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError()
    return await authenticate_token(credentials.credentials, settings)


async def require_platform_admin(
    operator: OperatorPrincipal = Depends(get_operator),
    settings: Settings = Depends(get_settings),
) -> OperatorPrincipal:
    if not operator.has_role(settings.platform_admin_role):
        raise ForbiddenError()
    return operator


async def get_stack(settings: Settings = Depends(get_settings)) -> Any:
    return build_integration_stack(settings)


__all__ = ["get_session", "get_operator", "require_platform_admin", "get_stack"]
