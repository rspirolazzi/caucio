from __future__ import annotations

import json

import httpx
import pytest
import respx

from admin_api.integrations.novu import (
    NovuAdapter,
    NovuOutcome,
    NovuTrigger,
    SavedIntegration,
)
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.notifications.gateway import classify_error

URL = "http://novu.test"
TRANSACTION = "0b7c:2"


@pytest.fixture
def novu() -> NovuAdapter:
    return NovuAdapter(base_url=URL, secret_key="novu-key")


def _trigger(**changes) -> NovuTrigger:
    values = {
        "workflow": "deliver-email", "subscriber_id": "t:c:1", "transaction_id": TRANSACTION,
        "tenant_id": "t", "payload": {"body": "b"}, "email": "ana@example.com",
        "integration": ("email", "t-email"),
    }
    return NovuTrigger(**{**values, **changes})


@respx.mock
async def test_trigger_request(novu) -> None:
    route = respx.post(f"{URL}/v1/events/trigger").respond(
        201, json={"data": {"status": "processed"}}
    )
    await novu.trigger(_trigger())
    request = route.calls.last.request
    assert request.headers["Authorization"] == "ApiKey novu-key"
    assert request.headers["Idempotency-Key"] == TRANSACTION
    assert json.loads(request.content) == {
        "name": "deliver-email",
        "to": {"subscriberId": "t:c:1", "email": "ana@example.com"},
        "payload": {"body": "b"},
        "transactionId": TRANSACTION,
        "context": {"tenant": "t"},
        "overrides": {"email": {"integrationIdentifier": "t-email"}},
    }


@respx.mock
async def test_inbox_token_is_for_one_subscriber_and_expires(novu) -> None:
    route = respx.post(f"{URL}/v2/subscribers/t%3Ao%3A1/tokens").respond(
        201, json={"data": {"token": "signed", "expiresAt": "2026-12-31T00:00:00Z"}}
    )
    token = await novu.create_inbox_token(subscriber_id="t:o:1", tenant_id="t", expires_in=900)
    assert token == "signed"
    assert json.loads(route.calls.last.request.content) == {
        "context": {"tenant": "t"}, "expiresIn": 900,
    }


@respx.mock
@pytest.mark.parametrize(
    "answer", [{"status_code": 403, "json": {"message": "off"}}, {"status_code": 201, "json": {}}]
)
async def test_without_an_inbox_token_it_fails(novu, answer) -> None:
    respx.post(f"{URL}/v2/subscribers/x/tokens").respond(**answer)
    with pytest.raises(IntegrationError):
        await novu.create_inbox_token(subscriber_id="x", tenant_id="t", expires_in=900)


@respx.mock
async def test_reused_key_counts_as_accepted(novu) -> None:
    respx.post(f"{URL}/v1/events/trigger").respond(
        422, json={"message": 'Request with key "x" is being reused for a different body'}
    )
    await novu.trigger(_trigger())


@pytest.mark.parametrize(
    ("status", "body", "transient"),
    [
        (401, {}, True), (409, {}, True), (429, {}, True), (500, {}, True),
        (400, {"message": "ana@example.com"}, False),
        (422, {"message": "workflow_not_found"}, False),
        (201, {"data": {"status": "trigger_not_active"}}, False),
    ],
)
@respx.mock
async def test_trigger_errors_are_normalized(novu, status, body, transient) -> None:
    respx.post(f"{URL}/v1/events/trigger").respond(status, json=body)
    with pytest.raises(IntegrationError) as exc:
        await novu.trigger(_trigger())
    assert exc.value.transient is transient
    assert "ana@example.com" not in str(exc.value)
    assert "novu-key" not in str(exc.value)


@respx.mock
async def test_unreachable(novu) -> None:
    respx.post(f"{URL}/v1/events/trigger").mock(side_effect=httpx.ConnectTimeout("x"))
    with pytest.raises(IntegrationError) as exc:
        await novu.trigger(_trigger())
    assert exc.value.transient is True


def _step(status: str, detail: str, job: str = "failed") -> dict:
    return {
        "subscriber": {"subscriberId": "t:c:1"},
        "jobs": [{"status": job, "executionDetails": [
            {"status": "Pending", "detail": "Step queued"}, {"status": status, "detail": detail},
        ]}],
    }


@pytest.mark.parametrize(
    ("messages", "activity", "expected"),
    [
        (
            [{"status": "sent"}],
            [_step("Success", "Message sent", "completed")],
            NovuOutcome("t:c:1", "sent"),
        ),
        # The provider has not answered yet, or its rejection is not in the message yet.
        ([{"status": "sent"}], [_step("Pending", "Message created", "running")], NovuOutcome("t:c:1", "pending")),
        ([{"status": "sent"}], [_step("Failed", "Unexpected provider error")], NovuOutcome("t:c:1", "pending")),
        (
            [{"status": "error", "errorText": "boom"}],
            [_step("Failed", "Unexpected provider error")],
            NovuOutcome("t:c:1", "error", "boom"),
        ),
        ([], [], None),
        ([], [_step("Pending", "Step queued", "queued")], NovuOutcome("t:c:1", "pending")),
        (
            [],
            [_step("Failed", "Subscriber does not have an active integration")],
            NovuOutcome("t:c:1", "error", "Subscriber does not have an active integration"),
        ),
        (
            [],
            [_step("Warning", "Subscriber does not have a configured channel with the given context")],
            NovuOutcome(
                "t:c:1", "error",
                "Subscriber does not have a configured channel with the given context",
            ),
        ),
    ],
)
@respx.mock
async def test_outcome(novu, messages, activity, expected) -> None:
    owner = {"subscriber": {"subscriberId": "t:c:1"}}
    respx.get(f"{URL}/v1/messages", params={"transactionId": TRANSACTION}).respond(
        json={"data": [{**owner, **message} for message in messages]}
    )
    respx.get(f"{URL}/v1/notifications", params={"transactionId": TRANSACTION}).respond(
        json={"data": activity}
    )
    assert await novu.get_outcome(TRANSACTION) == expected


@respx.mock
async def test_presence(novu) -> None:
    route = respx.get(url__regex=rf"{URL}/v2/subscribers/.*")
    route.respond(json={"data": {"isOnline": True}})
    assert await novu.is_online("t:o:1") is True
    assert route.calls.last.request.url.raw_path == b"/v2/subscribers/t%3Ao%3A1"
    route.respond(json={"data": {"isOnline": None}})
    assert await novu.is_online("t:o:1") is False
    route.respond(404)
    assert await novu.is_online("t:o:1") is False


@respx.mock
async def test_telegram_chat_replaces_other_chats(novu) -> None:
    def endpoint(identifier: str, chat: str) -> dict:
        return {"identifier": identifier, "type": "telegram_chat",
                "integrationIdentifier": "t-telegram", "endpoint": {"chatId": chat}}

    respx.get(f"{URL}/v1/channel-endpoints").respond(json={"data": [endpoint("old", "1")]})
    removed = respx.delete(f"{URL}/v1/channel-endpoints/old").respond(204)
    created = respx.post(f"{URL}/v1/channel-endpoints").respond(201, json={"data": {}})
    chat = {"subscriber_id": "t:u:1", "integration_identifier": "t-telegram", "tenant_id": "t"}
    await novu.set_telegram_chat(**chat, chat_id="2")
    assert (removed.call_count, created.call_count) == (1, 1)
    await novu.set_telegram_chat(**chat, chat_id="1")
    assert (removed.call_count, created.call_count) == (1, 1)


@respx.mock
async def test_a_new_telegram_link_forgets_the_previous_chat(novu) -> None:
    old = {"identifier": "old", "type": "telegram_chat", "integrationIdentifier": "t-telegram"}
    respx.get(f"{URL}/v1/channel-endpoints").respond(json={"data": [old]})
    removed = respx.delete(f"{URL}/v1/channel-endpoints/old").respond(204)
    issued = respx.post(f"{URL}/v1/integrations/channel-endpoints/link")
    ids = {"subscriber_id": "t:c:1", "integration_identifier": "t-telegram"}
    issued.respond(400, json={"message": "Telegram webhooks require an HTTPS URL."})
    with pytest.raises(IntegrationError):
        await novu.create_telegram_link(**ids, tenant_id="t")
    assert removed.call_count == 0
    issued.respond(201, json={"data": {"url": "https://t.me/shop_bot?start=abc"}})
    assert await novu.create_telegram_link(**ids, tenant_id="t") == "https://t.me/shop_bot?start=abc"
    assert json.loads(issued.calls.last.request.content) == {
        "subscriberId": "t:c:1", "integrationIdentifier": "t-telegram", "context": {"tenant": "t"},
    }
    assert removed.call_count == 1


# Texts captured from Novu 3.21.0, except the ones marked as documented by the provider.
@pytest.mark.parametrize(
    ("error", "status", "reason"),
    [
        ("Subscriber does not have an active integration", "failed_permanent", "CHANNEL_NOT_CONFIGURED"),
        ("Subscriber does not have a configured channel with the given context", "failed_permanent", "INVALID_RECIPIENT"),
        ('{"code":"EAUTH","response":"535 5.7.8 invalid","responseCode":535,"permanent":true}', "failed_permanent", "CREDENTIALS_REJECTED"),
        ('{"code":"EENVELOPE","response":"550 5.1.0 unavailable","responseCode":550}', "failed_permanent", "INVALID_RECIPIENT"),
        ('{"errno":-111,"code":"ESOCKET","address":"172.20.0.8","port":1}', "failed_transient", "PROVIDER_UNAVAILABLE"),
        ('{"reason":"PRIVATE_IP","name":"SsrfBlockedError"}', "failed_permanent", "PROVIDER_REJECTED"),
        ('{"message":"Request failed with status code 401","stack":"at x:500:12"}', "failed_permanent", "CREDENTIALS_REJECTED"),
        ('{"message":"Client network socket disconnected before secure TLS connection was established","stack":"axios.cjs:401:1"}', "failed_transient", "PROVIDER_UNAVAILABLE"),
        ('{"message":"Request failed with status code 429"}', "failed_transient", "PROVIDER_UNAVAILABLE"),
        ('{"code":"EENVELOPE","responseCode":451}', "failed_transient", "PROVIDER_UNAVAILABLE"),
        ('{"status":400,"code":21211,"message":"Invalid To number"}', "failed_permanent", "INVALID_RECIPIENT"),  # documented
        ('{"message":"Request failed with status code 403","code":"ERR_BAD_REQUEST"}', "failed_permanent", "INVALID_RECIPIENT"),  # documented
        ("Bad Request: chat not found", "failed_permanent", "INVALID_RECIPIENT"),  # documented
        ('{"message":"strange"}', "failed_unknown", "PROVIDER_REJECTED"),
        ("", "failed_unknown", "PROVIDER_REJECTED"),
        ("[1]", "failed_unknown", "PROVIDER_REJECTED"),
    ],
)
def test_error_classification(error, status, reason) -> None:
    result = classify_error(error)
    assert (result.status, result.reason) == (status, reason)


@respx.mock
async def test_integration_is_created_or_replaced(novu) -> None:
    listed = respx.get(f"{URL}/v1/integrations").respond(json={"data": []})
    created = respx.post(f"{URL}/v1/integrations").respond(201, json={"data": {"primary": True}})
    replaced = respx.put(f"{URL}/v1/integrations/i-1").respond(json={"data": {"primary": False}})
    values = {"identifier": "t-email", "provider": "nodemailer", "channel": "email",
              "credentials": {"password": "x"}}
    assert await novu.upsert_integration(**values) == SavedIntegration(True, True)
    listed.respond(json={"data": [{"_id": "i-1", "identifier": "t-email"}]})
    assert await novu.upsert_integration(**values) == SavedIntegration(False, False)
    assert (created.call_count, replaced.call_count) == (1, 1)
    assert json.loads(replaced.calls.last.request.content)["credentials"] == {"password": "x"}


@respx.mock
async def test_rejected_credentials_are_not_in_the_error(novu) -> None:
    respx.get(f"{URL}/v1/integrations").respond(json={"data": []})
    respx.post(f"{URL}/v1/integrations").respond(400, json={"message": "bad s3cr3t"})
    with pytest.raises(IntegrationError) as exc:
        await novu.upsert_integration(
            identifier="t-email", provider="nodemailer", channel="email",
            credentials={"password": "s3cr3t"},
        )
    assert "s3cr3t" not in str(exc.value)
