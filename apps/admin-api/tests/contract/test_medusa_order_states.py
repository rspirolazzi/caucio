from __future__ import annotations

import json

from tests.node_helpers import ROOT, run_node_json

MEDUSA_ROOT = ROOT / "apps" / "medusa-tenant"
CATALOG = MEDUSA_ROOT / "src" / "services" / "order-state-catalog.ts"


def test_order_state_contracts_are_valid() -> None:
    from openapi_spec_validator import validate
    from openapi_spec_validator.readers import read_from_filename

    for name in ("admin-order-states.openapi.yaml", "medusa-order-states.openapi.yaml"):
        spec, _ = read_from_filename(
            str(
                ROOT
                / "specs"
                / "003-order-state-management"
                / "contracts"
                / name
            )
        )
        validate(spec)


def test_medusa_state_routes_exist_and_use_internal_auth() -> None:
    files = [
        MEDUSA_ROOT / "src" / "api" / "internal" / "order-states" / "route.ts",
        MEDUSA_ROOT / "src" / "api" / "internal" / "order-states" / "versions" / "route.ts",
        MEDUSA_ROOT / "src" / "api" / "internal" / "orders" / "[id]" / "transitions" / "route.ts",
        MEDUSA_ROOT / "src" / "api" / "internal" / "orders" / "[id]" / "status-history" / "route.ts",
    ]
    for path in files:
        content = path.read_text(encoding="utf-8")
        assert "authorizeInternal" in content
    assert "createCatalogVersion" in files[0].read_text(encoding="utf-8")
    assert "transitionOrder" in files[2].read_text(encoding="utf-8")
    assert "listStatusHistory" in files[3].read_text(encoding="utf-8")


def test_create_catalog_version_is_incremental_idempotent_and_validated() -> None:
    script = f"""
const {{ createCatalogVersion }} = await import({json.dumps(CATALOG.as_uri())});
const versions = [{{ version: 1, base_version: null, is_active: true, source: "base", client_request_id: null, created_by: "system", created_at: "2026-01-01T00:00:00Z", notes: "base" }}];
const definitions = [
  {{ catalog_version: 1, code: "CREATED", label_key: "order.status.created", label: null, kind: "canonical", is_terminal: false, sort_order: 1, replaces_code: null }},
  {{ catalog_version: 1, code: "IN_PREPARATION", label_key: "order.status.in_preparation", label: null, kind: "canonical", is_terminal: false, sort_order: 2, replaces_code: null }},
  {{ catalog_version: 1, code: "READY", label_key: "order.status.ready", label: null, kind: "canonical", is_terminal: false, sort_order: 3, replaces_code: null }},
  {{ catalog_version: 1, code: "DELIVERED", label_key: "order.status.delivered", label: null, kind: "canonical", is_terminal: true, sort_order: 4, replaces_code: null }},
  {{ catalog_version: 1, code: "CANCELLED", label_key: "order.status.cancelled", label: null, kind: "canonical", is_terminal: true, sort_order: 5, replaces_code: null }},
  {{ catalog_version: 1, code: "FAILED", label_key: "order.status.failed", label: null, kind: "canonical", is_terminal: true, sort_order: 6, replaces_code: null }},
];
const transitions = [
  {{ catalog_version: 1, from_code: "CREATED", to_code: "IN_PREPARATION" }},
  {{ catalog_version: 1, from_code: "IN_PREPARATION", to_code: "READY" }},
  {{ catalog_version: 1, from_code: "READY", to_code: "DELIVERED" }},
];
const client = {{
  query: async (sql, params) => {{
    if (["BEGIN", "COMMIT", "ROLLBACK"].includes(sql)) return {{ rows: [] }};
    if (sql.includes("WHERE client_request_id")) return {{ rows: versions.filter((item) => item.client_request_id === params[0]) }};
    if (sql.includes("WHERE is_active FOR UPDATE")) return {{ rows: versions.filter((item) => item.is_active) }};
    if (sql.includes("FROM order_state_definition")) return {{ rows: definitions.filter((item) => item.catalog_version === params[0]) }};
    if (sql.includes("COALESCE(MAX(version)")) return {{ rows: [{{ next: Math.max(...versions.map((item) => item.version)) + 1 }}] }};
    if (sql.startsWith("UPDATE order_state_catalog_version")) {{
      for (const item of versions) item.is_active = false;
      return {{ rows: [] }};
    }}
    if (sql.startsWith("INSERT INTO order_state_catalog_version")) {{
      versions.push({{ version: params[0], base_version: params[1], is_active: true, source: "custom", client_request_id: params[2], created_by: params[3], created_at: "2026-01-02T00:00:00Z", notes: params[4] }});
      return {{ rows: [] }};
    }}
    if (sql.startsWith("INSERT INTO order_state_definition")) {{
      definitions.push({{ catalog_version: params[0], code: params[1], label_key: params[2], label: params[3], kind: params[4], is_terminal: params[5], sort_order: params[6], replaces_code: params[7] }});
      return {{ rows: [] }};
    }}
    if (sql.startsWith("INSERT INTO order_state_transition")) {{
      transitions.push({{ catalog_version: params[0], from_code: params[1], to_code: params[2] }});
      return {{ rows: [] }};
    }}
    return pool.query(sql, params);
  }},
  release() {{}},
}};
const pool = {{
  connect: async () => client,
  query: async (sql, params) => {{
    if (sql.includes("FROM order_state_catalog_version") && sql.includes("WHERE version")) return {{ rows: versions.filter((item) => item.version === params[0]) }};
    if (sql.includes("FROM order_state_definition")) return {{ rows: definitions.filter((item) => item.catalog_version === params[0]) }};
    if (sql.includes("FROM order_state_transition")) return {{ rows: transitions.filter((item) => item.catalog_version === params[0]) }};
    return {{ rows: [] }};
  }},
}};
const created = await createCatalogVersion(pool, {{ client_request_id: "req-1", base_version: 1, states: [{{ code: "PREPARADO", label: "Preparado", action: "add", after: "IN_PREPARATION" }}] }}, "platform");
const replay = await createCatalogVersion(pool, {{ client_request_id: "req-1", base_version: 1, states: [] }}, "platform");
let conflict = null;
try {{ await createCatalogVersion(pool, {{ client_request_id: "req-2", base_version: 1, states: [] }}, "platform"); }} catch (error) {{ conflict = error.code; }}
let invalid = null;
try {{ await createCatalogVersion(pool, {{ client_request_id: "req-3", base_version: created.catalog.version, states: [{{ code: "X", label: "X", action: "replace", replaces_code: "CREATED" }}] }}, "platform"); }} catch (error) {{ invalid = error.code; }}
console.log(JSON.stringify({{ created, replay, conflict, invalid, versions, definitions, transitions }}));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types"])
    catalog = result["created"]["catalog"]
    assert result["created"]["created"] is True
    assert catalog["version"] == 2
    assert catalog["base_version"] == 1
    assert catalog["active"] is True
    assert catalog["source"] == "custom"
    assert [state["code"] for state in catalog["states"]] == [
        "CREATED",
        "IN_PREPARATION",
        "PREPARADO",
        "READY",
        "DELIVERED",
        "CANCELLED",
        "FAILED",
    ]
    assert {"from": "IN_PREPARATION", "to": "PREPARADO"} in catalog["transitions"]
    assert result["replay"]["created"] is False
    assert result["replay"]["catalog"]["version"] == 2
    assert result["conflict"] == "STATE_CATALOG_VERSION_CONFLICT"
    assert result["invalid"] == "STATE_REPLACEMENT_NOT_ALLOWED"
    assert len(result["versions"]) == 2
    assert sum(1 for item in result["versions"] if item["is_active"]) == 1


def test_catalog_read_resolves_labels_and_edges() -> None:
    script = f"""
const {{ getCatalog, listVersions, getActiveVersion }} = await import({json.dumps(CATALOG.as_uri())});
const version = {{ version: 1, base_version: null, is_active: true, source: "base", client_request_id: null, created_by: "system", created_at: "2026-01-01T00:00:00Z", notes: "base" }};
const definitions = [
  {{ code: "CREATED", label_key: "order.status.created", label: null, kind: "canonical", is_terminal: false, sort_order: 1, replaces_code: null }},
  {{ code: "IN_PREPARATION", label_key: "order.status.in_preparation", label: null, kind: "canonical", is_terminal: false, sort_order: 2, replaces_code: null }},
  {{ code: "PREPARADO", label_key: null, label: "Preparado", kind: "custom", is_terminal: false, sort_order: 3, replaces_code: null }},
  {{ code: "CANCELLED", label_key: "order.status.cancelled", label: null, kind: "canonical", is_terminal: true, sort_order: 4, replaces_code: null }},
  {{ code: "FAILED", label_key: "order.status.failed", label: null, kind: "canonical", is_terminal: true, sort_order: 5, replaces_code: null }},
];
const transitions = [
  {{ from_code: "CREATED", to_code: "IN_PREPARATION" }},
  {{ from_code: "IN_PREPARATION", to_code: "PREPARADO" }},
  {{ from_code: "CREATED", to_code: "CANCELLED" }},
];
const pool = {{
  query: async (sql, params) => {{
    if (sql.includes("FROM order_state_catalog_version") && sql.includes("WHERE version")) return {{ rows: [version] }};
    if (sql.includes("SELECT version FROM order_state_catalog_version")) return {{ rows: [{{ version: 1 }}] }};
    if (sql.includes("FROM order_state_definition")) return {{ rows: definitions }};
    if (sql.includes("FROM order_state_transition")) return {{ rows: transitions }};
    if (sql.includes("SELECT version, base_version")) return {{ rows: [version] }};
    return {{ rows: [] }};
  }},
}};
const catalog = await getCatalog(pool, 1);
const active = await getActiveVersion(pool);
const versions = await listVersions(pool);
console.log(JSON.stringify({{ catalog, active, versions }}));
"""
    result = run_node_json(script, extra_args=["--experimental-strip-types"])
    catalog = result["catalog"]
    assert catalog["version"] == 1
    assert catalog["source"] == "base"
    labels = {state["code"]: state["label"] for state in catalog["states"]}
    assert labels["CREATED"] == "Creado"
    assert labels["PREPARADO"] == "Preparado"
    assert labels["IN_PREPARATION"] == "En preparación"
    assert {"from": "IN_PREPARATION", "to": "PREPARADO"} in catalog["transitions"]
    assert len(catalog["states"]) == 5
    assert result["active"] == 1
    assert result["versions"]["items"][0]["version"] == 1
