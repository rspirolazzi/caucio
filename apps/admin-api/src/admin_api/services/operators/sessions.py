from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.db.base import utcnow
from admin_api.domain.operators import Operator, OperatorSession, OperatorStatus, SessionStage

IDLE_TIMEOUT = timedelta(minutes=30)
LIFETIMES = {SessionStage.ACTIVE: timedelta(hours=12), SessionStage.SETUP: timedelta(minutes=15)}
# A write for each request would be a waste.
TOUCH_INTERVAL = timedelta(minutes=1)
KEEP_EXPIRED = timedelta(days=30)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def create_session(
    session: AsyncSession, operator_id: uuid.UUID, stage: SessionStage
) -> tuple[str, OperatorSession]:
    """The caller commits. The token goes only in the cookie."""
    now = utcnow()
    await session.execute(
        delete(OperatorSession).where(OperatorSession.expires_at < now - KEEP_EXPIRED)
    )
    token = secrets.token_urlsafe(32)
    row = OperatorSession(
        operator_id=operator_id,
        token_hash=_token_hash(token),
        stage=stage,
        created_at=now,
        last_activity_at=now,
        expires_at=now + LIFETIMES[stage],
    )
    session.add(row)
    await session.flush()
    return token, row


async def find_session(
    session: AsyncSession, token: str, *, background: bool = False
) -> tuple[OperatorSession, Operator] | None:
    """The valid session of a cookie, with its operator as it is now.

    `background` is for the requests that a page repeats by itself: they do not keep it open.
    """
    found = (
        await session.execute(
            select(OperatorSession, Operator)
            .join(Operator, Operator.id == OperatorSession.operator_id)
            .where(OperatorSession.token_hash == _token_hash(token))
        )
    ).one_or_none()
    if found is None:
        return None
    row, operator = found
    now = utcnow()
    idle = now - as_utc(row.last_activity_at)
    if (
        row.revoked_at is not None
        or as_utc(row.expires_at) <= now
        or idle >= IDLE_TIMEOUT
        or operator.status != OperatorStatus.ACTIVE
    ):
        return None
    if not background and idle >= TOUCH_INTERVAL:
        row.last_activity_at = now
        await session.commit()
    return row, operator


async def revoke_session(session: AsyncSession, session_id: uuid.UUID) -> None:
    await session.execute(
        update(OperatorSession)
        .where(OperatorSession.id == session_id, OperatorSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


async def revoke_operator_sessions(session: AsyncSession, operator_id: uuid.UUID) -> None:
    await session.execute(
        update(OperatorSession)
        .where(OperatorSession.operator_id == operator_id, OperatorSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
