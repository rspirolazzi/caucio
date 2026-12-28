from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.core.errors import AppError, UnauthorizedError
from admin_api.domain.activity import ActivityOutcome, OperatorActivity
from admin_api.domain.operators import Operator, OperatorRecoveryCode, OperatorRole, OperatorStatus
from admin_api.scripts import operators as script
from admin_api.services.operators import accounts
from tests.operator_helpers import (
    code_for,
    cookie_of,
    create_account,
    log_in,
)
from tests.platform_db import alembic, platform_url

pytestmark = pytest.mark.integration


@pytest.fixture
async def sessions(postgres_container):
    alembic(postgres_container, "upgrade", "head")
    engine = create_async_engine(platform_url(postgres_container))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def panel(client, sessions):
    from admin_api.api.deps import get_session, get_session_factory
    from admin_api.main import app

    async def session():
        async with sessions() as opened:
            yield opened

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_session_factory] = lambda: sessions
    return client


async def entries(sessions) -> list[tuple]:
    async with sessions() as session:
        rows = await session.execute(select(OperatorActivity).order_by(OperatorActivity.occurred_at))
        return [
            (row.actor, row.action, row.outcome, row.error_code, row.target_id)
            for row in rows.scalars()
        ]


async def test_create_admin(sessions) -> None:
    password = await script.run(sessions, "create-admin", "Ana@Example.com")
    async with sessions() as session:
        operator = (await session.execute(select(Operator))).scalar_one()
    assert (operator.email, operator.role) == ("ana@example.com", OperatorRole.ADMIN)
    assert operator.must_change_password and operator.mfa_confirmed_at is None
    assert (operator.password_expires_at - operator.created_at).days in (6, 7)
    assert password not in operator.password_hash and len(password) == 16
    with pytest.raises(AppError) as error:
        await script.run(sessions, "create-admin", "other@example.com")
    assert error.value.code == "OPERATOR_ALREADY_EXISTS"
    assert await entries(sessions) == [
        ("server", "createOperator", ActivityOutcome.SUCCEEDED, None, str(operator.id)),
        ("server", "createOperator", ActivityOutcome.REJECTED, "OPERATOR_ALREADY_EXISTS", None),
    ]


async def test_reset_access_recovers_the_only_administrator(panel, sessions) -> None:
    account = await create_account(sessions)
    headers = cookie_of(await log_in(panel, account, code_for(account.secret)))
    panel.cookies.clear()
    for _ in range(5):
        assert (await log_in(panel, account, password="x")).status_code == 401
    previous = account.password
    account.password = await script.run(sessions, "reset-access", account.email)
    assert (await panel.get("/auth/session", headers=headers)).status_code == 401
    assert (await log_in(panel, account, password=previous)).status_code == 401
    # Not locked, and both steps of the setup are pending again.
    response = await log_in(panel, account)
    assert response.json()["pending"] == ["password", "mfa"]
    async with sessions() as session:
        assert (await session.execute(select(OperatorRecoveryCode))).all() == []
        operator = await session.get(Operator, account.id)
        operator.status = OperatorStatus.DISABLED
        await session.commit()
    for email in (account.email, "nobody@example.com"):
        with pytest.raises(AppError) as error:
            await script.run(sessions, "reset-access", email)
        assert error.value.code == "OPERATOR_NOT_FOUND"
    resets = [entry for entry in await entries(sessions) if entry[1] == "resetOperatorAccess"]
    assert [entry[:4] for entry in resets] == [
        ("server", "resetOperatorAccess", ActivityOutcome.SUCCEEDED, None),
        ("server", "resetOperatorAccess", ActivityOutcome.REJECTED, "OPERATOR_NOT_FOUND"),
        ("server", "resetOperatorAccess", ActivityOutcome.REJECTED, "OPERATOR_NOT_FOUND"),
    ]


def test_the_command_shows_the_password_once(monkeypatch, capsys) -> None:
    async def fake(_command, email):
        if email.startswith("nobody"):
            raise UnauthorizedError()
        return "temporary"

    monkeypatch.setattr(script, "_main", fake)
    assert script.main(["create-admin", "--email", "ana@example.com"]) == 0
    assert capsys.readouterr().out.count("temporary") == 1
    assert script.main(["create-admin", "--email", "not an email"]) == 1
    assert script.main(["reset-access", "--email", "nobody@example.com"]) == 1
    assert "UNAUTHORIZED" in capsys.readouterr().err


async def test_simultaneous_attempts(sessions, settings) -> None:
    """They cannot go over the limit of failures nor use the same code twice."""

    async def attempt(account, password: str, code: str | None) -> bool:
        async with sessions() as session:
            operator = await accounts.find_operator(session, account.email)
            try:
                await accounts.log_in(
                    session, operator, password=password, code=code,
                    settings=settings, correlation_id="test",
                )
            except UnauthorizedError:
                return False
            return True

    account = await create_account(sessions)
    for code in (code_for(account.secret), account.codes[0]):
        results = await asyncio.gather(
            *(attempt(account, account.password, code) for _ in range(3))
        )
        assert sorted(results) == [False, False, True]
        async with sessions() as session:
            (await session.get(Operator, account.id)).failed_attempts = 0
            await session.commit()
    await asyncio.gather(*(attempt(account, "x", None) for _ in range(8)))
    assert not await attempt(account, account.password, account.codes[1])
    locks = [entry for entry in await entries(sessions) if entry[1] == "lockAccount"]
    assert len(locks) == 1
