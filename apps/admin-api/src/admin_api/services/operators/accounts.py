from __future__ import annotations

import re
import uuid
from datetime import timedelta

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import Settings
from admin_api.core.errors import (
    AppError,
    ConflictError,
    ErrorCode,
    NotFoundError,
    ServiceUnavailableError,
    UnauthorizedError,
)
from admin_api.core.logging import get_logger
from admin_api.core.metrics import OPERATOR_LOCKS, OPERATOR_LOGINS
from admin_api.db.base import utcnow
from admin_api.domain.activity import ActivityOutcome, ActivityTarget, OperatorActivity
from admin_api.domain.operators import (
    Operator,
    OperatorRecoveryCode,
    OperatorRole,
    OperatorSession,
    OperatorStatus,
    SessionStage,
)
from admin_api.services.operators import totp
from admin_api.services.operators.passwords import (
    UNKNOWN_ACCOUNT_HASH,
    generate_temporary_password,
    hash_password,
    verify_password,
)
from admin_api.services.operators.sessions import (
    as_utc,
    create_session,
    revoke_operator_sessions,
)

logger = get_logger(__name__)

MAX_FAILED_ATTEMPTS = 5
LOCK_DURATION = timedelta(minutes=15)
TEMPORARY_PASSWORD_LIFETIME = timedelta(days=7)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def pending_steps(operator: Operator) -> list[str]:
    steps = {"password": operator.must_change_password, "mfa": operator.mfa_confirmed_at is None}
    return [step for step, pending in steps.items() if pending]


async def find_operator(session: AsyncSession, email: str) -> Operator | None:
    if "\x00" in email:  # PostgreSQL fails with it.
        return None
    return (
        await session.execute(select(Operator).where(Operator.email == normalize_email(email)))
    ).scalar_one_or_none()


async def _lock(session: AsyncSession, operator: Operator) -> Operator:
    """The current row, held until the caller commits."""
    return (
        await session.execute(
            select(Operator)
            .where(Operator.id == operator.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


def _accepts_attempts(operator: Operator) -> bool:
    return operator.status == OperatorStatus.ACTIVE and (
        operator.locked_until is None or as_utc(operator.locked_until) <= utcnow()
    )


async def _use_code(
    session: AsyncSession, operator: Operator, code: str, settings: Settings
) -> bool:
    code = re.sub(r"\s", "", code)
    if re.fullmatch(r"[0-9]{6}", code):
        try:
            secret = totp.decrypt_secret(operator.mfa_secret or "", settings)
        except ServiceUnavailableError:
            # A different answer would tell that the password was right.
            logger.error("operator_second_factor_not_decrypted", operator_id=str(operator.id))
            return False
        step = totp.matching_step(secret, code, last_step=operator.mfa_last_step)
        if step is not None:
            operator.mfa_last_step = step
        return step is not None
    used = await session.execute(
        update(OperatorRecoveryCode)
        .where(
            OperatorRecoveryCode.operator_id == operator.id,
            OperatorRecoveryCode.code_hash == totp.hash_recovery_code(code),
            OperatorRecoveryCode.used_at.is_(None),
        )
        .values(used_at=utcnow())
        .returning(OperatorRecoveryCode.id)
    )
    return used.scalar_one_or_none() is not None


async def _is_valid(
    session: AsyncSession, operator: Operator, code: str | None, settings: Settings
) -> bool:
    """What is left to check once the password is right."""
    if operator.must_change_password and (
        operator.password_expires_at is None or as_utc(operator.password_expires_at) <= utcnow()
    ):
        return False
    if operator.mfa_confirmed_at is None:
        return True
    return bool(code) and await _use_code(session, operator, code or "", settings)


def _count_failure(session: AsyncSession, operator: Operator, correlation_id: str) -> None:
    operator.failed_attempts += 1
    if operator.failed_attempts < MAX_FAILED_ATTEMPTS:
        return
    operator.failed_attempts = 0
    operator.locked_until = utcnow() + LOCK_DURATION
    OPERATOR_LOCKS.inc()
    session.add(
        OperatorActivity(
            actor=operator.email,
            action="lockAccount",
            target_type=ActivityTarget.OPERATOR,
            target_id=str(operator.id),
            outcome=ActivityOutcome.SUCCEEDED,
            correlation_id=correlation_id,
        )
    )


def _rejection() -> UnauthorizedError:
    OPERATOR_LOGINS.labels(outcome="rejected").inc()
    return UnauthorizedError("The credentials are not valid", code=ErrorCode.INVALID_CREDENTIALS)


async def log_in(
    session: AsyncSession,
    operator: Operator | None,
    *,
    password: str,
    code: str | None,
    settings: Settings,
    correlation_id: str,
) -> tuple[str, OperatorSession, Operator]:
    """Every rejection is the same and takes about the same time, whatever the reason."""
    # Without a connection to the database during the calculation, which can wait for others.
    await session.commit()
    if operator is None or not _accepts_attempts(operator):
        await verify_password(password, UNKNOWN_ACCOUNT_HASH)
        raise _rejection()
    verified_hash = operator.password_hash
    password_matches = await verify_password(password, verified_hash)

    # One at a time from here: simultaneous attempts cannot exceed the limit or share a code.
    operator = await _lock(session, operator)
    if not _accepts_attempts(operator) or operator.password_hash != verified_hash:
        await session.rollback()
        raise _rejection()
    if not password_matches or not await _is_valid(session, operator, code, settings):
        _count_failure(session, operator, correlation_id)
        await session.commit()
        raise _rejection()

    operator.failed_attempts, operator.locked_until = 0, None
    stage = SessionStage.SETUP if pending_steps(operator) else SessionStage.ACTIVE
    if stage == SessionStage.ACTIVE:
        operator.last_login_at = utcnow()
    token, row = await create_session(session, operator.id, stage)
    await session.commit()
    OPERATOR_LOGINS.labels(outcome="succeeded" if stage == SessionStage.ACTIVE else "setup").inc()
    return token, row, operator


def _setup_not_pending() -> ConflictError:
    return ConflictError(
        code=ErrorCode.SETUP_NOT_PENDING, detail="The account does not have this step pending"
    )


async def change_temporary_password(
    session: AsyncSession, row: OperatorSession, operator: Operator, new_password: str
) -> Operator:
    if row.stage != SessionStage.SETUP or not operator.must_change_password:
        raise _setup_not_pending()
    if normalize_email(new_password) == operator.email or await verify_password(
        new_password, operator.password_hash
    ):
        raise AppError(
            status_code=422,
            code=ErrorCode.WEAK_PASSWORD,
            detail="The password must differ from the temporary one and from the email",
        )
    new_hash = await hash_password(new_password)
    previous_hash = operator.password_hash
    operator = await _lock(session, operator)
    if operator.password_hash != previous_hash:
        await session.rollback()
        raise _setup_not_pending()
    operator.password_hash = new_hash
    operator.must_change_password = False
    operator.password_expires_at = None
    # Whoever else used the temporary password could still enroll their own second factor.
    await session.execute(
        update(OperatorSession)
        .where(
            OperatorSession.operator_id == operator.id,
            OperatorSession.id != row.id,
            OperatorSession.revoked_at.is_(None),
        )
        .values(revoked_at=utcnow())
    )
    await session.commit()
    return operator


async def _lock_for_second_factor(
    session: AsyncSession, row: OperatorSession, operator: Operator
) -> Operator:
    if row.stage != SessionStage.SETUP:
        raise _setup_not_pending()
    operator = await _lock(session, operator)
    # A reset or another session may have closed this one in the meantime.
    current = await session.get(OperatorSession, row.id)
    if current is None or current.revoked_at is not None:
        await session.rollback()
        raise UnauthorizedError("The session is not valid")
    if operator.must_change_password:
        await session.rollback()
        raise ConflictError(
            code=ErrorCode.PASSWORD_CHANGE_REQUIRED,
            detail="The temporary password has to be changed first",
        )
    if operator.mfa_confirmed_at is not None:
        await session.rollback()
        raise _setup_not_pending()
    return operator


async def start_second_factor(
    session: AsyncSession, row: OperatorSession, operator: Operator, settings: Settings
) -> tuple[str, str]:
    """The secret and its address. Repeating it replaces the secret."""
    operator = await _lock_for_second_factor(session, row, operator)
    secret = totp.generate_secret()
    operator.mfa_secret = totp.encrypt_secret(secret, settings)
    operator.mfa_last_step = None
    await session.commit()
    return secret, totp.provisioning_uri(secret, operator.email)


async def confirm_second_factor(
    session: AsyncSession, row: OperatorSession, operator: Operator, code: str, settings: Settings
) -> tuple[str, OperatorSession, Operator, list[str]]:
    """Open the active session, which replaces the one of the setup."""
    operator = await _lock_for_second_factor(session, row, operator)
    step = None
    if operator.mfa_secret is not None:
        secret = totp.decrypt_secret(operator.mfa_secret, settings)
        step = totp.matching_step(secret, code, last_step=None)
    if step is None:
        await session.rollback()
        raise AppError(
            status_code=422, code=ErrorCode.INVALID_CODE, detail="The code is not correct"
        )
    now = utcnow()
    operator.mfa_confirmed_at = operator.last_login_at = now
    operator.mfa_last_step = step
    codes = totp.generate_recovery_codes()
    await _replace_recovery_codes(session, operator, codes)
    await revoke_operator_sessions(session, operator.id)
    token, active = await create_session(session, operator.id, SessionStage.ACTIVE)
    await session.commit()
    return token, active, operator, codes


async def _replace_recovery_codes(
    session: AsyncSession, operator: Operator, codes: list[str]
) -> None:
    await session.execute(
        delete(OperatorRecoveryCode).where(OperatorRecoveryCode.operator_id == operator.id)
    )
    session.add_all(
        OperatorRecoveryCode(operator_id=operator.id, code_hash=totp.hash_recovery_code(code))
        for code in codes
    )


async def _new_temporary_password() -> tuple[str, str]:
    """The password and its hash, which takes long: it is made before locking anything."""
    password = generate_temporary_password()
    return password, await hash_password(password)


def _set_temporary_password(operator: Operator, password_hash: str) -> None:
    operator.password_hash = password_hash
    operator.must_change_password = True
    operator.password_expires_at = utcnow() + TEMPORARY_PASSWORD_LIFETIME


async def create_operator(
    session: AsyncSession, email: str, role: OperatorRole
) -> tuple[Operator, str]:
    """The caller commits. The temporary password is not stored anywhere."""
    already_exists = ConflictError(
        code=ErrorCode.OPERATOR_ALREADY_EXISTS, detail="There is an operator with that email"
    )
    password, password_hash = await _new_temporary_password()
    if await find_operator(session, email) is not None:
        raise already_exists
    operator = Operator(email=normalize_email(email), role=role)
    _set_temporary_password(operator, password_hash)
    session.add(operator)
    try:
        await session.flush()
    except IntegrityError as exc:
        # Somebody else created it at the same time.
        await session.rollback()
        raise already_exists from exc
    return operator, password


async def list_operators(session: AsyncSession) -> list[Operator]:
    return list((await session.execute(select(Operator).order_by(Operator.email))).scalars())


def _is_active_admin(operator: Operator) -> bool:
    return operator.role == OperatorRole.ADMIN and operator.status == OperatorStatus.ACTIVE


async def _lock_with_admins(
    session: AsyncSession, operator_id: uuid.UUID
) -> tuple[Operator, bool]:
    """The operator, and whether it is the only active administrator.

    The administrators stay locked until the caller commits, so that two changes at the same
    time do not leave the platform without any.
    """
    rows = await session.execute(
        select(Operator)
        .where(
            or_(
                Operator.id == operator_id,
                and_(Operator.role == OperatorRole.ADMIN, Operator.status == OperatorStatus.ACTIVE),
            )
        )
        # Always in the same order, so that two changes do not wait for each other.
        .order_by(Operator.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    locked = {operator.id: operator for operator in rows.scalars()}
    if operator_id not in locked:
        raise NotFoundError(code=ErrorCode.OPERATOR_NOT_FOUND, detail="The operator does not exist")
    admins = [operator.id for operator in locked.values() if _is_active_admin(operator)]
    return locked[operator_id], admins == [operator_id]


def _last_admin() -> ConflictError:
    return ConflictError(
        code=ErrorCode.LAST_ADMIN, detail="The platform needs at least one active administrator"
    )


async def update_operator(
    session: AsyncSession,
    operator_id: uuid.UUID,
    *,
    role: OperatorRole,
    status: OperatorStatus,
    expected_role: OperatorRole,
    expected_status: OperatorStatus,
) -> Operator:
    """The caller commits. Any change closes the sessions of the operator."""
    operator, is_last_admin = await _lock_with_admins(session, operator_id)
    if (operator.role, operator.status) != (expected_role, expected_status):
        raise ConflictError(
            code=ErrorCode.STALE_DATA, detail="The operator changed after it was read"
        )
    if (role, status) == (expected_role, expected_status):
        return operator
    if is_last_admin:
        raise _last_admin()
    operator.role, operator.status = role, status
    await revoke_operator_sessions(session, operator.id)
    return operator


async def reset_operator_access(
    session: AsyncSession, operator_id: uuid.UUID
) -> tuple[Operator, str]:
    """The caller commits. The only administrator recovers the access from the server."""
    password, password_hash = await _new_temporary_password()
    operator, is_last_admin = await _lock_with_admins(session, operator_id)
    if is_last_admin:
        raise _last_admin()
    await _start_again(session, operator, password_hash)
    return operator, password


async def reset_access(session: AsyncSession, operator: Operator) -> str:
    """For the server, which can also recover the only administrator. The caller commits."""
    password, password_hash = await _new_temporary_password()
    await _start_again(session, await _lock(session, operator), password_hash)
    return password


async def _start_again(session: AsyncSession, operator: Operator, password_hash: str) -> None:
    """New password, and the second factor has to be configured again."""
    _set_temporary_password(operator, password_hash)
    operator.mfa_secret = operator.mfa_confirmed_at = operator.mfa_last_step = None
    operator.failed_attempts, operator.locked_until = 0, None
    await _replace_recovery_codes(session, operator, [])
    await revoke_operator_sessions(session, operator.id)
