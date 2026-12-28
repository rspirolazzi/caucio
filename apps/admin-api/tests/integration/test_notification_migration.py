from __future__ import annotations

import json
import uuid

import pytest

from tests.node_helpers import ROOT, run_node_json
from tests.tenant_db import tenant_database, tenant_statements

MEDUSA = ROOT / "apps" / "medusa-tenant"
TRANSITIONS = MEDUSA / "src" / "services" / "order-state-transitions.ts"

@pytest.fixture
async def tenant_db(postgres_container):
    async with tenant_database(postgres_container) as database:
        yield database


async def _event(connection, key: str = "history:1") -> uuid.UUID:
    return await connection.fetchval(
        """INSERT INTO notification_event (type, dedupe_key, order_id, to_status)
           VALUES ('order.created', $1, 'old', 'CREATED') RETURNING id""",
        key,
    )


async def _delivery(connection, event_id, channel: str = "email", status: str = "pending") -> None:
    await connection.execute(
        """INSERT INTO notification_delivery
             (event_id, recipient_type, recipient_id, channel, status, expires_at)
           VALUES ($1, 'consumer', 'c-1', $2, $3, now() + interval '24 hours')""",
        event_id,
        channel,
        status,
    )


@pytest.mark.integration
async def test_previous_history_has_no_events_and_in_app_is_seeded(tenant_db) -> None:
    connection, _ = tenant_db
    assert await connection.fetchval("SELECT count(*) FROM order_status_history") == 1
    assert await connection.fetchval("SELECT count(*) FROM notification_event") == 0
    channels = await connection.fetch(
        "SELECT channel, is_configured, is_enabled FROM notification_channel"
    )
    assert [tuple(row) for row in channels] == [("in_app", True, True)]
    assert await connection.fetchval(
        """SELECT notification_consumer_id FROM "order" WHERE id = 'old'"""
    ) is None


@pytest.mark.integration
async def test_uniqueness_and_checks(tenant_db) -> None:
    import asyncpg

    connection, _ = tenant_db
    event_id = await _event(connection)
    with pytest.raises(asyncpg.UniqueViolationError):
        await _event(connection)
    await _delivery(connection, event_id)
    await _delivery(connection, event_id, "in_app")
    with pytest.raises(asyncpg.UniqueViolationError):
        await _delivery(connection, event_id)
    with pytest.raises(asyncpg.CheckViolationError):
        await _delivery(connection, event_id, "none", "pending")
    with pytest.raises(asyncpg.CheckViolationError):
        await _delivery(connection, event_id, "sms", "unavailable")
    await _delivery(connection, event_id, "none", "unavailable")
    with pytest.raises(asyncpg.CheckViolationError):
        await connection.execute("UPDATE notification_delivery SET attempts = 7")
    with pytest.raises(asyncpg.CheckViolationError):
        await connection.execute(
            "INSERT INTO notification_event (type, dedupe_key) VALUES ('order.created', 'x')"
        )


@pytest.mark.integration
async def test_no_column_stores_a_secret(tenant_db) -> None:
    connection, _ = tenant_db
    columns = await connection.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'notification_channel'"
    )
    names = {row["column_name"] for row in columns}
    assert names == {
        "channel", "is_configured", "is_enabled", "config_public", "updated_by", "updated_at",
    }


@pytest.mark.integration
async def test_migration_can_be_repeated_and_reverted(tenant_db) -> None:
    connection, _ = tenant_db
    for statement in tenant_statements(3):
        await connection.execute(statement)
    for statement in tenant_statements(3, "down"):
        await connection.execute(statement)
    remaining = await connection.fetchval(
        """SELECT count(*) FROM information_schema.tables
            WHERE table_name LIKE 'notification%' OR table_name = 'tracking_link'"""
    )
    assert remaining == 0


@pytest.mark.integration
async def test_events_commit_and_roll_back_with_the_transition(tenant_db) -> None:
    connection, url = tenant_db
    await connection.execute(
        """INSERT INTO "order" (id, channel, canonical_status) VALUES ('new', 'rappi', 'CREATED')"""
    )
    script = f"""
import {{ createRequire }} from "node:module";
const pg = createRequire({json.dumps((MEDUSA / "package.json").as_uri())})("pg");
const t = await import({json.dumps(TRANSITIONS.as_uri())});
const pool = new pg.Pool({{ connectionString: {json.dumps(url)} }});
const actor = {{ type: "system", id: "system" }};
const order = {{ id: "new", canonical_status: "CREATED", state_catalog_version: 1, channel: "rappi" }};
for (let i = 0; i < 2; i += 1) {{
  await t.withTransaction(pool, (c) => t.insertCreationHistory(c, order, {{ channel: "rappi", eventId: "e-1" }}));
}}
await t.transitionOrder(pool, "new", "IN_PREPARATION", {{ actor, idempotencyKey: "k-1" }});
await t.transitionOrder(pool, "new", "IN_PREPARATION", {{ actor, idempotencyKey: "k-1" }});
let rejected = null;
try {{ await t.transitionOrder(pool, "new", "DELIVERED", {{ actor }}); }} catch (e) {{ rejected = e.code; }}
let failed = null;
try {{
  await t.withTransaction(pool, async (c) => {{
    await t.applyTransitionWithClient(c, {{ ...order, canonical_status: "IN_PREPARATION" }}, "READY", {{ actor, channel: "panel" }});
    throw new Error("boom");
  }});
}} catch (e) {{ failed = e.message; }}
await Promise.allSettled([1, 2].map(() => t.transitionOrder(pool, "new", "CANCELLED", {{ actor }})));
await pool.end();
console.log(JSON.stringify({{ rejected, failed }}));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types", "--input-type=module"])
    assert result == {"rejected": "INVALID_STATE_TRANSITION", "failed": "boom"}
    rows = await connection.fetch(
        """SELECT e.type, e.from_status, e.to_status, e.occurred_at, h.occurred_at AS history_at, e.payload
             FROM notification_event e JOIN order_status_history h ON e.dedupe_key = 'history:' || h.id
            ORDER BY e.occurred_at"""
    )
    assert [(row["type"], row["from_status"], row["to_status"]) for row in rows] == [
        ("order.created", None, "CREATED"),
        ("order.status_changed", "CREATED", "IN_PREPARATION"),
        ("order.cancelled", "IN_PREPARATION", "CANCELLED"),
    ]
    assert all(abs((row["occurred_at"] - row["history_at"]).total_seconds()) < 0.01 for row in rows)
    assert json.loads(rows[0]["payload"]) == {"sales_channel": "rappi"}
    assert await connection.fetchval("SELECT count(*) FROM notification_event") == 3
