from __future__ import annotations

import json

import pytest

from tests.node_helpers import ROOT, run_medusa, run_node_json
from tests.tenant_db import tenant_database

TRANSITIONS = ROOT / "apps" / "medusa-tenant" / "src" / "services" / "order-state-transitions.ts"


def test_transition_engine_valid_invalid_same_state_and_idempotency() -> None:
    script = f"""
const {{ applyTransitionWithClient, resolveActorRole }} = await import({json.dumps(TRANSITIONS.as_uri())});
const edges = new Set([
  "CREATED->IN_PREPARATION", "IN_PREPARATION->READY", "READY->IN_TRANSIT",
  "IN_TRANSIT->DELIVERED", "CREATED->CANCELLED", "IN_PREPARATION->CANCELLED",
  "READY->CANCELLED", "IN_TRANSIT->CANCELLED", "CREATED->FAILED",
  "IN_PREPARATION->FAILED", "READY->FAILED", "IN_TRANSIT->FAILED",
]);
const order = {{ id: "order-1", canonical_status: "CREATED", state_catalog_version: 1, channel: "rappi" }};
const history = [];
const client = {{
  query: async (sql, params) => {{
    if (sql.includes("FROM order_status_history") && sql.includes("idempotency_key")) {{
      const row = history.find((item) => item.order_id === params[0] && item.idempotency_key === params[1]);
      return {{ rows: row ? [row] : [] }};
    }}
    if (sql.includes("FROM order_status_history") && sql.includes("event_id")) {{
      const row = history.find((item) => item.order_id === params[0] && item.event_id === params[1] && item.to_status === params[2]);
      return {{ rows: row ? [row] : [] }};
    }}
    if (sql.startsWith("SELECT * FROM order_status_history")) {{
      const rows = history.filter((item) => item.order_id === params[0]);
      return {{ rows: rows.length ? [rows[rows.length - 1]] : [] }};
    }}
    if (sql.includes("FROM order_state_transition")) {{
      return {{ rows: edges.has(`${{params[1]}}->${{params[2]}}`) ? [{{ one: 1 }}] : [] }};
    }}
    if (sql.startsWith("INSERT INTO order_status_history")) {{
      const row = {{
        id: `h-${{history.length + 1}}`, order_id: params[0], from_status: params[1],
        to_status: params[2], changed_by: params[3], changed_by_type: params[4],
        channel: params[5], event_id: params[6], idempotency_key: params[7],
        catalog_version: params[8], reason: params[9], metadata: null,
        occurred_at: new Date().toISOString(),
      }};
      history.push(row);
      return {{ rows: [row] }};
    }}
    if (sql.startsWith('UPDATE "order"')) {{
      order.canonical_status = params[0];
      return {{ rows: [] }};
    }}
    return {{ rows: [] }};
  }},
}};
const actor = {{ type: "system", id: "system" }};
const valid = await applyTransitionWithClient(client, order, "IN_PREPARATION", {{ actor, channel: "rappi" }});
let invalidCode = null;
try {{ await applyTransitionWithClient(client, order, "DELIVERED", {{ actor, channel: "rappi" }}); }} catch (error) {{ invalidCode = error.code; }}
const same = await applyTransitionWithClient(client, order, "IN_PREPARATION", {{ actor, channel: "rappi" }});
const keyed = await applyTransitionWithClient(client, order, "READY", {{ actor, channel: "rappi", idempotencyKey: "k-1" }});
const replay = await applyTransitionWithClient(client, order, "READY", {{ actor, channel: "rappi", idempotencyKey: "k-1" }});
const rolePool = (role) => ({{ query: async () => ({{ rows: role ? [{{ id: "u-1", role }}] : [] }}) }});
const adminRole = await resolveActorRole(rolePool("admin"), {{ type: "user", id: "u-1" }});
let readCode = null;
try {{ await resolveActorRole(rolePool("read"), {{ type: "user", id: "u-1" }}); }} catch (error) {{ readCode = error.code; }}
let missingCode = null;
try {{ await resolveActorRole(rolePool(null), {{ type: "user", id: "u-missing" }}); }} catch (error) {{ missingCode = error.code; }}
console.log(JSON.stringify({{ valid, invalidCode, same, keyed, replay, adminRole, readCode, missingCode, history, order }}));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types"])
    assert result["valid"]["from_status"] == "CREATED"
    assert result["valid"]["to_status"] == "IN_PREPARATION"
    assert result["valid"]["idempotent"] is False
    assert result["invalidCode"] == "INVALID_STATE_TRANSITION"
    assert result["same"]["idempotent"] is True
    assert result["same"]["history_id"] == result["valid"]["history_id"]
    assert result["keyed"]["to_status"] == "READY"
    assert result["replay"]["idempotent"] is True
    assert result["replay"]["history_id"] == result["keyed"]["history_id"]
    assert len(result["history"]) == 2
    assert [item["to_status"] for item in result["history"]] == ["IN_PREPARATION", "READY"]
    assert result["adminRole"] == "admin"
    assert result["readCode"] == "FORBIDDEN"
    assert result["missingCode"] == "FORBIDDEN"


def test_status_history_is_chronological_and_paginated() -> None:
    script = f"""
const {{ listStatusHistory }} = await import({json.dumps(TRANSITIONS.as_uri())});
const rows = [
  {{ id: "00000000-0000-0000-0000-000000000001", order_id: "order-1", from_status: null, to_status: "CREATED", changed_by: "system", changed_by_type: "system", channel: "rappi", event_id: "evt-1", idempotency_key: null, catalog_version: 1, reason: "creation", metadata: null, occurred_at: "2026-01-01T00:00:00Z" }},
  {{ id: "00000000-0000-0000-0000-000000000002", order_id: "order-1", from_status: "CREATED", to_status: "IN_PREPARATION", changed_by: "system", changed_by_type: "system", channel: "rappi", event_id: "evt-2", idempotency_key: null, catalog_version: 1, reason: null, metadata: null, occurred_at: "2026-01-01T00:01:00Z" }},
  {{ id: "00000000-0000-0000-0000-000000000003", order_id: "order-1", from_status: "IN_PREPARATION", to_status: "READY", changed_by: "u-1", changed_by_type: "user", channel: "panel", event_id: null, idempotency_key: "k-1", catalog_version: 2, reason: "manual", metadata: null, occurred_at: "2026-01-01T00:02:00Z" }},
];
const pool = {{ query: async (sql) => {{
  if (sql.includes('SELECT 1 FROM "order"')) return {{ rows: [{{ one: 1 }}] }};
  if (sql.includes("FROM order_status_history")) return {{ rows: rows.slice(0, 3) }};
  return {{ rows: [] }};
}} }};
const first = await listStatusHistory(pool, "order-1", {{ limit: 2 }});
let badCursor = null;
try {{ await listStatusHistory(pool, "order-1", {{ limit: 2, cursor: "not-a-cursor" }}); }} catch (error) {{ badCursor = error.code; }}
console.log(JSON.stringify({{ first, badCursor }}));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types"])
    history = result["first"]
    assert [item["to_status"] for item in history["items"]] == ["CREATED", "IN_PREPARATION"]
    assert history["items"][0]["from_status"] is None
    assert history["next_cursor"]
    assert result["badCursor"] == "INVALID_CURSOR"


def test_history_query_responds_under_two_seconds_for_p95() -> None:
    script = f"""
const {{ listStatusHistory }} = await import({json.dumps(TRANSITIONS.as_uri())});
const rows = Array.from({{ length: 1000 }}, (_, index) => ({{
  id: String(index + 1).padStart(8, "0") + "-0000-0000-0000-000000000000",
  order_id: "order-1",
  from_status: index === 0 ? null : "CREATED",
  to_status: "CREATED",
  changed_by: "system",
  changed_by_type: "system",
  channel: "rappi",
  event_id: null,
  idempotency_key: null,
  catalog_version: 1,
  reason: null,
  metadata: null,
  occurred_at: new Date(1700000000000 + index * 1000).toISOString(),
}}));
const pool = {{ query: async (sql) => {{
  if (sql.includes('SELECT 1 FROM "order"')) return {{ rows: [{{ one: 1 }}] }};
  if (sql.includes("FROM order_status_history")) return {{ rows }};
  return {{ rows: [] }};
}} }};
const samples = [];
for (let iteration = 0; iteration < 20; iteration += 1) {{
  const started = performance.now();
  await listStatusHistory(pool, "order-1", {{ limit: 200 }});
  samples.push(performance.now() - started);
}}
samples.sort((left, right) => left - right);
console.log(JSON.stringify({{ median: samples[10], p95: samples[18], max: samples[19] }}));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types"])
    assert result["p95"] < 2000.0
    assert result["max"] < 2000.0


@pytest.mark.integration
async def test_who_can_change_an_order(postgres_container) -> None:
    """A revoked user keeps the authorship of what it did before."""
    async with tenant_database(postgres_container) as (connection, url):
        users = {
            name: str(await connection.fetchval(
                "INSERT INTO panel_user (email, role, password_hash, must_change_password)"
                " VALUES ($1, 'write', 'x', $2) RETURNING id", f"{name}@x.test", name == "new",
            ))
            for name in ("ana", "new")
        }
        script = f"""
const {{ resolveActorRole }} = await load("services/order-state-transitions.ts");
const pool = database({json.dumps(url)});
const out = [];
for (const id of {json.dumps([users["ana"], "ANA@x.test", users["new"], "new@x.test"])}) {{
  try {{ out.push(await resolveActorRole(pool, {{ type: "user", id }})); }}
  catch (error) {{ out.push([error.status, error.code]); }}
}}
emit(out);"""
        assert run_medusa(script) == ["write", "write"] + [[403, "PASSWORD_CHANGE_REQUIRED"]] * 2
        await connection.execute(
            "INSERT INTO order_status_history"
            " (order_id, to_status, changed_by, changed_by_type, channel, catalog_version)"
            " VALUES ('old', 'READY', $1, 'user', 'panel', 1)", users["ana"],
        )
        await connection.execute("UPDATE panel_user SET revoked_at = now()")
        assert run_medusa(script) == [[403, "FORBIDDEN"]] * 4
        author = await connection.fetchval(
            "SELECT person.email FROM order_status_history history"
            " JOIN panel_user person ON person.id::text = history.changed_by"
            " WHERE history.order_id = 'old' AND history.changed_by_type = 'user'"
        )
        assert author == "ana@x.test"
