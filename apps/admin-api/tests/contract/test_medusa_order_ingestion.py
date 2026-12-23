from __future__ import annotations

import json

import pytest

from tests.node_helpers import ROOT, run_node_json

MEDUSA_ROOT = ROOT / "apps" / "medusa-tenant"


def test_medusa_order_service_upsert_and_alert_contract() -> None:
    service = (MEDUSA_ROOT / "src" / "services" / "order-ingestion.ts").as_uri()
    script = f"""
const {{ upsertIngestedOrder, listMappingAlerts }} = await import({json.dumps(service)});
const calls = [];
const created = [];
const updated = [];
const state = {{ existing: false, canonical: "CREATED" }};
const pool = {{
  query: async (sql, params) => {{
    calls.push({{ sql, params }});
    if (sql.startsWith("SELECT")) return {{ rows: state.existing ? [{{ id: "order-existing" }}] : [] }};
    if (sql.startsWith("UPDATE")) return {{ rows: [{{ canonical_status: state.canonical }}] }};
    if (sql.startsWith("INSERT")) return {{ rows: [{{ id: "alert-1" }}] }};
    return {{ rows: [] }};
  }},
}};
const orderService = {{
  createOrders: async (data) => {{ created.push(data); return {{ id: "order-new" }}; }},
  updateOrders: async (id, data) => {{ updated.push({{ id, data }}); return {{ id }}; }},
}};
const payload = {{
  event_id: "evt-1", channel: "rappi", external_order_id: "R-1",
  raw_status: "unknown", mapping_missing: true, status: null,
  customer: {{ email: "buyer@example.test" }},
  items: [{{ external_item_id: "i-1", title: "Pizza", quantity: 1, unit_price: 10 }}],
  total: 10, currency: "ars",
}};
const createdResult = await upsertIngestedOrder(orderService, pool, payload);
state.existing = true;
state.canonical = "CREATED";
const updatePayload = {{ ...payload, event_id: "evt-2", raw_status: "ready", mapping_missing: false }};
const updateResult = await upsertIngestedOrder(orderService, pool, updatePayload);
const alertPool = {{ query: async () => ({{ rows: [{{ id: "a-1", order_id: "o-1", channel: "rappi", external_order_id: "R-1", event_id: "evt-1", raw_status: "unknown", canonical_status: "CREATED", detected_at: "2026-01-01T00:00:00Z", resolved_at: null }}] }}) }};
const alerts = await listMappingAlerts(alertPool, {{ channel: "rappi", resolved: false, limit: 10 }});
console.log(JSON.stringify({{ createdResult, updateResult, calls, created, updated, alerts }}));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types"])
    assert result["createdResult"]["created"] is True
    assert result["createdResult"]["mapping_alert_id"] == "alert-1"
    assert result["createdResult"]["status"] == "CREATED"
    assert result["updateResult"]["updated"] is True
    assert len(result["created"]) == 1
    assert result["created"][0]["currency_code"] == "ars"
    assert result["created"][0]["items"][0]["title"] == "Pizza"
    assert result["updated"][0]["id"] == "order-existing"
    update_sql = next(call["sql"] for call in result["calls"] if call["sql"].startswith("UPDATE"))
    assert "COALESCE(canonical_status, 'CREATED')" in update_sql
    assert "COALESCE($9, canonical_status)" in update_sql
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
