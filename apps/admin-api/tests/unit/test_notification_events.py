from __future__ import annotations

import json

import pytest

from tests.node_helpers import ROOT, run_node_json

SERVICES = ROOT / "apps" / "medusa-tenant" / "src" / "services"
ARGS = ["--experimental-strip-types", "--input-type=module"]


def _run(body: str) -> dict:
    return run_node_json(
        f"""
const t = await import({json.dumps((SERVICES / "order-state-transitions.ts").as_uri())});
const events = [];
const history = [];
let conflict = false;
const client = {{ query: async (sql, params) => {{
  if (sql.includes("INSERT INTO notification_event")) {{ events.push(params); return {{ rows: [] }}; }}
  if (sql.includes("INSERT INTO order_status_history")) {{
    if (conflict) return {{ rows: [] }};
    const row = {{ id: `h-${{history.length + 1}}`, order_id: params[0], from_status: params[1], to_status: params[2],
      changed_by: "system", changed_by_type: "system", channel: "rappi", event_id: null, idempotency_key: params[7],
      catalog_version: 2, occurred_at: new Date("2026-01-01T00:00:00Z") }};
    history.push(row);
    return {{ rows: [row] }};
  }}
  if (sql.includes("FROM order_state_transition")) return {{ rows: params[2] === "FORBIDDEN" ? [] : [{{}}] }};
  if (sql.includes("idempotency_key = $2")) return {{ rows: history.filter((h) => h.idempotency_key === params[1]) }};
  if (sql.includes("ORDER BY occurred_at DESC")) return {{ rows: history.slice(-1) }};
  return {{ rows: [] }};
}} }};
const order = (status) => ({{ id: "o-1", canonical_status: status, state_catalog_version: 2, channel: "rappi" }});
const options = {{ actor: {{ type: "system", id: "system" }}, channel: "panel" }};
{body}
""",
        extra_args=ARGS,
    )


@pytest.mark.parametrize(
    ("to_status", "expected"),
    [
        ("IN_PREPARATION", "order.status_changed"),
        ("FAILED", "order.status_changed"),
        ("CUSTOM_STATE", "order.status_changed"),
        ("CANCELLED", "order.cancelled"),
    ],
)
def test_transition_event_type(to_status: str, expected: str) -> None:
    result = _run(
        f"""await t.applyTransitionWithClient(client, order("CREATED"), {json.dumps(to_status)}, options);
console.log(JSON.stringify({{ events }}));"""
    )
    assert result["events"] == [
        [expected, "history:h-1", "o-1", "CREATED", to_status, 2, '{"sales_channel":"rappi"}',
         "2026-01-01T00:00:00.000Z", ["admin", "write"], None]
    ]


def test_creation_event_only_when_history_is_new() -> None:
    result = _run(
        """await t.insertCreationHistory(client, order("CREATED"), { channel: "rappi", eventId: "e-1" });
conflict = true;
await t.insertCreationHistory(client, order("CREATED"), { channel: "rappi", eventId: "e-1" });
console.log(JSON.stringify({ events }));"""
    )
    assert [event[0] for event in result["events"]] == ["order.created"]


def test_idempotent_and_rejected_transitions_have_no_event() -> None:
    result = _run(
        """const keyed = { ...options, idempotencyKey: "k-1" };
await t.applyTransitionWithClient(client, order("CREATED"), "READY", keyed);
await t.applyTransitionWithClient(client, order("READY"), "READY", keyed);
await t.applyTransitionWithClient(client, order("READY"), "READY", options);
let code = null;
try { await t.applyTransitionWithClient(client, order("READY"), "FORBIDDEN", options); } catch (e) { code = e.code; }
console.log(JSON.stringify({ events, code }));"""
    )
    assert len(result["events"]) == 1
    assert result["code"] == "INVALID_STATE_TRANSITION"


def test_event_failure_reaches_the_caller_so_the_transaction_reverts() -> None:
    result = _run(
        """const log = [];
const failing = { query: async (sql, params) => {
  if (["BEGIN", "COMMIT", "ROLLBACK"].includes(sql)) { log.push(sql); return { rows: [] }; }
  if (sql.includes("INSERT INTO notification_event")) throw new Error("event failed");
  return client.query(sql, params);
}, release: () => {} };
let error = null;
try {
  await t.withTransaction({ connect: async () => failing }, (c) => t.applyTransitionWithClient(c, order("CREATED"), "READY", options));
} catch (e) { error = e.message; }
console.log(JSON.stringify({ log, error }));"""
    )
    assert result == {"log": ["BEGIN", "ROLLBACK"], "error": "event failed"}
