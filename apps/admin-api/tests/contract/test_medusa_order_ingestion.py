from __future__ import annotations

import json

import pytest

from tests.node_helpers import ROOT, run_node_json

MEDUSA_ROOT = ROOT / "apps" / "medusa-tenant"


def test_medusa_order_service_upsert_catalog_and_history_contract() -> None:
    service = (MEDUSA_ROOT / "src" / "services" / "order-ingestion.ts").as_uri()
    script = f"""
const {{ upsertIngestedOrder, listMappingAlerts }} = await import({json.dumps(service)});
const flow = ["CREATED", "IN_PREPARATION", "READY", "IN_TRANSIT", "DELIVERED", "CANCELLED", "FAILED"]
  .map((code, index) => ({{ code, sort_order: index + 1, is_terminal: index > 3, replaces_code: null }}));
const state = {{ existing: false, canonical: "CREATED", version: 1, mappingVersion: null }};
const history = [];
const created = [];
const updated = [];
const addedItems = [];
const pool = {{
  query: async (sql, params) => {{
    if (sql.includes('FROM "order"') && sql.includes('WHERE channel = $1')) {{
      return {{ rows: state.existing ? [{{ id: "order-existing", canonical_status: state.canonical, state_catalog_version: state.version }}] : [] }};
    }}
    if (sql.includes('SELECT version FROM order_state_catalog_version')) return {{ rows: [{{ version: 1 }}] }};
    if (sql.includes('FROM order_state_definition')) return {{ rows: flow }};
    if (sql.includes('SELECT canonical_status, state_catalog_version, mapping_version')) {{
      return {{ rows: [{{ canonical_status: state.canonical, state_catalog_version: state.version, mapping_version: state.mappingVersion }}] }};
    }}
    if (sql.startsWith('INSERT INTO order_ingestion_alert')) return {{ rows: [{{ id: "alert-1" }}] }};
    return {{ rows: [] }};
  }},
  connect: async () => ({{
    query: async (sql, params) => {{
      if (["BEGIN", "COMMIT", "ROLLBACK"].includes(sql)) return {{ rows: [] }};
      if (sql.includes('FROM "order"') && sql.includes('FOR UPDATE')) {{
        return {{ rows: [{{ id: state.existing ? "order-existing" : "order-new", canonical_status: state.canonical, state_catalog_version: state.version, channel: "rappi" }}] }};
      }}
      if (sql.startsWith('UPDATE "order"')) {{
        if (sql.includes('SET canonical_status = $1, updated_at = NOW()')) {{
          state.canonical = params[0];
        }} else {{
          if (params[7]) state.canonical = "CREATED";
          if (params[7]) state.version = params[8];
          state.mappingVersion = params[12];
        }}
        return {{ rows: [] }};
      }}
      if (sql.includes("VALUES ($1, NULL, 'CREATED'")) {{
        const row = {{ id: "history-creation", order_id: params[0], from_status: null, to_status: "CREATED", changed_by: "system", changed_by_type: "system", channel: params[1], event_id: params[2], idempotency_key: null, catalog_version: params[3], reason: "creation", metadata: null, occurred_at: new Date().toISOString() }};
        if (!history.some((item) => item.id === row.id)) history.push(row);
        return {{ rows: [{{ id: row.id }}] }};
      }}
      if (sql.startsWith('INSERT INTO order_status_history') && sql.includes('RETURNING *')) {{
        const row = {{ id: `history-${{history.length + 1}}`, order_id: params[0], from_status: params[1], to_status: params[2], changed_by: params[3], changed_by_type: params[4], channel: params[5], event_id: params[6], idempotency_key: params[7], catalog_version: params[8], reason: params[9], metadata: null, occurred_at: new Date().toISOString() }};
        history.push(row);
        return {{ rows: [row] }};
      }}
      if (sql.startsWith('SELECT * FROM order_status_history') && sql.includes('idempotency_key')) return {{ rows: [] }};
      if (sql.startsWith('SELECT * FROM order_status_history') && sql.includes('event_id')) {{
        const row = history.find((item) => item.order_id === params[0] && item.event_id === params[1] && item.to_status === params[2]);
        return {{ rows: row ? [row] : [] }};
      }}
      if (sql.startsWith('SELECT * FROM order_status_history')) {{
        const row = history.filter((item) => item.order_id === params[0]).at(-1);
        return {{ rows: row ? [row] : [] }};
      }}
      if (sql.startsWith('SELECT id FROM order_status_history')) return {{ rows: [] }};
      return {{ rows: [] }};
    }},
    release() {{}},
  }}),
}};
const orderService = {{
  createOrders: async (data) => {{ created.push(data); return {{ id: "order-new" }}; }},
  updateOrders: async (id, data) => {{ updated.push({{ id, data }}); return {{ id }}; }},
  createOrderLineItems: async (id, items) => {{ addedItems.push(...items); }},
}};
const payload = {{
  event_id: "evt-1", channel: "rappi", external_order_id: "R-1",
  raw_status: "unknown", mapping_missing: true, status: null, mapping_version: "test-v1",
  customer: {{ email: "buyer@example.test" }},
  items: [{{ external_item_id: "i-1", title: "Pizza", quantity: 1, unit_price: 10 }}],
  total: 10, currency: "ars",
}};
const createdResult = await upsertIngestedOrder(orderService, pool, payload);
state.existing = true;
const updatePayload = {{ ...payload, event_id: "evt-2", raw_status: "in_preparation", mapping_missing: false, status: "IN_PREPARATION" }};
const updateResult = await upsertIngestedOrder(orderService, pool, updatePayload);
state.existing = false;
state.canonical = "CREATED";
const readyPayload = {{ ...payload, event_id: "evt-ready", external_order_id: "R-READY", status: "READY", mapping_missing: false }};
const readyResult = await upsertIngestedOrder(orderService, pool, readyPayload);
const invalidPayload = {{ ...readyPayload, event_id: "evt-invalid", external_order_id: "R-INVALID", status: "PACKED" }};
let invalidCode = null;
try {{
  await upsertIngestedOrder(orderService, pool, invalidPayload);
}} catch (error) {{
  invalidCode = error.code;
}}
const alertPool = {{ query: async () => ({{ rows: [{{ id: "a-1", order_id: "o-1", channel: "rappi", external_order_id: "R-1", event_id: "evt-1", raw_status: "unknown", canonical_status: "CREATED", detected_at: "2026-01-01T00:00:00Z", resolved_at: null }}] }}) }};
const alerts = await listMappingAlerts(alertPool, {{ channel: "rappi", resolved: false, limit: 10 }});
console.log(JSON.stringify({{ createdResult, updateResult, readyResult, invalidCode, history, created, updated, addedItems, alerts }}));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types"])
    assert result["createdResult"]["created"] is True
    assert result["createdResult"]["status"] == "CREATED"
    assert result["createdResult"]["state_catalog_version"] == 1
    assert result["createdResult"]["mapping_version"] == "test-v1"
    assert result["createdResult"]["mapping_alert_id"] == "alert-1"
    assert result["updateResult"]["updated"] is True
    assert result["updateResult"]["status"] == "IN_PREPARATION"
    assert [result[name]["status_applied"] for name in ("createdResult", "updateResult")] == [
        False, True,
    ]
    # Medusa learns about the order late: the channel already passed the first steps.
    assert (result["readyResult"]["status"], result["readyResult"]["status_applied"]) == (
        "READY", True,
    )
    assert result["invalidCode"] == "INVALID_STATE_TRANSITION"
    # The rejected one leaves no order behind.
    assert len(result["created"]) == 2
    assert result["created"][0]["currency_code"] == "ars"
    assert result["created"][0]["items"][0]["title"] == "Pizza"
    assert result["updated"][0]["id"] == "order-existing"
    # The Order module does not accept items in updateOrders.
    assert "items" not in result["updated"][0]["data"]
    assert [item["title"] for item in result["addedItems"]] == ["Pizza"]
    assert [entry["to_status"] for entry in result["history"]] == [
        "CREATED", "IN_PREPARATION", "READY",
    ]
    assert result["alerts"][0]["canonical_status"] == "CREATED"


def test_medusa_internal_auth_rejects_missing_or_wrong_token() -> None:
    module = (MEDUSA_ROOT / "src" / "lib" / "internal-auth.ts").as_uri()
    script = f"""
process.env.MEDUSA_INTERNAL_TOKEN = "tenant-token";
const {{ authorizeInternal }} = await import({json.dumps(module)});
function makeResponse() {{
  return {{ code: 200, body: null, status(value) {{ this.code = value; return this; }}, json(value) {{ this.body = value; return this; }} }};
}}
const good = makeResponse();
const ok = authorizeInternal({{ headers: {{ "x-internal-token": "tenant-token" }} }}, good);
const bad = makeResponse();
const rejected = authorizeInternal({{ headers: {{ "x-internal-token": "wrong" }} }}, bad);
console.log(JSON.stringify({{ ok, rejected, good, bad }}));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types"])
    assert result["ok"] is True
    assert result["rejected"] is False
    assert result["bad"]["code"] == 401
    assert "tenant-token" not in json.dumps(result["bad"])


def test_medusa_route_contract_and_openapi() -> None:
    order_route = (MEDUSA_ROOT / "src" / "api" / "internal" / "orders" / "route.ts").read_text(
        encoding="utf-8"
    )
    alerts_route = (
        MEDUSA_ROOT / "src" / "api" / "internal" / "orders" / "alerts" / "route.ts"
    ).read_text(encoding="utf-8")
    assert "POST" in order_route
    assert "authorizeInternal" in order_route
    assert "upsertIngestedOrder" in order_route
    assert "201" in order_route and "200" in order_route
    assert "status(422)" in order_route
    assert "GET" in alerts_route
    assert "listMappingAlerts" in alerts_route

    validator = pytest.importorskip("openapi_spec_validator")
    contract = (
        ROOT / "specs" / "002-webhook-ingestion" / "contracts" / "medusa-order-ingestion.openapi.yaml"
    )
    validator.validate_spec(
        __import__("yaml").safe_load(contract.read_text(encoding="utf-8"))
    )
