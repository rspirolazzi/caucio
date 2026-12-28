from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from admin_api.api.activity import operation_name
from admin_api.api.deps import (
    check_origin,
    get_account,
    get_session,
    get_session_factory,
    session_cookie_name,
    start_activity,
)
from admin_api.core.config import Settings, get_settings
from admin_api.domain.activity import ActivityTarget
from admin_api.domain.operators import Operator, OperatorSession
from admin_api.schemas.operators import (
    LoginRequest,
    MfaConfirmRequest,
    MfaConfirmResponse,
    MfaSetupResponse,
    PasswordSetupRequest,
    SessionResponse,
)
from admin_api.services.activity import ActivityEntry
from admin_api.services.operators import accounts
from admin_api.services.operators.sessions import revoke_session

router = APIRouter(prefix="/auth", tags=["Operator access"])


def _set_cookie(response: Response, settings: Settings, token: str) -> None:
    # Without a duration: the server decides when it ends, and the browser forgets it on closing.
    response.set_cookie(
        session_cookie_name(settings),
        token,
        path="/",
        httponly=True,
        samesite="strict",
        secure=settings.admin_panel_uses_https,
    )


@router.post("/login", response_model=SessionResponse)
async def login_endpoint(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    sessions: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    settings: Settings = Depends(get_settings),
) -> SessionResponse:
    check_origin(request, settings)
    operator = await accounts.find_operator(session, body.email)
    await session.commit()
    entry = ActivityEntry(
        action=operation_name(request.scope["route"]), correlation_id=request.state.correlation_id
    )
    # An unknown email is not stored: it may be a password typed in the wrong field.
    if operator is not None:
        entry.actor = operator.email
        entry.aim_at(ActivityTarget.OPERATOR, str(operator.id))
    await start_activity(request, sessions, entry)
    token, row, operator = await accounts.log_in(
        session,
        operator,
        password=body.password,
        code=body.code,
        settings=settings,
        correlation_id=request.state.correlation_id,
    )
    _set_cookie(response, settings, token)
    return SessionResponse.of(row, operator)


@router.get("/session", response_model=SessionResponse)
async def get_session_endpoint(
    account: tuple[OperatorSession, Operator] = Depends(get_account),
) -> SessionResponse:
    return SessionResponse.of(*account)


@router.post("/logout", status_code=204)
async def logout_endpoint(
    response: Response,
    account: tuple[OperatorSession, Operator] = Depends(get_account),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> None:
    await revoke_session(session, account[0].id)
    await session.commit()
    response.delete_cookie(
        session_cookie_name(settings),
        path="/",
        httponly=True,
        samesite="strict",
        secure=settings.admin_panel_uses_https,
    )


@router.post("/setup/password", response_model=SessionResponse)
async def setup_password_endpoint(
    body: PasswordSetupRequest,
    account: tuple[OperatorSession, Operator] = Depends(get_account),
    session: AsyncSession = Depends(get_session),
) -> SessionResponse:
    row, operator = account
    operator = await accounts.change_temporary_password(session, row, operator, body.new_password)
    return SessionResponse.of(row, operator)


@router.post("/setup/mfa", response_model=MfaSetupResponse)
async def setup_mfa_endpoint(
    account: tuple[OperatorSession, Operator] = Depends(get_account),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MfaSetupResponse:
    secret, uri = await accounts.start_second_factor(session, *account, settings)
    return MfaSetupResponse(secret=secret, otpauth_uri=uri)


@router.post("/setup/mfa/confirm", response_model=MfaConfirmResponse)
async def confirm_mfa_endpoint(
    body: MfaConfirmRequest,
    response: Response,
    account: tuple[OperatorSession, Operator] = Depends(get_account),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MfaConfirmResponse:
    token, row, operator, codes = await accounts.confirm_second_factor(
        session, *account, body.code, settings
    )
    _set_cookie(response, settings, token)
    return MfaConfirmResponse(session=SessionResponse.of(row, operator), recovery_codes=codes)
