from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from admin_api.api.activity import operation_name
from admin_api.core.config import Settings, get_settings
from admin_api.core.errors import (
    ErrorCode,
    ForbiddenError,
    ServiceUnavailableError,
    UnauthorizedError,
)
from admin_api.core.logging import get_logger
from admin_api.core.security import OperatorPrincipal, dev_principal
from admin_api.db.session import get_session, get_sessionmaker
from admin_api.domain.activity import ActivityTarget
from admin_api.domain.channels import Channel
from admin_api.domain.operators import Operator, OperatorRole, OperatorSession, SessionStage
from admin_api.integrations.factory import build_integration_stack, build_novu_adapter
from admin_api.integrations.inbox_sessions import InboxSessions
from admin_api.services.activity import ActivityEntry, begin_activity
from admin_api.services.operators.sessions import find_session

logger = get_logger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# They use POST and change nothing in the tenant.
OPEN_TO_READERS = {"checkTenantHealth"}


def session_cookie_name(settings: Settings) -> str:
    # The browser only accepts the prefix over https, and then no other host can set the cookie.
    prefix = "__Host-" if settings.admin_panel_uses_https else ""
    return f"{prefix}caucio_admin_session"


async def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """For what must be stored whether or not the request succeeds."""
    return get_sessionmaker()


def check_origin(request: Request, settings: Settings) -> None:
    """A page of another site can make the browser send the cookie, but not this header."""
    origin = request.headers.get("Origin", "").lower()
    if not settings.admin_panel_origin or origin != settings.admin_panel_origin:
        raise ForbiddenError("The request does not come from the panel", code=ErrorCode.INVALID_ORIGIN)


async def _open_session(
    request: Request, sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> tuple[OperatorSession, Operator]:
    token = request.cookies.get(session_cookie_name(settings))
    if not token:
        raise UnauthorizedError()
    async with sessions() as session:
        found = await find_session(
            session, token, background=request.headers.get("X-Background-Request") == "1"
        )
    if found is None:
        raise UnauthorizedError("The session is not valid")
    if request.method not in SAFE_METHODS:
        check_origin(request, settings)
    return found


async def get_operator(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    sessions: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    settings: Settings = Depends(get_settings),
) -> OperatorPrincipal:
    """Read again in every request, so that a disabled operator or a new role has effect at once."""
    if credentials is not None:
        return dev_principal(settings, credentials.credentials)
    row, operator = await _open_session(request, sessions, settings)
    if row.stage != SessionStage.ACTIVE:
        raise ForbiddenError(
            "The account has to be set up first", code=ErrorCode.SETUP_REQUIRED
        )
    return OperatorPrincipal(
        subject=operator.email, role=operator.role, operator_id=operator.id, session_id=row.id
    )


async def get_account(
    request: Request,
    sessions: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    settings: Settings = Depends(get_settings),
) -> tuple[OperatorSession, Operator]:
    """For /auth: the session of the cookie, also while the account is being set up."""
    row, operator = await _open_session(request, sessions, settings)
    if request.method not in SAFE_METHODS:
        entry = ActivityEntry(
            action=operation_name(request.scope["route"]),
            correlation_id=request.state.correlation_id,
            actor=operator.email,
        )
        await start_activity(request, sessions, entry)
    return row, operator


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _describe(request: Request, action: str) -> ActivityEntry:
    """The path is read before it is validated, so anything unexpected is left out."""
    values = request.path_params
    entry = ActivityEntry(
        action=action,
        correlation_id=request.state.correlation_id,
        tenant_id=_uuid(values.get("tenant_id")),
    )
    if values.get("channel") in {channel.value for channel in Channel}:
        entry.aim_at(ActivityTarget.CHANNEL, str(values["channel"]))
    for name, kind in (("user_id", ActivityTarget.PANEL_USER), ("operator_id", ActivityTarget.OPERATOR)):
        if identifier := _uuid(values.get(name)):
            entry.aim_at(kind, str(identifier))
    return entry


async def start_activity(
    request: Request, sessions: async_sessionmaker[AsyncSession], entry: ActivityEntry
) -> None:
    """`OperatorResponseMiddleware` completes it."""
    try:
        await begin_activity(sessions, entry)
    except Exception as exc:  # noqa: BLE001
        logger.exception("operator_activity_not_stored", action=entry.action)
        raise ServiceUnavailableError("The activity could not be recorded") from exc
    request.state.activity = entry
    request.state.activity_sessions = sessions


async def authorize_operator(
    request: Request,
    operator: OperatorPrincipal = Depends(get_operator),
    sessions: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
) -> None:
    """Permission and activity of every /admin route. `main` applies it to all their routers."""
    if request.method in SAFE_METHODS:
        return
    action = operation_name(request.scope["route"])
    entry = _describe(request, action)
    entry.actor = operator.subject
    await start_activity(request, sessions, entry)
    if operator.role != OperatorRole.ADMIN and action not in OPEN_TO_READERS:
        raise ForbiddenError()


async def get_activity(
    request: Request, _authorized: None = Depends(authorize_operator)
) -> ActivityEntry:
    """For the endpoints that know more about the action than its path."""
    return request.state.activity


async def get_stack(settings: Settings = Depends(get_settings)) -> Any:
    return build_integration_stack(settings)


async def get_novu(settings: Settings = Depends(get_settings)) -> Any:
    return build_novu_adapter(settings)


async def get_inbox_sessions(
    settings: Settings = Depends(get_settings),
) -> AsyncIterator[InboxSessions]:
    sessions = InboxSessions.from_url(settings.redis_url)
    try:
        yield sessions
    finally:
        await sessions.aclose()


__all__ = [
    "authorize_operator",
    "check_origin",
    "get_account",
    "get_activity",
    "get_inbox_sessions",
    "get_novu",
    "get_operator",
    "get_session",
    "get_session_factory",
    "get_stack",
    "session_cookie_name",
    "start_activity",
]
