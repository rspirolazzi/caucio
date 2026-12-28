"""Create the first administrator, or recover an operator who lost their access.

They print a temporary password once: it cannot be read again. Inside the API container:

    python -m admin_api.scripts.operators create-admin --email <email>
    python -m admin_api.scripts.operators reset-access --email <email>
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from admin_api.core.config import get_settings
from admin_api.core.errors import AppError, ConflictError, ErrorCode, NotFoundError
from admin_api.db.session import new_engine_and_sessionmaker
from admin_api.domain.activity import ActivityOutcome, ActivityTarget
from admin_api.domain.operators import Operator, OperatorRole, OperatorStatus
from admin_api.services.activity import ActivityEntry, begin_activity, finish_activity
from admin_api.services.operators.accounts import create_operator, find_operator, reset_access

ACTOR = "server"
ACTIONS = {"create-admin": "createOperator", "reset-access": "resetOperatorAccess"}


async def _create_admin(session: AsyncSession, email: str) -> tuple[Operator, str]:
    active = await session.execute(
        select(Operator.id)
        .where(Operator.role == OperatorRole.ADMIN, Operator.status == OperatorStatus.ACTIVE)
        .limit(1)
    )
    if active.first() is not None:
        raise ConflictError(
            code=ErrorCode.OPERATOR_ALREADY_EXISTS,
            detail="There is an active administrator, who can create the other operators",
        )
    return await create_operator(session, email, OperatorRole.ADMIN)


async def _reset_access(session: AsyncSession, email: str) -> tuple[Operator, str]:
    operator = await find_operator(session, email)
    if operator is None or operator.status != OperatorStatus.ACTIVE:
        raise NotFoundError(
            code=ErrorCode.OPERATOR_NOT_FOUND, detail="There is no active operator with that email"
        )
    return operator, await reset_access(session, operator)


async def run(sessions: async_sessionmaker[AsyncSession], command: str, email: str) -> str:
    """The temporary password."""
    entry = ActivityEntry(action=ACTIONS[command], correlation_id=str(uuid.uuid4()), actor=ACTOR)
    await begin_activity(sessions, entry)
    outcome, error_code = ActivityOutcome.FAILED, ErrorCode.INTERNAL_ERROR
    try:
        async with sessions() as session:
            work = _create_admin if command == "create-admin" else _reset_access
            operator, password = await work(session, email)
            await session.commit()
        entry.aim_at(ActivityTarget.OPERATOR, str(operator.id))
        outcome, error_code = ActivityOutcome.SUCCEEDED, ""
        return password
    except AppError as exc:
        outcome, error_code = ActivityOutcome.REJECTED, exc.code
        raise
    finally:
        try:
            await finish_activity(sessions, entry, outcome=outcome, error_code=error_code or None)
        except Exception:  # noqa: BLE001
            # The password is already changed, so it has to be shown anyway.
            print("The result could not be recorded in the activity", file=sys.stderr)


async def _main(command: str, email: str) -> str:
    engine, sessions = new_engine_and_sessionmaker(get_settings())
    try:
        return await run(sessions, command, email)
    finally:
        await engine.dispose()


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m admin_api.scripts.operators")
    parser.add_argument("command", choices=ACTIONS)
    parser.add_argument("--email", required=True)
    options = parser.parse_args(arguments)
    try:
        email = TypeAdapter(EmailStr).validate_python(options.email.strip())
        password = asyncio.run(_main(options.command, email))
    except ValidationError:
        print("The email is not valid", file=sys.stderr)
        return 1
    except AppError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    print(f"Temporary password, valid for 7 days and shown only once: {password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
