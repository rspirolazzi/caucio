from __future__ import annotations

import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from admin_api.db.base import utcnow
from admin_api.domain.activity import ActivityOutcome, OperatorActivity
from admin_api.domain.operators import Operator, OperatorRole, OperatorStatus
from admin_api.services.operators import accounts, passwords
from tests.operator_helpers import PANEL, code_for, cookie_of, create_account, log_in


async def change(sessions, account, **values) -> None:
    async with sessions() as session:
        await session.execute(update(Operator).where(Operator.id == account.id).values(**values))
        await session.commit()


async def stored(sessions, account) -> Operator:
    async with sessions() as session:
        return await session.get(Operator, account.id)


async def activity(sessions) -> list[OperatorActivity]:
    async with sessions() as session:
        rows = await session.execute(select(OperatorActivity).order_by(OperatorActivity.occurred_at))
        return list(rows.scalars())


def wrong(secret: str) -> str:
    valid = {code_for(secret, period) for period in range(-2, 4)}
    return next(code for code in ("000000", "111111", "222222", "333333", "444444", "555555",
                                  "666666") if code not in valid)


def rejected(response) -> dict:
    assert response.status_code == 401, response.text
    assert "Set-Cookie" not in response.headers
    return response.json()


async def test_log_in_and_out(client, session_factory) -> None:
    account = await create_account(session_factory, role=OperatorRole.READ)
    response = await log_in(client, account, code_for(account.secret))
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["stage"], body["pending"]) == ("active", [])
    assert body["operator"] == {"id": str(account.id), "email": account.email, "role": "read"}
    cookie = response.headers["Set-Cookie"]
    assert cookie.startswith("__Host-caucio_admin_session=")
    for part in ("HttpOnly", "Path=/", "SameSite=strict", "Secure"):
        assert part in cookie
    assert "Max-Age" not in cookie and response.headers["Cache-Control"] == "no-store"
    assert (await stored(session_factory, account)).last_login_at is not None

    headers = cookie_of(response)
    client.cookies.clear()
    assert (await client.get("/auth/session", headers=headers)).json() == body
    missing = f"/admin/tenants/{uuid.uuid4()}"
    assert (await client.get(missing, headers=headers)).status_code == 404
    assert (await client.post("/auth/logout", headers={**headers, "Origin": "https://x.example"})
            ).status_code == 403
    closed = await client.post("/auth/logout", headers=headers)
    assert closed.status_code == 204 and "Max-Age=0" in closed.headers["Set-Cookie"]
    for url in ("/auth/session", missing):
        assert (await client.get(url, headers=headers)).json()["code"] == "UNAUTHORIZED"
    entries = await activity(session_factory)
    assert [(entry.action, entry.actor, entry.outcome) for entry in entries] == [
        ("login", account.email, ActivityOutcome.SUCCEEDED),
        ("logout", account.email, ActivityOutcome.SUCCEEDED),
    ]


async def test_every_rejection_is_the_same(client, session_factory) -> None:
    account = await create_account(session_factory)
    disabled = await create_account(session_factory)
    await change(session_factory, disabled, status=OperatorStatus.DISABLED)
    locked = await create_account(session_factory)
    await change(session_factory, locked, locked_until=utcnow() + timedelta(minutes=1))
    expired = await create_account(session_factory, configured=False)
    await change(session_factory, expired, password_expires_at=utcnow() - timedelta(seconds=1))
    unknown = SimpleNamespace(email="nobody@example.com", password=account.password)
    good = code_for(account.secret)
    responses = [
        await log_in(client, account, good, password="not the password"),
        await log_in(client, account, wrong(account.secret)),
        await log_in(client, account),
        await log_in(client, account, "aaaa-bbbb-cccc-dddd"),
        await log_in(client, disabled, code_for(disabled.secret)),
        await log_in(client, locked, code_for(locked.secret)),
        await log_in(client, expired),
        await log_in(client, unknown, good),
        await log_in(client, unknown, good, email="a\x00b"),
    ]
    bodies = [rejected(response) for response in responses]
    assert bodies[0]["code"] == "INVALID_CREDENTIALS"
    assert all(body == bodies[0] for body in bodies)
    # Only the accounts that can be used count failures.
    assert [
        (await stored(session_factory, one)).failed_attempts
        for one in (account, disabled, locked, expired)
    ] == [4, 0, 0, 1]


async def test_every_rejection_calculates_one_password(
    client, session_factory, monkeypatch
) -> None:
    """The time is the one of `scrypt`, so an unknown account cannot be told apart."""
    calculated = []
    original = passwords._verify
    monkeypatch.setattr(
        passwords, "_verify", lambda *args: calculated.append(args[1]) or original(*args)
    )
    account = await create_account(session_factory)
    locked = await create_account(session_factory)
    await change(session_factory, locked, locked_until=utcnow() + timedelta(minutes=1))
    for who in (account, locked, SimpleNamespace(email="nobody@example.com", password="x")):
        rejected(await log_in(client, who, password="x"))
    assert len(calculated) == 3
    assert {tuple(value.split("$")[:4]) for value in calculated} == {("scrypt", "65536", "8", "2")}


async def test_the_fifth_failure_locks_for_fifteen_minutes(client, session_factory) -> None:
    account = await create_account(session_factory)
    # A correct one starts the count again.
    for _ in range(4):
        rejected(await log_in(client, account, password="x"))
    assert (await log_in(client, account, code_for(account.secret, -1))).status_code == 200
    # Passwords and codes count together.
    for _ in range(3):
        rejected(await log_in(client, account, password="x"))
    for _ in range(2):
        rejected(await log_in(client, account, wrong(account.secret)))
    row = await stored(session_factory, account)
    remaining = accounts.as_utc(row.locked_until) - utcnow()
    assert timedelta(minutes=14) < remaining <= timedelta(minutes=15)
    rejected(await log_in(client, account, code_for(account.secret)))
    assert (await stored(session_factory, account)).failed_attempts == 0
    entries = await activity(session_factory)
    [lock] = [entry for entry in entries if entry.action == "lockAccount"]
    assert (lock.actor, lock.target_id) == (account.email, str(account.id))

    await change(session_factory, account, locked_until=utcnow() - timedelta(seconds=1))
    # Nothing was evaluated while it was locked: the code is still good.
    assert (await log_in(client, account, code_for(account.secret))).status_code == 200


async def test_codes_work_once(client, session_factory) -> None:
    account = await create_account(session_factory)
    code = code_for(account.secret)
    assert (await log_in(client, account, f"{code[:3]} {code[3:]}")).status_code == 200
    rejected(await log_in(client, account, code))
    # A wrong password does not spend it.
    recovery = account.codes[0]
    rejected(await log_in(client, account, recovery, password="x"))
    assert (await log_in(client, account, recovery.upper())).status_code == 200
    rejected(await log_in(client, account, recovery))
    other = await create_account(session_factory)
    rejected(await log_in(client, other, account.codes[1]))


async def test_an_unknown_email_is_not_stored(client, session_factory) -> None:
    typed = "my-password-in-the-wrong-field"
    who = SimpleNamespace(email=typed, password=typed)
    rejected(await log_in(client, who, typed[:32]))
    [entry] = await activity(session_factory)
    assert (entry.actor, entry.action, entry.outcome, entry.error_code) == (
        None, "login", ActivityOutcome.REJECTED, "INVALID_CREDENTIALS",
    )
    assert typed not in repr(vars(entry))


async def test_the_email_ignores_case_and_spaces(client, session_factory) -> None:
    account = await create_account(session_factory)
    response = await log_in(
        client, account, code_for(account.secret), email=f" {account.email.upper()} "
    )
    assert response.status_code == 200


@pytest.mark.parametrize("origin", [None, "null", "https://evil.example.com"])
async def test_another_site_cannot_log_in(client, session_factory, origin) -> None:
    account = await create_account(session_factory)
    response = await client.post(
        "/auth/login",
        json={"email": account.email, "password": account.password},
        headers={"Origin": origin} if origin else {},
    )
    assert (response.status_code, response.json()["code"]) == (403, "INVALID_ORIGIN")
    assert response.headers["Cache-Control"] == "no-store" and PANEL != origin


async def test_a_lost_encryption_key_does_not_reveal_the_password(
    client, session_factory
) -> None:
    account = await create_account(session_factory)
    await change(session_factory, account, mfa_secret="not encrypted with this key")
    body = rejected(await log_in(client, account, code_for(account.secret)))
    assert body["code"] == "INVALID_CREDENTIALS"
    assert (await log_in(client, account, account.codes[0])).status_code == 200
