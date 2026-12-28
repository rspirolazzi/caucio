"""Retries, expiry and results. Time passes by moving the stored dates to the past."""

from __future__ import annotations

import json

import pytest

from tests.dispatch_helpers import GATEWAY_DOWN, Gateway, Tenant
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

EMAIL = "ana.perez@example.com"
WAITS = [1, 5, 15, 60, 240]
TRANSIENT = {"status": "failed_transient", "reason": "PROVIDER_UNAVAILABLE"}
DISPATCH = "await dispatch(); emit(1);"


@pytest.fixture
def gateway():
    server = Gateway()
    yield server
    server.server.shutdown()
    server.server.server_close()


@pytest.fixture
async def tenant(postgres_container, gateway):
    async with tenant_database(postgres_container) as (connection, url):
        tenant = Tenant(connection, url, gateway)
        await tenant.enable("email")
        await tenant.order("o1", email=EMAIL)
        yield tenant


def start(tenant: Tenant, **options) -> None:
    """Move the order and send the first attempt."""
    tenant.run('await move("o1", "IN_TRANSIT"); await wakeDispatcher(pool); emit(1);', **options)


async def row(tenant: Tenant) -> dict:
    [only] = await tenant.rows()
    return only


async def minutes_left(tenant: Tenant) -> float | None:
    return await tenant.connection.fetchval(
        "SELECT extract(epoch FROM next_attempt_at - now())::float / 60 FROM notification_delivery"
    )


async def read_result(tenant: Tenant) -> dict:
    await tenant.advance(1)
    tenant.run(DISPATCH)
    return await row(tenant)


async def test_transient_failures_wait_longer_each_time_up_to_six_attempts(tenant, gateway) -> None:
    start(tenant)
    gateway.result = TRANSIENT
    for number, wait in enumerate(WAITS, start=1):
        failed = await read_result(tenant)
        assert (failed["status"], failed["attempts"], failed["reason"]) == (
            "pending", number, "PROVIDER_UNAVAILABLE",
        )
        left = await minutes_left(tenant)
        assert wait - 0.5 < left <= wait
        # Not before its time.
        await tenant.advance(left - 0.2)
        tenant.run(DISPATCH)
        assert len(gateway.deliveries) == number
        await tenant.advance(0.3)
        tenant.run(DISPATCH)
        assert len(gateway.deliveries) == number + 1
    last = await read_result(tenant)
    assert (last["status"], last["attempts"], last["next_attempt_at"]) == ("failed", 6, None)
    assert [item["attempt"] for item in gateway.deliveries] == [1, 2, 3, 4, 5, 6]
    assert len({item["delivery_id"] for item in gateway.deliveries}) == 1


async def test_an_unknown_failure_is_retried_twice(tenant, gateway) -> None:
    start(tenant)
    gateway.result = {"status": "failed_unknown", "reason": "PROVIDER_REJECTED"}
    for wait in WAITS[:2]:
        assert (await read_result(tenant))["status"] == "pending"
        await tenant.advance(wait)
        tenant.run(DISPATCH)
    last = await read_result(tenant)
    assert (last["status"], last["attempts"], last["reason"]) == ("failed", 3, "PROVIDER_REJECTED")
    assert len(gateway.deliveries) == 3


async def test_a_permanent_failure_is_not_retried(tenant, gateway) -> None:
    start(tenant)
    gateway.result = {"status": "failed_permanent", "reason": "CREDENTIALS_REJECTED"}
    last = await read_result(tenant)
    assert (last["status"], last["reason"], last["next_attempt_at"]) == (
        "failed", "CREDENTIALS_REJECTED", None,
    )
    await tenant.advance(300)
    tenant.run(DISPATCH)
    assert len(gateway.deliveries) == 1


async def test_a_rejection_of_the_gateway_is_retried_as_a_new_attempt(tenant, gateway) -> None:
    gateway.reply = (502, {"code": "PROVIDER_REJECTED", "message": "x"})
    start(tenant)
    failed = await row(tenant)
    assert (failed["status"], failed["attempts"], failed["reason"]) == (
        "pending", 1, "PROVIDER_REJECTED",
    )
    gateway.reply = (202, {"transaction_id": "t"})
    await tenant.advance(1)
    tenant.run(DISPATCH)
    assert [item["attempt"] for item in gateway.deliveries] == [1, 2]


async def test_an_unavailable_gateway_does_not_consume_attempts(tenant, gateway) -> None:
    start(tenant, gateway_url=GATEWAY_DOWN)
    for _ in range(8):
        await tenant.advance(1)
        tenant.run(DISPATCH, gateway_url=GATEWAY_DOWN)
    waiting = await row(tenant)
    assert (waiting["status"], waiting["attempts"]) == ("pending", 1)
    await tenant.advance(1)
    tenant.run(DISPATCH)
    # Same while reading the result: it stays sent and is not sent again.
    await tenant.advance(1)
    tenant.run(DISPATCH, gateway_url=GATEWAY_DOWN)
    assert (await row(tenant))["status"] == "sent"
    assert [item["attempt"] for item in gateway.deliveries] == [1]


async def test_the_result_is_read_until_it_is_known(tenant, gateway) -> None:
    start(tenant)
    assert await minutes_left(tenant) < 0.1
    for result in ({"status": "pending"}, None):
        gateway.result = result
        waiting = await read_result(tenant)
        assert (waiting["status"], waiting["reason"]) == ("sent", None)
        assert 0.5 < await minutes_left(tenant) < 1
    gateway.result = {"status": "delivered"}
    last = await read_result(tenant)
    assert (last["status"], last["attempts"], last["next_attempt_at"]) == ("delivered", 1, None)
    assert len(gateway.deliveries) == 1


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ({"status": "pending"}, ("failed", "RESULT_UNKNOWN")),
        (None, ("failed", "RESULT_UNKNOWN")),
        ({"status": "delivered"}, ("delivered", None)),
    ],
)
async def test_a_result_is_closed_after_24_hours(tenant, gateway, result, expected) -> None:
    start(tenant)
    gateway.result = result
    await tenant.advance(24 * 60)
    tenant.run(DISPATCH)
    last = await row(tenant)
    assert (last["status"], last["reason"]) == expected
    assert last["next_attempt_at"] is None
    assert len(gateway.deliveries) == 1


async def test_a_retry_is_not_sent_when_it_expired_or_is_outdated(tenant, gateway) -> None:
    await tenant.order("o2", email=EMAIL)
    tenant.run('await move("o1", "IN_TRANSIT"); await move("o2", "IN_TRANSIT");'
               " await wakeDispatcher(pool); emit(1);")
    gateway.result = TRANSIENT
    await tenant.advance(1)
    tenant.run(DISPATCH)
    # The first order advances while its message waits for the retry.
    await tenant.connection.execute(
        """UPDATE "order" SET canonical_status = 'DELIVERED' WHERE id = 'o1'"""
    )
    await tenant.connection.execute(
        "UPDATE notification_delivery d SET expires_at = now() FROM notification_event e"
        " WHERE e.id = d.event_id AND e.order_id = 'o2'"
    )
    await tenant.advance(1)
    tenant.run(DISPATCH)
    result = {r["order_id"]: (r["status"], r["reason"], r["attempts"]) for r in await tenant.rows()}
    assert result == {"o1": ("expired", "SUPERSEDED", 1), "o2": ("expired", "TTL_EXCEEDED", 1)}
    assert len(gateway.deliveries) == 2


async def test_a_retry_during_a_suspension_is_closed(tenant, gateway) -> None:
    start(tenant)
    gateway.result = TRANSIENT
    await read_result(tenant)
    gateway.reply = (409, {"code": "TENANT_SUSPENDED", "message": "x"})
    await tenant.advance(1)
    tenant.run(DISPATCH)
    assert (await row(tenant))["status"] == "suspended"


async def test_one_channel_failing_does_not_stop_the_others(tenant, gateway) -> None:
    await tenant.enable("sms")
    await tenant.connection.execute("""UPDATE "order" SET external_customer = $1::jsonb""",
                                    json.dumps({"email": EMAIL, "phone": "+5491155550000"}))
    # Preferences are saved from US4 on. Here the second channel is added by hand.
    tenant.run('await move("o1", "IN_TRANSIT"); emit(1);', gateway_url="")
    tenant.run(DISPATCH, gateway_url=GATEWAY_DOWN)
    await tenant.connection.execute(
        "INSERT INTO notification_delivery (event_id, recipient_type, recipient_id, channel,"
        " next_attempt_at, expires_at) SELECT event_id, recipient_type, recipient_id, 'sms',"
        " now(), expires_at FROM notification_delivery"
    )
    gateway.channel_replies["email"] = (503, {"code": "PROVIDER_UNAVAILABLE", "message": "x"})
    await tenant.advance(1)
    tenant.run(DISPATCH)
    assert {r["channel"]: r["status"] for r in await tenant.rows()} == {
        "email": "pending", "sms": "sent",
    }


async def test_the_result_of_a_channel_test_is_read_but_never_sent_again(tenant, gateway) -> None:
    await tenant.connection.execute(
        "WITH e AS (INSERT INTO notification_event (type, dedupe_key, processed_at)"
        " VALUES ('channel.test', 'test', now()) RETURNING id)"
        " INSERT INTO notification_delivery (event_id, recipient_type, recipient_id, channel,"
        " status, attempts, next_attempt_at, expires_at)"
        " SELECT id, 'merchant', 'm', 'email', 'sent', 1, now(), now() + interval '1 day' FROM e"
    )
    gateway.result = TRANSIENT
    tenant.run(DISPATCH)
    last = await row(tenant)
    assert (last["status"], last["reason"]) == ("failed", "PROVIDER_UNAVAILABLE")
    assert gateway.deliveries == []


async def test_a_crash_repeats_the_same_attempt(tenant, gateway) -> None:
    start(tenant)
    gateway.result = TRANSIENT
    await read_result(tenant)
    # The second attempt started, but its outcome was never saved.
    await tenant.connection.execute(
        "UPDATE notification_delivery SET attempts = 2, attempt_started_at = now(),"
        " next_attempt_at = now(), lease_until = now() - interval '1 second'"
    )
    tenant.run(DISPATCH)
    assert [item["attempt"] for item in gateway.deliveries] == [1, 2]
    assert (await row(tenant))["attempts"] == 2


async def test_the_first_result_does_not_wait_for_the_job(tenant, gateway) -> None:
    gateway.result = {"status": "delivered"}
    tenant.run('await move("o1", "IN_TRANSIT"); await wakeDispatcher(pool);'
               " await new Promise((resolve) => setTimeout(resolve, 7000)); emit(1);")
    assert (await row(tenant))["status"] == "delivered"
