from __future__ import annotations

import pytest
from sqlalchemy import select, update

from admin_api.domain.activity import OperatorActivity
from admin_api.domain.operators import Operator, OperatorRecoveryCode
from admin_api.services.operators import totp
from tests.operator_helpers import (
    code_for,
    cookie_of,
    create_account,
    log_in,
    open_session,
)

PASSWORD = "una frase larga y propia"


async def post(client, step: str, headers, **body):
    return await client.post(f"/auth/{step}", json=body or None, headers=headers)


async def test_the_whole_setup(client, session_factory) -> None:
    account = await create_account(session_factory, configured=False)
    response = await log_in(client, account)
    assert response.status_code == 200, response.text
    assert (response.json()["stage"], response.json()["pending"]) == ("setup", ["password", "mfa"])
    headers = cookie_of(response)
    client.cookies.clear()

    # In order: nothing else is available.
    for step, body in (("setup/mfa", {}), ("setup/mfa/confirm", {"code": "123456"})):
        response = await post(client, step, headers, **body)
        assert (response.status_code, response.json()["code"]) == (409, "PASSWORD_CHANGE_REQUIRED")
    response = await post(client, "setup/password", headers, new_password=PASSWORD)
    assert response.status_code == 200, response.text
    assert (response.json()["stage"], response.json()["pending"]) == ("setup", ["mfa"])
    response = await post(client, "setup/password", headers, new_password=PASSWORD + "2")
    assert (response.status_code, response.json()["code"]) == (409, "SETUP_NOT_PENDING")

    first = (await post(client, "setup/mfa", headers)).json()
    second = (await post(client, "setup/mfa", headers)).json()
    assert second["otpauth_uri"] == totp.provisioning_uri(second["secret"], account.email)
    response = await post(
        client, "setup/mfa/confirm", headers, code=code_for(first["secret"])
    )
    assert (response.status_code, response.json()["code"]) == (422, "INVALID_CODE")
    code = code_for(second["secret"])
    response = await post(client, "setup/mfa/confirm", headers, code=code)
    assert response.status_code == 200, response.text
    codes = response.json()["recovery_codes"]
    assert len(set(codes)) == 10
    assert (response.json()["session"]["stage"], response.json()["session"]["pending"]) == (
        "active", [],
    )

    # The cookie of the setup is no longer a session.
    active = cookie_of(response)
    client.cookies.clear()
    assert active["Cookie"] != headers["Cookie"]
    assert (await client.get("/auth/session", headers=headers)).status_code == 401
    assert (await client.get("/auth/session", headers=active)).json()["stage"] == "active"
    for step, body in (
        ("setup/password", {"new_password": PASSWORD}),
        ("setup/mfa", {}),
        ("setup/mfa/confirm", {"code": code}),
    ):
        response = await post(client, step, active, **body)
        assert (response.status_code, response.json()["code"]) == (409, "SETUP_NOT_PENDING")

    # From now on, with the new password and a code that was not used.
    assert (await log_in(client, account, codes[0])).status_code == 401
    account.password = PASSWORD
    assert (await log_in(client, account)).status_code == 401
    assert (await log_in(client, account, code)).status_code == 401
    assert (await log_in(client, account, codes[0])).status_code == 200

    async with session_factory() as session:
        entries = (await session.execute(select(OperatorActivity))).scalars().all()
        hashes = (await session.execute(select(OperatorRecoveryCode.code_hash))).scalars().all()
        operator = await session.get(Operator, account.id)
    assert {"login", "setupPassword", "setupMfa", "confirmMfa"} == {e.action for e in entries}
    kept = repr([vars(entry) for entry in entries]) + repr(vars(operator)) + repr(hashes)
    for secret in (PASSWORD, second["secret"], *codes):
        assert secret not in kept


async def test_passwords(client, session_factory) -> None:
    account = await create_account(session_factory, configured=False)
    headers = cookie_of(await log_in(client, account))
    client.cookies.clear()
    for password, code in (
        ("x" * 11, "VALIDATION_ERROR"),
        ("x" * 129, "VALIDATION_ERROR"),
        (account.password, "WEAK_PASSWORD"),
        (account.email.upper(), "WEAK_PASSWORD"),
    ):
        response = await post(client, "setup/password", headers, new_password=password)
        assert (response.status_code, response.json()["code"]) == (422, code)
        assert password not in response.text
    response = await post(client, "setup/password", headers, new_password="x" * 128)
    assert response.status_code == 200


async def test_changing_the_password_closes_the_other_sessions(client, session_factory) -> None:
    account = await create_account(session_factory, configured=False)
    mine = cookie_of(await log_in(client, account))
    other = cookie_of(await log_in(client, account))
    client.cookies.clear()
    assert (await post(client, "setup/password", mine, new_password=PASSWORD)).status_code == 200
    assert (await post(client, "setup/mfa", other)).status_code == 401
    assert (await post(client, "setup/mfa", mine)).status_code == 200


async def test_the_second_factor_is_pending_until_confirmed(client, session_factory) -> None:
    """Leaving in the middle: the next login continues where it was."""
    account = await create_account(session_factory, configured=False)
    headers = cookie_of(await log_in(client, account))
    client.cookies.clear()
    await post(client, "setup/password", headers, new_password=PASSWORD)
    await post(client, "setup/mfa", headers)
    account.password = PASSWORD
    response = await log_in(client, account)
    assert (response.json()["stage"], response.json()["pending"]) == ("setup", ["mfa"])
    async with session_factory() as session:
        await session.execute(update(Operator).values(mfa_secret=None))
        await session.commit()
    response = await post(client, "setup/mfa/confirm", cookie_of(response), code="123456")
    assert response.json()["code"] == "INVALID_CODE"


@pytest.mark.parametrize("step", ["logout", "setup/password", "setup/mfa", "setup/mfa/confirm"])
async def test_without_a_session_or_from_another_site(client, session_factory, step: str) -> None:
    assert (await post(client, step, {})).json()["code"] == "UNAUTHORIZED"
    _, headers = await open_session(session_factory)
    headers["Origin"] = "https://evil.example.com"
    assert (await post(client, step, headers)).json()["code"] == "INVALID_ORIGIN"
