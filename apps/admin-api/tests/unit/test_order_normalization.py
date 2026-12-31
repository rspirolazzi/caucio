from __future__ import annotations

from admin_api.domain.channels import Channel
from admin_api.services.ingestion.channel_profiles import TEST_FORMAT, get_channel_profile
from tests.node_helpers import run_workflow_node, template_path


def _normalize(body: dict) -> dict:
    result = run_workflow_node(
        template_path("rappi"),
        "Normalize order",
        {"body": body},
        replacements={
            "tenant_slug": "cliente-demo",
            "channel": "rappi",
            "webhook_path": "webhooks/cliente-demo/rappi",
            "medusa_base_url": "http://medusa-backend-cliente-demo:9000",
            "medusa_credential_id": "credential-1",
            "convoy_endpoint_secret": "secret",
        },
    )
    return result[0]["json"]


def test_profile_documents_status_map_and_required_fields() -> None:
    profile = get_channel_profile(Channel.RAPPI, TEST_FORMAT)
    assert profile.verifier_header == "X-Test-Signature"
    assert profile.verifier_hash == "sha256"
    assert profile.verifier_encoding == "hex"
    assert profile.status_map["ready"] == "READY"
    assert "external_order_id" in " ".join(profile.required_fields)
    assert profile.n8n_template == "rappi.json"


def test_normalization_maps_common_order_and_unknown_status() -> None:
    mapped = _normalize(
        {
            "event_id": "evt-1",
            "order": {
                "external_order_id": "R-1",
                "status": "delivered",
                "customer": {"email": "buyer@example.test"},
                "items": [{"title": "Pizza", "quantity": 2}],
                "total": 25.5,
                "currency": "ars",
                "created_at": "2026-01-01T10:00:00Z",
                "updated_at": "2026-01-01T11:00:00Z",
            },
        }
    )
    assert mapped["valid"] is True
    order = mapped["order"]
    assert order["channel"] == "rappi"
    assert order["external_order_id"] == "R-1"
    assert order["status"] == "DELIVERED"
    assert order["raw_status"] == "delivered"
    assert order["mapping_missing"] is False
    assert order["mapping_version"] == "test-v1"
    assert order["total"] == 25.5
    assert order["currency"] == "ars"

    unknown = _normalize(
        {
            "event_id": "evt-2",
            "order": {"external_order_id": "R-2", "status": "super_new_status"},
        }
    )
    assert unknown["valid"] is True
    assert unknown["order"]["status"] is None
    assert unknown["order"]["raw_status"] == "super_new_status"
    assert unknown["order"]["mapping_missing"] is True


def test_normalization_rejects_missing_external_order_id_and_keeps_optional_fields() -> None:
    missing = _normalize({"event_id": "evt-3", "order": {"status": "created"}})
    assert missing["valid"] is False
    assert "external_order_id" in missing["reason"]
    minimal = _normalize(
        {
            "event_id": "evt-4",
            "order": {"external_order_id": "R-4", "status": "created"},
        }
    )
    assert minimal["valid"] is True
    assert minimal["order"]["customer"] is None
    assert minimal["order"]["items"] == []
    assert minimal["order"]["total"] is None
