from __future__ import annotations

import json

from tests.node_helpers import run_workflow_node, template_path


def _normalize(channel: str, body: dict, mapping: dict[str, str], version: str) -> dict:
    result = run_workflow_node(
        template_path(channel),
        "Normalize order",
        {"body": body},
        replacements={
            "tenant_slug": "cliente-demo",
            "channel": channel,
            "webhook_path": f"webhooks/cliente-demo/{channel}",
            "medusa_base_url": "http://medusa-backend-cliente-demo:9000",
            "medusa_credential_id": "credential-1",
            "convoy_endpoint_secret": "secret",
            "status_map": json.dumps(mapping),
            "mapping_version": version,
        },
    )[0]["json"]
    return result


def test_two_channels_use_their_own_mapping_and_version() -> None:
    rappi = _normalize(
        "rappi",
        {"event_id": "evt-rappi", "order": {"external_order_id": "R-1", "status": "in_preparation"}},
        {"in_preparation": "IN_PREPARATION", "ready": "READY"},
        "rappi-v1",
    )
    pedidosya = _normalize(
        "pedidosya",
        {"event_id": "evt-pedidosya", "order": {"external_order_id": "P-1", "status": "aceptado"}},
        {"aceptado": "IN_PREPARATION"},
        "pedidosya-v1",
    )
    assert rappi["order"]["status"] == "IN_PREPARATION"
    assert rappi["order"]["mapping_version"] == "rappi-v1"
    assert pedidosya["order"]["status"] == "IN_PREPARATION"
    assert pedidosya["order"]["mapping_version"] == "pedidosya-v1"


def test_unknown_raw_status_keeps_mapping_version_and_no_canonical_state() -> None:
    normalized = _normalize(
        "rappi",
        {"event_id": "evt-unknown", "order": {"external_order_id": "R-2", "status": "nuevo"}},
        {"ready": "READY"},
        "rappi-v2",
    )
    assert normalized["order"]["status"] is None
    assert normalized["order"]["raw_status"] == "nuevo"
    assert normalized["order"]["mapping_missing"] is True
    assert normalized["order"]["mapping_version"] == "rappi-v2"
