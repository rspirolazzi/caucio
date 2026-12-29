from __future__ import annotations

import json

from tests.node_helpers import ROOT, run_node_json

CATALOG = ROOT / "apps" / "medusa-tenant" / "src" / "services" / "order-state-catalog.ts"
TRANSITIONS = ROOT / "apps" / "medusa-tenant" / "src" / "services" / "order-state-transitions.ts"


def _run(script: str) -> dict:
    return run_node_json(script, extra_args=["--experimental-strip-types"])


def test_base_catalog_edges_and_custom_operations() -> None:
    script = f"""
const {{ applyChanges }} = await import({json.dumps(CATALOG.as_uri())});
const {{ buildEdges }} = await import({json.dumps(TRANSITIONS.as_uri())});
const base = [
  {{ code: "CREATED", label_key: "order.status.created", label: null, kind: "canonical", is_terminal: false, sort_order: 1, replaces_code: null }},
  {{ code: "IN_PREPARATION", label_key: "order.status.in_preparation", label: null, kind: "canonical", is_terminal: false, sort_order: 2, replaces_code: null }},
  {{ code: "READY", label_key: "order.status.ready", label: null, kind: "canonical", is_terminal: false, sort_order: 3, replaces_code: null }},
  {{ code: "IN_TRANSIT", label_key: "order.status.in_transit", label: null, kind: "canonical", is_terminal: false, sort_order: 4, replaces_code: null }},
  {{ code: "DELIVERED", label_key: "order.status.delivered", label: null, kind: "canonical", is_terminal: true, sort_order: 5, replaces_code: null }},
  {{ code: "CANCELLED", label_key: "order.status.cancelled", label: null, kind: "canonical", is_terminal: true, sort_order: 6, replaces_code: null }},
  {{ code: "FAILED", label_key: "order.status.failed", label: null, kind: "canonical", is_terminal: true, sort_order: 7, replaces_code: null }},
];
const asStates = (definitions) => definitions.map((row) => ({{ code: row.code, label: row.label ?? row.code, kind: row.kind, is_terminal: row.is_terminal, position: row.sort_order, replaces_code: row.replaces_code }}));
const baseEdges = buildEdges(asStates(base));
const added = applyChanges(base, [{{ code: "PREPARADO", label: "Preparado", action: "add", after: "IN_PREPARATION" }}]);
const addedEdges = buildEdges(asStates(added));
const replaced = applyChanges(base, [{{ code: "LISTO", label: "Listo", action: "replace", replaces_code: "READY" }}]);
const replacedEdges = buildEdges(asStates(replaced));
const terminal = applyChanges(base, [{{ code: "RECIBIDO", label: "Recibido", action: "replace", replaces_code: "DELIVERED" }}]);
const terminalDefinition = terminal.find((row) => row.code === "RECIBIDO");
const errors = {{}};
for (const [name, change] of [
  ["created", {{ code: "X1", label: "X1", action: "replace", replaces_code: "CREATED" }}],
  ["cancelled", {{ code: "X2", label: "X2", action: "replace", replaces_code: "CANCELLED" }}],
  ["after_terminal", {{ code: "X3", label: "X3", action: "add", after: "DELIVERED" }}],
  ["duplicate", {{ code: "READY", label: "Ready", action: "add", after: "IN_PREPARATION" }}],
]) {{
  try {{ applyChanges(base, [change]); }} catch (error) {{ errors[name] = error.code; }}
}}
const customBase = applyChanges(base, [{{ code: "LISTO", label: "Listo", action: "replace", replaces_code: "READY" }}]);
try {{
  applyChanges(customBase, [{{ code: "OTRO", label: "Otro", action: "replace", replaces_code: "LISTO" }}]);
}} catch (error) {{
  errors.chain = error.code;
}}
const edgeKeys = (edges) => edges.map((edge) => `${{edge.from}}->${{edge.to}}`);
console.log(JSON.stringify({{
  baseEdges: edgeKeys(baseEdges),
  addedEdges: edgeKeys(addedEdges),
  replacedEdges: edgeKeys(replacedEdges),
  terminal: {{ code: terminalDefinition.code, is_terminal: terminalDefinition.is_terminal }},
  addedPositions: added.map((row) => `${{row.code}}:${{row.sort_order}}`),
  errors,
}}));
"""
    result = _run(script)
    assert "CREATED->IN_PREPARATION" in result["baseEdges"]
    assert "IN_TRANSIT->DELIVERED" in result["baseEdges"]
    assert "CREATED->CANCELLED" in result["baseEdges"]
    assert "CREATED->FAILED" in result["baseEdges"]
    assert "DELIVERED->CANCELLED" not in result["baseEdges"]
    assert "IN_PREPARATION->PREPARADO" in result["addedEdges"]
    assert "PREPARADO->READY" in result["addedEdges"]
    assert "READY->LISTO" not in result["replacedEdges"]
    assert "IN_PREPARATION->LISTO" in result["replacedEdges"]
    assert "LISTO->IN_TRANSIT" in result["replacedEdges"]
    assert result["terminal"] == {"code": "RECIBIDO", "is_terminal": True}
    assert result["addedPositions"].index("PREPARADO:3") >= 0
    assert result["errors"]["created"] == "STATE_REPLACEMENT_NOT_ALLOWED"
    assert result["errors"]["cancelled"] == "STATE_REPLACEMENT_NOT_ALLOWED"
    assert result["errors"]["after_terminal"] == "INVALID_STATE_CATALOG"
    assert result["errors"]["duplicate"] == "STATE_KEY_CONFLICT"
    assert result["errors"]["chain"] == "STATE_REPLACEMENT_NOT_ALLOWED"


def test_a_custom_state_can_be_removed_and_an_original_cannot() -> None:
    result = _run(f"""
const {{ applyChanges }} = await import({json.dumps(CATALOG.as_uri())});
const base = ["CREATED", "IN_PREPARATION", "READY", "IN_TRANSIT", "DELIVERED", "CANCELLED", "FAILED"]
  .map((code, index) => ({{ code, label_key: `order.status.${{code.toLowerCase()}}`, label: null,
    kind: "canonical", is_terminal: index > 3, sort_order: index + 1, replaces_code: null }}));
const remove = (code) => ({{ action: "remove", code }});
const added = applyChanges(base, [{{ code: "CUSTOM_1", label: "Control", action: "add", after: "READY" }}]);
const same = (rows) => JSON.stringify(rows) === JSON.stringify(base);
const restored = ["IN_PREPARATION", "DELIVERED"].map((original) => {{
  const replaced = applyChanges(base, [{{ code: "CUSTOM_1", label: "X", action: "replace", replaces_code: original }}]);
  return !same(replaced) && same(applyChanges(replaced, [remove("CUSTOM_1")]));
}});
const errors = [base, added].flatMap((rows) => [...base.map(({{ code }}) => code), "OTHER"].map((code) => {{
  try {{ applyChanges(rows, [remove(code)]); return null; }} catch (error) {{ return error.code; }}
}}));
console.log(JSON.stringify({{ removed: same(applyChanges(added, [remove("CUSTOM_1")])), untouched: added.length === 8, restored, errors }}));
""")
    assert result["removed"] and result["untouched"]
    assert result["restored"] == [True, True]
    assert result["errors"] == ["INVALID_STATE_CATALOG"] * 16
