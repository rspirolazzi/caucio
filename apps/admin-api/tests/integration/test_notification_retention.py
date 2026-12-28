"""Events are kept for 90 days, and contacts while there is something to tell."""

from __future__ import annotations

import pytest

from tests.dispatch_helpers import Gateway, Tenant
from tests.tenant_db import tenant_database

pytestmark = pytest.mark.integration

RETENTION = """
const { applyRetention } = await load("services/notifications/retention.ts");
emit(await applyRetention(pool));
"""


@pytest.fixture
async def tenant(postgres_container):
    gateway = Gateway()
    async with tenant_database(postgres_container) as (connection, url):
        yield Tenant(connection, url, gateway)
    gateway.server.shutdown()
    gateway.server.server_close()


async def event(tenant, name: str, days: int, *, processed: bool = True, delivery: str = "") -> None:
    await tenant.connection.execute(
        """INSERT INTO notification_event (type, dedupe_key, order_id, occurred_at, processed_at)
           VALUES ('order.created', $1, 'old', now() - make_interval(days => $2),
                   CASE WHEN $3 THEN now() END)""",
        name, days, processed,
    )
    if delivery:
        await tenant.connection.execute(
            """INSERT INTO notification_delivery
                 (event_id, recipient_type, recipient_id, channel, status, expires_at)
               SELECT id, 'merchant', 'm', 'in_app', $2, now()
                 FROM notification_event WHERE dedupe_key = $1""",
            name, delivery,
        )


async def test_only_closed_events_of_more_than_90_days_are_deleted(tenant) -> None:
    await event(tenant, "delivered", 91, delivery="delivered")
    await event(tenant, "without-deliveries", 91)
    await event(tenant, "recent", 89, delivery="delivered")
    await event(tenant, "unprocessed", 91, processed=False)
    await event(tenant, "pending", 91, delivery="pending")
    await event(tenant, "sent", 91, delivery="sent")
    assert tenant.run(RETENTION)["events"] == 2
    left = await tenant.connection.fetch("SELECT dedupe_key FROM notification_event")
    assert {row["dedupe_key"] for row in left} == {"recent", "unprocessed", "pending", "sent"}
    assert await tenant.connection.fetchval("SELECT count(*) FROM notification_delivery") == 3
    assert tenant.run(RETENTION)["events"] == 0


async def consumer(tenant, name: str, *, status: str | None, link: str | None = None,
                   updated: str = "2 days") -> str:
    """A consumer with an order in that status and a link described as SQL."""
    consumer_id = await tenant.connection.fetchval(
        f"""INSERT INTO notification_consumer (identity_key, email, phone, updated_at)
            VALUES ($1, $2, '+5491155550000', now() - interval '{updated}')
            RETURNING id""",
        name, f"{name}@example.com",
    )
    await tenant.connection.execute(
        """INSERT INTO notification_consumer_preference (consumer_id, event_type, channels)
           VALUES ($1, 'order.created', '{email}')""",
        consumer_id,
    )
    if status:
        await tenant.connection.execute(
            """INSERT INTO "order" (id, channel, canonical_status, notification_consumer_id)
               VALUES ($1, 'rappi', $2, $3)""",
            name, status, consumer_id,
        )
    if link:
        await tenant.connection.execute(
            f"""INSERT INTO tracking_link (order_id, consumer_id, revoked_at, expires_at)
                SELECT $1, $2, {link}""",
            name, consumer_id,
        )
    return str(consumer_id)


async def test_contacts_are_forgotten_when_nothing_is_left_to_tell(tenant) -> None:
    active, expired = "NULL, NULL", "NULL, now() - interval '1 day'"
    await consumer(tenant, "closed", status="DELIVERED", link=expired)
    await consumer(tenant, "revoked", status="CANCELLED", link="now(), NULL")
    await consumer(tenant, "without-orders", status=None)
    await consumer(tenant, "open", status="READY", link=expired)
    await consumer(tenant, "unknown-state", status="GONE")
    await consumer(tenant, "with-link", status="DELIVERED", link=active)
    await consumer(tenant, "just-seen", status="DELIVERED", link=expired, updated="1 hour")
    waiting = await consumer(tenant, "retrying", status="CANCELLED", link="now(), NULL")
    await event(tenant, "retry", 0)
    await tenant.connection.execute(
        """INSERT INTO notification_delivery
             (event_id, recipient_type, recipient_id, channel, status, expires_at)
           SELECT id, 'consumer', $1, 'email', 'pending', now() FROM notification_event""",
        waiting,
    )
    assert tenant.run(RETENTION)["contacts"] == 3
    rows = await tenant.connection.fetch("SELECT * FROM notification_consumer")
    forgotten = {row["identity_key"].strip() for row in rows if row["email"] is None}
    assert forgotten == {"closed", "revoked", "without-orders"}
    assert all((row["email"] is None) == (row["phone"] is None) for row in rows)
    preferences = "SELECT count(*) FROM notification_consumer_preference"
    assert await tenant.connection.fetchval(preferences) == 8
    assert tenant.run(RETENTION)["contacts"] == 0


async def test_a_new_order_brings_the_contact_again(tenant) -> None:
    await tenant.order("first", status="DELIVERED", external_id="7", email="ana@example.com")
    attach = """
const { attachConsumer } = await load("services/notifications/recipients.ts");
const { withTransaction } = await load("services/order-state-transitions.ts");
emit(await withTransaction(pool, (client) => attachConsumer(client, {
  id: ORDER, channel: "rappi", customer: { external_id: "7", email: "ana@example.com" } })));
"""
    first = tenant.run(attach.replace("ORDER", '"first"'))
    await tenant.connection.execute(
        "UPDATE notification_consumer SET updated_at = now() - interval '2 days'"
    )
    assert tenant.run(RETENTION)["contacts"] == 1
    await tenant.order("second", status="CREATED")
    assert tenant.run(attach.replace("ORDER", '"second"')) == first
    email = await tenant.connection.fetchval("SELECT email FROM notification_consumer")
    assert email == "ana@example.com"


async def test_the_log_tells_what_is_waiting_without_contacts(tenant) -> None:
    script = """
const { logPending } = await load("services/notifications/dispatcher.ts");
const lines = [];
console.log = (line) => lines.push(JSON.parse(line));
process.env.TENANT_ID = "tenant-1";
await logPending(pool);
emit(lines);
"""
    assert tenant.run(script) == []
    await event(tenant, "waiting", 1, delivery="pending")
    await event(tenant, "new", 2, processed=False)
    [line] = tenant.run(script)
    assert line.pop("oldest_seconds") in range(172_800, 172_900)
    assert line == {"event": "notification_pending", "tenant_id": "tenant-1", "pending": 2}
