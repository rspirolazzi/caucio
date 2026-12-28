"""SC-007: no password, code or secret stays in the logs, the errors or the platform tables."""

from __future__ import annotations

from sqlalchemy import select

from admin_api.db.base import Base
from tests.helpers import ADMIN_HEADERS, active_tenant
from tests.operator_helpers import PANEL, code_for, cookie_of, create_account, log_in


async def tables(session_factory) -> str:
    async with session_factory() as session:
        contents = [
            str([tuple(row) for row in await session.execute(select(table))])
            for table in Base.metadata.sorted_tables
        ]
    return "\n".join(contents)


async def test_secrets_are_shown_once(
    client, session_factory, db_session, fake_stack, settings, capfd
) -> None:
    tenant = await active_tenant(
        db_session, client, fake_stack, settings, plan_code="pro", channels=["rappi", "glovo"]
    )
    capfd.readouterr()
    secrets: dict[str, str] = {}
    answers: list[str] = []

    # First access, with every way of failing.
    account = await create_account(session_factory, configured=False)
    secrets["temporary password"] = account.password
    secrets["rejected password"] = "Rejected-password-481516"
    secrets["new password"] = "Correct-horse-battery-2342"
    rejected = await log_in(client, account, password=secrets["rejected password"])
    entered = await log_in(client, account)
    cookie = cookie_of(entered)
    secrets["session of the setup"] = cookie["Cookie"].split("=", 1)[1]

    async def post(path: str, body: dict | None = None):
        return await client.post(path, json=body, headers=cookie)

    # The field does not exist, so the validation fails with the value inside.
    invalid = await post("/auth/setup/password", {"password": secrets["new password"]})
    changed = await post("/auth/setup/password", {"new_password": secrets["new password"]})
    started = await post("/auth/setup/mfa")
    secrets["second factor"] = started.json()["secret"]
    wrong = await post("/auth/setup/mfa/confirm", {"code": "Wrong-code-7777"})
    code = code_for(secrets["second factor"])
    confirmed = await post("/auth/setup/mfa/confirm", {"code": code})
    assert confirmed.status_code == 200, confirmed.text
    cookie = cookie_of(confirmed)
    secrets["session"] = cookie["Cookie"].split("=", 1)[1]
    for index, value in enumerate(confirmed.json()["recovery_codes"]):
        secrets[f"recovery code {index}"] = value
    assert invalid.status_code == 422 and rejected.status_code == 401
    answers += [answer.text for answer in (rejected, entered, invalid, changed, wrong)]

    # What an administrator receives or loads for others.
    for path in ("/admin/operators", f"/admin/tenants/{tenant.id}/users"):
        role = "read" if path.endswith("operators") else "admin"
        created = await post(path, {"email": "other@example.com", "role": role})
        assert created.status_code == 201, created.text
        secrets[f"password from {path}"] = created.json()["temporary_password"]
    secrets["channel secret"] = "channel-secret-108108"
    url = f"/admin/tenants/{tenant.id}/channels/rappi/source-config"
    for body in (
        {"hmac_secret": secrets["channel secret"]},
        {"hmac_secret": [secrets["channel secret"]]},
    ):
        answers.append((await client.put(url, json=body, headers=cookie)).text)

    for path in (
        "/auth/session", "/admin/operators", "/admin/activity", f"/admin/tenants/{tenant.id}",
        f"/admin/tenants/{tenant.id}/users", url, "/metrics",
    ):
        answers.append((await client.get(path, headers={**ADMIN_HEADERS, "Origin": PANEL})).text)

    output = capfd.readouterr()
    places = {
        "logs": output.out + output.err,
        "answers": "\n".join(answers),
        "tables": await tables(session_factory),
    }
    assert "http_request" in places["logs"]
    found = [
        (name, place)
        for place, text in places.items()
        for name, value in secrets.items()
        if value in text
    ]
    assert found == []
