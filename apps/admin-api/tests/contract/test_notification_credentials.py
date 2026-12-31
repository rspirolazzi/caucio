from __future__ import annotations

import pytest
from sqlalchemy import select

from admin_api.domain.notifications import NotificationCredentialAudit
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.notifications import lifecycle
from tests.contract.test_notification_gateway import (  # noqa: F401
    BASE,
    assert_schema,
    delivery,
    gateway,
    headers,
    inboxes,
)

SECRET = "s3cr3t-value"
CREDENTIALS = {
    "email": {
        "host": "smtp.example.com", "port": 465, "username": "shop", "password": SECRET,
        "from_email": "shop@example.com", "from_name": "Shop",
    },
    "sms": {"account_sid": "AC123", "auth_token": SECRET, "from_number": "+5491155550000"},
    "telegram": {"bot_token": SECRET},
}


def body(channel: str = "email", **changes) -> dict:
    return {"actor_id": "user-1", "credentials": {**CREDENTIALS[channel], **changes}}


def path(channel: str = "email") -> str:
    return f"{BASE}/channels/{channel}/credentials"


async def audit(session_factory) -> list[tuple[str, str, str, str]]:
    async with session_factory() as session:
        rows = (await session.execute(select(NotificationCredentialAudit))).scalars().all()
        assert SECRET not in str([vars(row) for row in rows])
        ordered = sorted(rows, key=lambda row: row.occurred_at)
        return [(r.channel.value, r.action.value, r.actor_id, r.result) for r in ordered]


@pytest.mark.parametrize(
    ("channel", "provider", "novu_channel", "expected", "sender"),
    [
        ("email", "nodemailer", "email",
         {"host": "smtp.example.com", "port": "465", "secure": True, "user": "shop",
          "password": SECRET, "from": "shop@example.com", "senderName": "Shop"},
         "shop@example.com"),
        ("sms", "twilio", "sms",
         {"accountSid": "AC123", "token": SECRET, "from": "+5491155550000"}, "+5491155550000"),
        ("telegram", "telegram", "chat", {"apiToken": SECRET}, None),
    ],
)
async def test_create_replace_and_delete(
    client, gateway, fake_stack, session_factory, capsys,  # noqa: F811
    channel, provider, novu_channel, expected, sender,
) -> None:
    identifier = f"{gateway['a']}-{channel}"
    for _ in range(2):
        response = await client.put(path(channel), headers=headers(), json=body(channel))
        assert response.status_code == 200, response.text
        assert_schema("ChannelPublicConfig", response.json())
        assert response.json().get("sender") == sender
        assert SECRET not in response.text
    assert fake_stack.state.novu_integrations == {
        identifier: {"identifier": identifier, "providerId": provider, "channel": novu_channel,
                     "credentials": expected}
    }
    for _ in range(2):
        response = await client.delete(
            path(channel), headers=headers(), params={"actor_id": "user-2"}
        )
        assert (response.status_code, response.content) == (204, b"")
    assert fake_stack.state.novu_integrations == {}
    assert await audit(session_factory) == [
        (channel, "created", "user-1", "success"), (channel, "replaced", "user-1", "success"),
        (channel, "deleted", "user-2", "success"), (channel, "deleted", "user-2", "not_found"),
    ]
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err


async def test_tenants_do_not_share_credentials(client, gateway, fake_stack) -> None:  # noqa: F811
    for name in ("a", "b"):
        changed = body(from_email=f"{name}@example.com")
        assert (await client.put(path(), headers=headers(name), json=changed)).status_code == 200
    await client.delete(path(), headers=headers("a"), params={"actor_id": "user-1"})
    (left,) = fake_stack.state.novu_integrations.values()
    assert left["identifier"] == f"{gateway['b']}-email"
    assert left["credentials"]["from"] == "b@example.com"


@pytest.mark.parametrize(
    ("channel", "payload"),
    [
        ("sms", body("email")),
        ("email", body("telegram")),
        ("email", body(port=0)),
        ("email", body(password="")),
        ("email", body(from_email=SECRET)),
        ("email", body(integration_identifier=SECRET)),
        ("email", {"credentials": CREDENTIALS["email"]}),
        ("in_app", body("telegram")),
    ],
)
async def test_invalid_credentials(
    client, gateway, fake_stack, session_factory, channel, payload  # noqa: F811
) -> None:
    response = await client.put(path(channel), headers=headers(), json=payload)
    assert response.status_code == 422
    assert_schema("Error", response.json())
    assert SECRET not in response.text
    assert not fake_stack.state.novu_integrations
    assert await audit(session_factory) == []


async def test_token_and_suspension(
    client, gateway, fake_stack, session_factory  # noqa: F811
) -> None:
    async def both(sent: dict) -> list[int]:
        saved = await client.put(path(), headers=sent, json=body())
        deleted = await client.delete(path(), headers=sent, params={"actor_id": "user-1"})
        return [saved.status_code, deleted.status_code]

    assert await both({}) == [401, 401]
    fake_stack.state.novu_integrations[f"{gateway['a']}-email"] = {"identifier": "kept"}
    async with session_factory() as session:
        await lifecycle.suspend_tenant(session, tenant_id=gateway["a"])
        await session.commit()
    assert await both(headers()) == [409, 409]
    assert fake_stack.state.novu_integrations == {f"{gateway['a']}-email": {"identifier": "kept"}}


@pytest.mark.parametrize(("transient", "status"), [(True, 503), (False, 502)])
async def test_novu_failures_are_audited_without_values(
    client, gateway, fake_stack, session_factory, monkeypatch, capsys,  # noqa: F811
    transient, status,
) -> None:
    async def fail(*_args, **_kwargs):
        raise IntegrationError("NOVU_X", f"echo {SECRET}", transient=transient)

    monkeypatch.setattr(fake_stack.novu, "upsert_integration", fail)
    monkeypatch.setattr(fake_stack.novu, "delete_integration", fail)
    saved = await client.put(path(), headers=headers(), json=body())
    deleted = await client.delete(path(), headers=headers(), params={"actor_id": "user-1"})
    for response in (saved, deleted):
        assert response.status_code == status
        assert_schema("Error", response.json())
        assert SECRET not in response.text
    assert await audit(session_factory) == [
        ("email", "created", "user-1", "NOVU_X"), ("email", "deleted", "user-1", "NOVU_X"),
    ]
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err


async def test_only_channel_tests_are_audited(
    client, gateway, session_factory  # noqa: F811
) -> None:
    for event in ("order.created", "channel.test"):
        sent = delivery("email", "merchant", event_type=event)
        assert (
            await client.post(f"{BASE}/deliveries", headers=headers(), json=sent)
        ).status_code == 202
    assert await audit(session_factory) == [("email", "tested", "local-1", "accepted")]
