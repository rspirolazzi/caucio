"""Changes of the operators, as the panel asks for them."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from admin_api.db.base import utcnow
from admin_api.domain.activity import ActivityOutcome, OperatorActivity
from admin_api.domain.operators import Operator, OperatorRole
from admin_api.services.operators import accounts
from tests.operator_helpers import code_for, cookie_of, create_account, log_in, open_session


@pytest.fixture
async def admin(client, session_factory):
    """`admin(method, path, body)` calls the API as the only administrator."""
    operator_id, headers = await open_session(session_factory)

    async def call(method: str, path: str = "", body: dict | None = None):
        return await client.request(
            method, f"/admin/operators{path}", json=body, headers=headers
        )

    call.id, call.headers = operator_id, headers
    return call


def _error(response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


def _change(role: str, status: str, seen: tuple[str, str]) -> dict[str, str]:
    return {"role": role, "status": status, "expected_role": seen[0], "expected_status": seen[1]}


async def _session_is_open(client, headers) -> bool:
    return (await client.get("/auth/session", headers=headers)).status_code == 200


async def test_the_password_is_shown_once(admin, client, db_session, capsys) -> None:
    created = await admin("POST", body={"email": "Ana@Example.com", "role": "read"})
    assert created.status_code == 201, created.text
    assert created.headers["Cache-Control"] == "no-store"
    data = created.json()
    operator, first = data["operator"], data["temporary_password"]
    assert operator == {
        "id": operator["id"], "email": "ana@example.com", "role": "read", "status": "active",
        "setup_pending": True, "locked": False, "last_login_at": None,
        "created_at": operator["created_at"],
    }
    left = datetime.fromisoformat(data["expires_at"]) - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < left <= timedelta(days=7)

    account = type("Account", (), {"email": "ana@example.com", "password": first})
    entered = await log_in(client, account)
    assert (entered.status_code, entered.json()["stage"]) == (200, "setup")

    reset = await admin("POST", f"/{operator['id']}/reset-access")
    assert reset.status_code == 200, reset.text
    second = reset.json()["temporary_password"]
    assert second != first and len(second) == 16
    assert not await _session_is_open(client, cookie_of(entered))

    listed = await admin("GET")
    rows = list(
        (
            await db_session.execute(
                select(OperatorActivity)
                .where(OperatorActivity.target_id == operator["id"])
                .order_by(OperatorActivity.occurred_at)
            )
        ).scalars()
    )
    assert [(row.action, row.outcome) for row in rows] == [
        (action, ActivityOutcome.SUCCEEDED)
        for action in ("createOperator", "login", "resetOperatorAccess")
    ]
    kept = json.dumps([[str(vars(row)) for row in rows], listed.json()])
    output = capsys.readouterr()
    for password in (first, second):
        assert password not in kept + output.out + output.err
    assert "ana@example.com" not in output.out + output.err


async def test_one_account_for_each_email(admin, db_session, monkeypatch) -> None:
    body = {"email": "ana@example.com", "role": "read"}
    assert (await admin("POST", body=body)).status_code == 201
    repeated = {"email": "ANA@example.com", "role": "admin"}
    assert _error(await admin("POST", body=repeated)) == (409, "OPERATOR_ALREADY_EXISTS")

    async def not_there_yet(*_args) -> None:
        return None

    # The other one was created after looking for it.
    monkeypatch.setattr(accounts, "find_operator", not_there_yet)
    assert _error(await admin("POST", body=repeated)) == (409, "OPERATOR_ALREADY_EXISTS")
    monkeypatch.undo()
    [stored] = (await db_session.execute(
        select(Operator).where(Operator.email == "ana@example.com")
    )).scalars()
    assert stored.role == OperatorRole.READ


@pytest.mark.parametrize(
    "body",
    [
        {"email": "ana", "role": "read"},
        {"email": f"{'a' * 250}@example.com", "role": "read"},
        {"email": "ana@example.com", "role": "write"},
        {"email": "ana@example.com"},
        {"email": "ana@example.com", "role": "read", "password": "chosen-by-me"},
    ],
)
async def test_invalid_operators(admin, body) -> None:
    assert _error(await admin("POST", body=body)) == (422, "VALIDATION_ERROR")
    assert len((await admin("GET")).json()["items"]) == 1


async def test_a_change_closes_the_sessions(admin, client, session_factory) -> None:
    account = await create_account(session_factory, role=OperatorRole.READ)
    path = f"/{account.id}"
    seen = ("read", "active")
    entered = cookie_of(await log_in(client, account, code_for(account.secret)))
    assert (await admin("PATCH", path, _change(*seen, seen))).status_code == 200
    assert await _session_is_open(client, entered), "Nothing changed"

    # The codes of the next periods, because each one is used once.
    for number, change in enumerate((("admin", "active"), ("admin", "disabled"))):
        changed = await admin("PATCH", path, _change(*change, seen))
        assert changed.status_code == 200, changed.text
        assert (changed.json()["role"], changed.json()["status"]) == change
        assert not await _session_is_open(client, entered)
        again = await log_in(client, account, account.codes[number])
        assert again.status_code == (200 if change[1] == "active" else 401)
        if again.is_success:
            entered = cookie_of(again)
        seen = change

    assert (await admin("PATCH", path, _change("read", "active", seen))).status_code == 200
    # With the same password and the same second factor, but not with an old session.
    assert not await _session_is_open(client, entered)
    assert (await log_in(client, account, account.codes[2])).status_code == 200


async def test_after_a_reset_everything_is_configured_again(
    admin, client, session_factory
) -> None:
    account = await create_account(session_factory)
    entered = cookie_of(await log_in(client, account, account.codes[0]))
    for _ in range(5):
        await log_in(client, account, "000000")
    listed = {item["id"]: item for item in (await admin("GET")).json()["items"]}
    assert (listed[str(account.id)]["locked"], listed[str(account.id)]["setup_pending"]) == (
        True, False,
    )
    assert listed[str(account.id)]["last_login_at"] is not None

    reset = (await admin("POST", f"/{account.id}/reset-access")).json()
    assert (reset["operator"]["locked"], reset["operator"]["setup_pending"]) == (False, True)
    assert not await _session_is_open(client, entered)
    assert (await log_in(client, account, account.codes[1])).status_code == 401
    account.password = reset["temporary_password"]
    assert (await log_in(client, account)).json()["pending"] == ["password", "mfa"]


async def test_what_the_other_was_seeing(admin, session_factory) -> None:
    account = await create_account(session_factory, role=OperatorRole.READ)
    path = f"/{account.id}"
    for seen in (("admin", "active"), ("read", "disabled")):
        stale = await admin("PATCH", path, _change("admin", "disabled", seen))
        assert _error(stale) == (409, "STALE_DATA")
    assert _error(await admin("PATCH", path, {"role": "admin"})) == (422, "VALIDATION_ERROR")
    [item] = [i for i in (await admin("GET")).json()["items"] if i["id"] == str(account.id)]
    assert (item["role"], item["status"]) == ("read", "active")


async def test_the_last_administrator(admin, client, session_factory, db_session) -> None:
    await create_account(session_factory, role=OperatorRole.READ)
    disabled = await create_account(session_factory)
    seen = ("admin", "active")
    assert (
        await admin("PATCH", f"/{disabled.id}", _change("admin", "disabled", seen))
    ).status_code == 200

    own = f"/{admin.id}"
    for change in (("read", "active"), ("admin", "disabled"), ("read", "disabled")):
        assert _error(await admin("PATCH", own, _change(*change, seen))) == (409, "LAST_ADMIN")
    assert _error(await admin("POST", f"{own}/reset-access")) == (409, "LAST_ADMIN")
    assert (await admin("GET")).status_code == 200, "Its session is still open"

    back = await admin("PATCH", f"/{disabled.id}", _change(*seen, ("admin", "disabled")))
    assert back.status_code == 200
    # With another one it can leave, and its next action is already rejected.
    assert (await admin("PATCH", own, _change("read", "active", seen))).status_code == 200
    assert _error(await admin("GET")) == (401, "UNAUTHORIZED")


async def test_an_operator_that_does_not_exist(admin) -> None:
    path = f"/{uuid.uuid4()}"
    body = _change("read", "active", ("admin", "active"))
    assert _error(await admin("PATCH", path, body)) == (404, "OPERATOR_NOT_FOUND")
    assert _error(await admin("POST", f"{path}/reset-access")) == (404, "OPERATOR_NOT_FOUND")


async def test_who_only_reads_sees_the_list(client, session_factory) -> None:
    operator_id, headers = await open_session(session_factory, role=OperatorRole.READ)
    async with session_factory() as session:
        operator = await session.get(Operator, operator_id)
        operator.locked_until = utcnow() - timedelta(minutes=1)
        await session.commit()
    [item] = (await client.get("/admin/operators", headers=headers)).json()["items"]
    assert (item["id"], item["locked"]) == (str(operator_id), False)
    assert "password_hash" not in item and "mfa_secret" not in item
