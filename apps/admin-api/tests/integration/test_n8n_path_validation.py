from __future__ import annotations

import hashlib
import hmac
import json
import time

from tests.node_helpers import run_workflow_node, template_path

TENANT = "cliente-demo"
CHANNEL = "rappi"
ENDPOINT_SECRET = "endpoint-secret-for-test"


def replacements() -> dict[str, str]:
    return {
        "tenant_slug": TENANT,
        "channel": CHANNEL,
        "webhook_path": f"webhooks/{TENANT}/{CHANNEL}",
        "medusa_base_url": f"http://medusa-backend-{TENANT}:9000",
        "medusa_credential_id": "credential-1",
        "convoy_endpoint_secret": ENDPOINT_SECRET,
    }


def test_n8n_first_node_accepts_only_matching_tenant_channel() -> None:
    correct = run_workflow_node(
        template_path(CHANNEL),
        "Validate tenant",
        {"webhookUrl": f"https://n8n.example/webhook/webhooks/{TENANT}/{CHANNEL}", "params": {}},
        replacements=replacements(),
    )
    assert correct[0]["json"]["path_valid"] is True
    wrong = run_workflow_node(
        template_path(CHANNEL),
        "Validate tenant",
        {"webhookUrl": f"https://n8n.example/webhook/webhooks/{TENANT}/pedidosya", "params": {}},
        replacements=replacements(),
    )
    assert wrong[0]["json"]["path_valid"] is False


def test_n8n_convoy_signature_is_checked_before_medusa_call() -> None:
    body = json.dumps({"event_id": "evt-1", "order": {"external_order_id": "R-1"}})
    signature = hmac.new(
        ENDPOINT_SECRET.encode(), body.encode(), hashlib.sha256
    ).hexdigest()
    valid = run_workflow_node(
        template_path(CHANNEL),
        "Verify Convoy signature",
        {
            "body": body,
            "headers": {"x-convoy-signature": f"sha256={signature}"},
        },
        replacements=replacements(),
    )
    assert valid[0]["json"]["signature_valid"] is True
    invalid = run_workflow_node(
        template_path(CHANNEL),
        "Verify Convoy signature",
        {
            "body": body,
            "headers": {"x-convoy-signature": "sha256=deadbeef"},
        },
        replacements=replacements(),
    )
    assert invalid[0]["json"]["signature_valid"] is False

    timestamp = str(int(time.time()))
    advanced_signature = hmac.new(
        ENDPOINT_SECRET.encode(), f"{timestamp},{body}".encode(), hashlib.sha256
    ).hexdigest()
    advanced = run_workflow_node(
        template_path(CHANNEL),
        "Verify Convoy signature",
        {
            "body": body,
            "headers": {
                "x-convoy-signature": f"t={timestamp},v1={advanced_signature}"
            },
        },
        replacements=replacements(),
    )
    assert advanced[0]["json"]["signature_valid"] is True
    stale = run_workflow_node(
        template_path(CHANNEL),
        "Verify Convoy signature",
        {
            "body": body,
            "headers": {
                "x-convoy-signature": "t=1700000000,v1=deadbeef"
            },
        },
        replacements=replacements(),
    )
    assert stale[0]["json"]["signature_valid"] is False

    workflow = json.loads(template_path(CHANNEL).read_text(encoding="utf-8"))
    nodes = {node["name"]: node for node in workflow["nodes"]}
    assert nodes["Respond 403"]["parameters"]["options"]["responseCode"] == 403
    assert nodes["Respond 400"]["parameters"]["options"]["responseCode"] == 400
    assert workflow["connections"]["IF signature valid"]["main"][0][0]["node"] == (
        "Normalize order"
    )
    assert workflow["connections"]["Normalize order"]["main"][0][0]["node"] == (
        "IF order valid"
    )
    assert nodes["Upsert Medusa"]["onError"] == "continueErrorOutput"
    assert nodes["Respond 500"]["parameters"]["options"]["responseCode"] == 500
    assert workflow["connections"]["Upsert Medusa"]["main"][1][0]["node"] == "Respond 500"
