from __future__ import annotations

import time
import uuid
from types import SimpleNamespace
from typing import Any

from admin_api.api.deps import session_cookie_name
from admin_api.core.config import get_settings
from admin_api.db.base import utcnow
from admin_api.domain.operators import Operator, OperatorRole, SessionStage
from admin_api.services.operators import accounts, totp
from admin_api.services.operators.sessions import create_session

PANEL = "https://panel.example.com"


async def open_session(
    sessions: Any,
    *,
    role: OperatorRole = OperatorRole.ADMIN,
    stage: SessionStage = SessionStage.ACTIVE,
) -> tuple[uuid.UUID, dict[str, str]]:
    """An operator with an open session, and the headers its browser sends."""
    async with sessions() as session:
        operator = Operator(
            email=f"{uuid.uuid4().hex[:8]}@example.com", role=role, password_hash="unused"
        )
        session.add(operator)
        await session.flush()
        token, _ = await create_session(session, operator.id, stage)
        await session.commit()
    name = session_cookie_name(get_settings())
    return operator.id, {"Cookie": f"{name}={token}", "Origin": PANEL}


async def create_account(
    sessions: Any, *, role: OperatorRole = OperatorRole.ADMIN, configured: bool = True
) -> SimpleNamespace:
    """An account as its operator knows it. Without `configured`, it has a temporary password."""
    email = f"{uuid.uuid4().hex[:8]}@example.com"
    async with sessions() as session:
        operator, password = await accounts.create_operator(session, email, role)
        account = SimpleNamespace(id=operator.id, email=email, password=password, secret=None)
        if configured:
            account.secret = totp.generate_secret()
            account.codes = totp.generate_recovery_codes()
            operator.must_change_password, operator.password_expires_at = False, None
            operator.mfa_secret = totp.encrypt_secret(account.secret, get_settings())
            operator.mfa_confirmed_at = utcnow()
            await accounts._replace_recovery_codes(session, operator, account.codes)
        await session.commit()
    return account


def code_for(secret: str, periods: int = 0) -> str:
    return totp.code_at(secret, int(time.time() // totp.PERIOD_SECONDS) + periods)


async def log_in(client: Any, account: Any, code: str | None = None, **changes: Any) -> Any:
    body = {"email": account.email, "password": account.password, **changes}
    if code is not None:
        body["code"] = code
    return await client.post("/auth/login", json=body, headers={"Origin": PANEL})


def cookie_of(response: Any) -> dict[str, str]:
    """The headers of the browser that received this answer."""
    return {"Cookie": response.headers["Set-Cookie"].split(";")[0], "Origin": PANEL}
