from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import yaml
from jsonschema import Draft202012Validator

from admin_api.api.deps import get_inbox_sessions, get_novu
from admin_api.core.config import get_settings
from admin_api.core.logging import redact_sensitive
from admin_api.core.metrics import REGISTRY
from admin_api.domain.notifications import NotificationTenant
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.novu import NovuOutcome
from admin_api.integrations.protocols import IntegrationError
from admin_api.main import app
from admin_api.services.notifications import lifecycle
from tests.node_helpers import ROOT

BASE = "/internal/notifications"
CONTRACT = yaml.safe_load(
    (ROOT / "specs/004-order-notifications/contracts/gateway.openapi.yaml").read_text("utf-8")
)


def assert_schema(name: str, payload: dict) -> None:
    Draft202012Validator(
        {"$ref": f"#/components/schemas/{name}", "components": CONTRACT["components"]}
    ).validate(payload)


class OpenInboxes:
    def __init__(self) -> None:
        self.seconds: dict[str, int] = {}

    async def remember(self, subscriber_id: str, seconds: int) -> None:
        self.seconds[subscriber_id] = seconds

    async def is_open(self, subscriber_id: str) -> bool:
        return subscriber_id in self.seconds


@pytest.fixture
def inboxes():
    return OpenInboxes()


@pytest.fixture
async def gateway(client, session_factory, fake_stack, inboxes):
    """Two registered tenants: 'a' and 'b'. The token is token-<name>."""
    app.dependency_overrides[get_novu] = lambda: fake_stack.novu
    app.dependency_overrides[get_inbox_sessions] = lambda: inboxes
    ids = {}
    async with session_factory() as session:
        for name in ("a", "b"):
            tenant = Tenant(
                slug=f"tenant-{name}", name=name, country_code="AR", plan_code="starter",
                status=TenantStatus.ACTIVE,
            )
            session.add(tenant)
            await session.flush()
            await lifecycle.register_tenant(session, tenant_id=tenant.id, token=f"token-{name}")
            ids[name] = tenant.id
        await session.commit()
    return ids


def headers(name: str = "a") -> dict[str, str]:
    return {"X-Notifications-Token": f"token-{name}"}


def delivery(channel: str = "email", kind: str = "consumer", **changes) -> dict:
    contact = {"email": {"email": "ana@example.com"}, "sms": {"phone": "+5491155550000"}}
    body = {
        "delivery_id": str(uuid.uuid4()),
        "attempt": 1,
        "occurred_at": datetime.now(UTC).isoformat(),
        "event_type": "order.status_changed",
        "channel": channel,
        "recipient": {"kind": kind, "id": "local-1", **contact.get(channel, {})},
        "content": {"subject": "Asunto", "body": "Cuerpo"},
    }
    return {**body, **changes}


@pytest.mark.parametrize("sent", [{}, {"X-Notifications-Token": "other"}])
async def test_token_is_required(client, gateway, fake_stack, sent) -> None:
    for method, path in (
        ("POST", "/deliveries"),
        ("GET", f"/deliveries/{uuid.uuid4()}/attempts/1"),
        ("GET", "/orders/o-1/presence"),
    ):
        response = await client.request(
            method, BASE + path, headers=sent, json=delivery() if method == "POST" else None
        )
        assert response.status_code == 401
        assert_schema("Error", response.json())
    assert not fake_stack.state.novu_triggers


@pytest.mark.parametrize(
    ("channel", "kind", "event", "workflow", "suffix", "integration"),
    [
        ("in_app", "order", "order.created", "deliver-in-app", "o", None),
        ("email", "consumer", "order.cancelled", "deliver-email", "c", ("email", "{t}-email")),
        ("sms", "consumer", "order.cancelled", "deliver-sms", "c", ("sms", "{t}-sms")),
        ("telegram", "consumer", "order.cancelled", "deliver-chat", "c", ("chat", "{t}-telegram")),
        ("in_app", "merchant", "ingestion.failed", "deliver-in-app", "u", None),
        ("email", "merchant", "order.created", "deliver-email", "u", ("email", "platform-email")),
        ("email", "merchant", "channel.test", "deliver-email", "u", ("email", "{t}-email")),
        ("sms", "merchant", "channel.test", "deliver-sms", "u", ("sms", "{t}-sms")),
    ],
)
async def test_gateway_builds_every_identifier(
    client, gateway, fake_stack, channel, kind, event, workflow, suffix, integration
) -> None:
    tenant_id = str(gateway["a"])
    body = delivery(channel, kind, event_type=event)
    response = await client.post(f"{BASE}/deliveries", headers=headers(), json=body)
    assert response.status_code == 202, response.text
    assert_schema("DeliveryAccepted", response.json())
    transaction = f"{body['delivery_id']}:1"
    assert response.json() == {"transaction_id": transaction}
    sent = fake_stack.state.novu_triggers[transaction]
    assert sent.workflow == workflow
    assert sent.subscriber_id == f"{tenant_id}:{suffix}:local-1"
    assert sent.tenant_id == tenant_id
    expected = integration and (integration[0], integration[1].format(t=tenant_id))
    assert sent.integration == expected
    assert (sent.email is not None) == (channel == "email")
    assert (sent.phone is not None) == (channel == "sms")


async def test_telegram_test_uses_the_given_chat(client, gateway, fake_stack) -> None:
    body = delivery("telegram", "merchant", event_type="channel.test")
    body["recipient"]["telegram_chat_id"] = "123"
    response = await client.post(f"{BASE}/deliveries", headers=headers(), json=body)
    assert response.status_code == 202
    assert fake_stack.state.novu_telegram_chats == {
        f"{gateway['a']}:u:local-1": (f"{gateway['a']}-telegram", "123")
    }


async def test_repeated_attempt_is_accepted_once(client, gateway, fake_stack) -> None:
    body = delivery()
    for _ in range(2):
        response = await client.post(f"{BASE}/deliveries", headers=headers(), json=body)
        assert response.status_code == 202
    assert len(fake_stack.state.novu_triggers) == 1
    await client.post(f"{BASE}/deliveries", headers=headers(), json={**body, "attempt": 2})
    assert len(fake_stack.state.novu_triggers) == 2


def _without_contact(channel: str, kind: str = "consumer", **changes) -> dict:
    body = delivery(channel, kind, **changes)
    body["recipient"] = {"kind": kind, "id": "local-1"}
    return body


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (_without_contact("email"), "INVALID_RECIPIENT"),
        (_without_contact("sms"), "INVALID_RECIPIENT"),
        (_without_contact("telegram", "merchant", event_type="channel.test"), "INVALID_RECIPIENT"),
        (delivery("in_app", "consumer"), "INVALID_RECIPIENT"),
        (delivery("email", "order"), "INVALID_RECIPIENT"),
        (delivery("sms", "merchant"), "INVALID_RECIPIENT"),
        (delivery("email", event_type="channel.test"), "INVALID_RECIPIENT"),
        (delivery(content={"body": "Cuerpo"}), "VALIDATION_ERROR"),
        (delivery(attempt=7), "VALIDATION_ERROR"),
        (delivery(occurred_at="2026-01-01T00:00:00"), "VALIDATION_ERROR"),
        (delivery(tenant_id="other"), "VALIDATION_ERROR"),
        (delivery(integration_identifier="other-email"), "VALIDATION_ERROR"),
    ],
)
async def test_invalid_requests(client, gateway, fake_stack, body, code) -> None:
    response = await client.post(f"{BASE}/deliveries", headers=headers(), json=body)
    assert response.status_code == 422
    assert_schema("Error", response.json())
    assert response.json()["code"] == code
    assert not fake_stack.state.novu_triggers


async def test_invalid_contact_is_not_echoed(client, gateway) -> None:
    body = delivery()
    body["recipient"]["email"] = "not-an-email-ana"
    response = await client.post(f"{BASE}/deliveries", headers=headers(), json=body)
    assert response.status_code == 422
    assert "ana" not in response.text


def test_contact_and_content_are_redacted_in_logs() -> None:
    event = {
        "recipient": "x", "nested": [{"email": "a@b.c", "phone": "+1", "body": "x"}],
        "channel": "email", "email_masked": "a***@b.c",
    }
    redacted = redact_sensitive(None, "info", event)
    assert redacted == {
        "recipient": "***", "nested": [{"email": "***", "phone": "***", "body": "***"}],
        "channel": "email", "email_masked": "a***@b.c",
    }


async def test_suspension_and_events_before_reactivation(
    client, gateway, session_factory, fake_stack
) -> None:
    async def change(operation) -> None:
        async with session_factory() as session:
            await operation(session, tenant_id=gateway["a"])
            await session.commit()

    async def send(name: str = "a", **changes) -> tuple[int, str | None]:
        response = await client.post(
            f"{BASE}/deliveries", headers=headers(name), json=delivery(**changes)
        )
        return response.status_code, response.json().get("code")

    during = datetime.now(UTC).isoformat()
    await change(lifecycle.suspend_tenant)
    assert await send() == (409, "TENANT_SUSPENDED")
    assert await send("b") == (202, None)
    await change(lifecycle.reactivate_tenant)
    assert await send(occurred_at=during) == (409, "TENANT_SUSPENDED")
    later = (datetime.now(UTC) + timedelta(seconds=1)).isoformat()
    assert await send(occurred_at=later) == (202, None)

    async with session_factory() as session:
        tenant = await session.get(Tenant, gateway["a"])
        tenant.status = TenantStatus.SUSPENDED
        await session.commit()
    assert await send(occurred_at=later) == (409, "TENANT_SUSPENDED")


@pytest.mark.parametrize(("transient", "status"), [(True, 503), (False, 502)])
async def test_novu_errors(client, gateway, fake_stack, inboxes, monkeypatch, transient, status) -> None:
    async def fail(*_args, **_kwargs):
        raise IntegrationError("NOVU_X", "internal detail", transient=transient)

    monkeypatch.setattr(fake_stack.novu, "trigger", fail)
    monkeypatch.setattr(fake_stack.novu, "get_outcome", fail)
    monkeypatch.setattr(fake_stack.novu, "is_online", fail)
    await inboxes.remember(f"{gateway['a']}:o:o-1", 300)
    sent = await client.post(f"{BASE}/deliveries", headers=headers(), json=delivery())
    result = await client.get(f"{BASE}/deliveries/{uuid.uuid4()}/attempts/1", headers=headers())
    presence = await client.get(f"{BASE}/orders/o-1/presence", headers=headers())
    assert [sent.status_code, result.status_code, presence.status_code] == [status, 503, 503]
    for response in (sent, result, presence):
        assert_schema("Error", response.json())
        assert "internal detail" not in response.text


async def test_result_belongs_to_the_tenant(client, gateway, fake_stack) -> None:
    body = delivery()
    path = f"{BASE}/deliveries/{body['delivery_id']}/attempts/1"
    assert (await client.get(path, headers=headers())).status_code == 404
    await client.post(f"{BASE}/deliveries", headers=headers(), json=body)
    response = await client.get(path, headers=headers())
    assert response.json() == {"status": "delivered"}
    assert_schema("DeliveryResult", response.json())
    other = await client.get(path, headers=headers("b"))
    assert other.status_code == 404
    assert_schema("Error", other.json())

    fake_stack.state.novu_outcomes[f"{body['delivery_id']}:1"] = NovuOutcome(
        f"{gateway['a']}:c:local-1", "error", '{"responseCode":535,"response":"secret text"}'
    )
    response = await client.get(path, headers=headers())
    assert response.json() == {"status": "failed_permanent", "reason": "CREDENTIALS_REJECTED"}


async def test_presence_is_per_tenant(client, gateway, fake_stack, inboxes) -> None:
    fake_stack.state.novu_online.add(f"{gateway['a']}:o:o-1")
    await inboxes.remember(f"{gateway['a']}:o:o-1", 300)
    first = await client.get(f"{BASE}/orders/o-1/presence", headers=headers())
    second = await client.get(f"{BASE}/orders/o-1/presence", headers=headers("b"))
    assert (first.json(), second.json()) == ({"online": True}, {"online": False})


async def test_nobody_is_online_without_a_valid_token(client, gateway, fake_stack) -> None:
    """Novu says so of the pages that were open when its WebSocket service crashed."""
    fake_stack.state.novu_online.add(f"{gateway['a']}:o:o-1")
    response = await client.get(f"{BASE}/orders/o-1/presence", headers=headers())
    assert response.json() == {"online": False}


@pytest.fixture
def inbox_settings():
    settings = get_settings().model_copy(update={
        "novu_subscriber_tokens_enabled": True, "novu_base_url": "http://novu-api:3000",
        "novu_application_identifier": "app-1", "tracking_host": "track.example.com",
        "tracking_base_url": "",
    })
    app.dependency_overrides[get_settings] = lambda: settings
    yield settings
    app.dependency_overrides.pop(get_settings, None)


async def test_inbox_session_opens_only_that_order(
    client, gateway, inboxes, inbox_settings
) -> None:
    body = {"kind": "order", "id": "o-1"}
    for name in ("a", "b"):
        response = await client.post(f"{BASE}/inbox-sessions", json=body, headers=headers(name))
        assert response.status_code == 201, response.text
        assert_schema("InboxSession", response.json())
        tenant = gateway[name]
        assert response.json() == {
            "token": f"fake-token|{tenant}:o:o-1|{tenant}|300",
            "application_identifier": "app-1",
            "api_url": "https://track.example.com/novu",
            "socket_url": "https://track.example.com/novu",
        }
        assert inboxes.seconds[f"{tenant}:o:o-1"] == 300
    assert (await client.post(f"{BASE}/inbox-sessions", json=body)).status_code == 401
    # A consumer reads the notifications of an order, never the ones of a person.
    for kind in ("consumer", "merchant"):
        other = await client.post(
            f"{BASE}/inbox-sessions", json={"kind": kind, "id": "x"}, headers=headers()
        )
        assert other.status_code == 422


async def test_inbox_session_of_a_suspended_tenant(
    client, gateway, inbox_settings, session_factory
) -> None:
    async with session_factory() as session:
        (await session.get(Tenant, gateway["a"])).status = TenantStatus.SUSPENDED
        await session.commit()
    response = await client.post(
        f"{BASE}/inbox-sessions", json={"kind": "order", "id": "o"}, headers=headers()
    )
    assert (response.status_code, response.json()["code"]) == (409, "TENANT_SUSPENDED")


@pytest.mark.parametrize("reason", ["disabled", "rejected"])
async def test_inbox_session_without_novu(
    client, gateway, inbox_settings, fake_stack, reason
) -> None:
    if reason == "disabled":
        inbox_settings.novu_subscriber_tokens_enabled = False
    else:
        fake_stack.state.failures.add("novu_token")
    response = await client.post(
        f"{BASE}/inbox-sessions", json={"kind": "order", "id": "o"}, headers=headers()
    )
    assert (response.status_code, response.json()["code"]) == (503, "PROVIDER_UNAVAILABLE")
    assert_schema("Error", response.json())


async def test_telegram_link_belongs_to_the_tenant(client, gateway, fake_stack, monkeypatch) -> None:
    consumer = str(uuid.uuid4())
    body = {"consumer_id": consumer}
    created = await client.post(f"{BASE}/telegram-links", json=body, headers=headers())
    assert created.status_code == 201 and created.json()["url"].startswith("https://t.me/")

    fake_stack.state.novu_telegram_chats[f"{gateway['a']}:c:{consumer}"] = (
        f"{gateway['a']}-telegram", "123",
    )
    for name, linked in (("a", True), ("b", False)):
        status = await client.get(f"{BASE}/telegram-links/{consumer}", headers=headers(name))
        assert (status.status_code, status.json()) == (200, {"linked": linked})

    assert (await client.post(f"{BASE}/telegram-links", json=body)).status_code == 401
    invalid = await client.post(
        f"{BASE}/telegram-links", json={"consumer_id": "../x"}, headers=headers()
    )
    assert invalid.status_code == 422

    async def fail(**_kwargs):
        raise IntegrationError("NOVU_REQUEST_FAILED", "bot123:secret", transient=False)

    monkeypatch.setattr(fake_stack.novu, "create_telegram_link", fail)
    failed = await client.post(f"{BASE}/telegram-links", json=body, headers=headers())
    assert failed.status_code == 503 and "secret" not in failed.text
    assert_schema("Error", failed.json())


async def test_a_suspended_tenant_does_not_link_telegram(
    client, gateway, session_factory
) -> None:
    async with session_factory() as session:
        await lifecycle.suspend_tenant(session, tenant_id=gateway["a"])
        await session.commit()
    response = await client.post(
        f"{BASE}/telegram-links", json={"consumer_id": str(uuid.uuid4())}, headers=headers()
    )
    assert (response.status_code, response.json()["code"]) == (409, "TENANT_SUSPENDED")


async def test_only_the_hash_of_the_token_is_stored(gateway, session_factory) -> None:
    async with session_factory() as session:
        row = await session.get(NotificationTenant, gateway["a"])
        assert len(row.token_hash) == 64
        assert "token-a" not in row.token_hash


def test_implemented_operations_match_the_contract() -> None:
    implemented = app.openapi()["paths"]
    for path, methods in CONTRACT["paths"].items():
        route = implemented.get(BASE + path)
        if route is None:
            continue
        for method, operation in methods.items():
            if method in route:
                assert route[method]["operationId"] == operation["operationId"]
                assert set(route[method]["responses"]) - {"422"} == set(operation["responses"]) - {"422"}


async def test_metrics_count_attempts_and_latency_by_channel(client, gateway, fake_stack) -> None:
    def value(name: str, **labels) -> float:
        return REGISTRY.get_sample_value(f"admin_api_notification_{name}", labels) or 0

    def read() -> tuple[float, ...]:
        return (
            *(
                value("attempts_total", channel="email", outcome=outcome)
                for outcome in ("accepted", "rejected", "unavailable", "delivered")
            ),
            value("latency_seconds_count", channel="email"),
            value("latency_seconds_sum", channel="email"),
        )

    before = read()
    occurred_at = (datetime.now(UTC) - timedelta(seconds=30)).isoformat()
    body = delivery(occurred_at=occurred_at)
    url = f"{BASE}/deliveries"
    for attempt in (1, 2):
        sent = {**body, "attempt": attempt}
        assert (await client.post(url, headers=headers(), json=sent)).status_code == 202
    fake_stack.state.novu_outcomes[f"{body['delivery_id']}:1"] = NovuOutcome(
        f"{gateway['a']}:c:local-1", "sent", channel="email"
    )
    result = await client.get(f"{url}/{body['delivery_id']}/attempts/1", headers=headers())
    assert result.json() == {"status": "delivered"}
    *counts, latency = (now - old for now, old in zip(read(), before, strict=True))
    # The wait of a retry is not latency, so only the first attempt is measured.
    assert counts == [2, 0, 0, 1, 1]
    assert 30 <= latency < 40
    assert "admin_api_notification_attempts_total" in (await client.get("/metrics")).text
