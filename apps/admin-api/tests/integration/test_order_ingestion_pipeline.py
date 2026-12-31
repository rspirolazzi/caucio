from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from tests.node_helpers import run_workflow_node, template_path

TENANT = "cliente-demo"
CHANNEL = "rappi"
ENDPOINT_SECRET = "pipeline-secret"


def _replacements() -> dict[str, str]:
    return {
        "tenant_slug": TENANT,
        "channel": CHANNEL,
        "webhook_path": f"webhooks/{TENANT}/{CHANNEL}",
        "medusa_base_url": f"http://medusa-backend-{TENANT}:9000",
        "medusa_credential_id": "credential-1",
        "convoy_endpoint_secret": ENDPOINT_SECRET,
    }


@pytest.mark.asyncio
async def test_signed_webhook_reaches_workflow_and_persists_one_order(fake_stack) -> None:
    payload = {
        "event_id": "evt-1",
        "order": {
            "external_order_id": "R-1",
            "status": "ready",
            "customer": {"email": "buyer@example.test"},
            "items": [{"title": "Pizza", "quantity": 1, "unit_price": 10}],
            "total": 10,
            "currency": "ars",
        },
    }
    raw = json.dumps(payload, separators=(",", ":"))
    signature = hmac.new(
        ENDPOINT_SECRET.encode(), raw.encode(), hashlib.sha256
    ).hexdigest()
    path = run_workflow_node(
        template_path(CHANNEL),
        "Validate tenant",
        {
            "webhookUrl": f"https://n8n.example/webhook/webhooks/{TENANT}/{CHANNEL}",
            "params": {},
        },
        replacements=_replacements(),
    )
    assert path[0]["json"]["path_valid"] is True
    verified = run_workflow_node(
        template_path(CHANNEL),
        "Verify Convoy signature",
        {"body": payload, "headers": {"x-convoy-signature": f"sha256={signature}"}},
        replacements=_replacements(),
        raw_body=raw.encode(),
    )
    assert verified[0]["json"]["signature_valid"] is True
    normalized = run_workflow_node(
        template_path(CHANNEL),
        "Normalize order",
        {"body": raw},
        replacements=_replacements(),
    )[0]["json"]
    assert normalized["valid"] is True

    first = await fake_stack.medusa.upsert_order("tenant-1", normalized["order"])
    second = await fake_stack.medusa.upsert_order(
        "tenant-1", {**normalized["order"], "event_id": "evt-update", "status": "DELIVERED"}
    )
    assert first["id"] == second["id"]
    orders = fake_stack.state.medusa_orders["tenant-1"]
    assert len(orders) == 1
    assert orders[0]["status"] == "DELIVERED"
    assert orders[0]["channel"] == "rappi"
    assert orders[0]["external_order_id"] == "R-1"
