from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest

from admin_api.domain.channels import Channel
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
    # The next node needs the original body.
    assert "data" in correct[0]["binary"]
    wrong = run_workflow_node(
        template_path(CHANNEL),
        "Validate tenant",
        {"webhookUrl": f"https://n8n.example/webhook/webhooks/{TENANT}/pedidosya", "params": {}},
        replacements=replacements(),
    )
    assert wrong[0]["json"]["path_valid"] is False


# As Convoy signs it, and the same body with spaces, as a channel may send it.
SIGNED = (
    r'{"event_id":"Ñ \u00f1 \/ </b> & \"a , b\" \\","items":[{"qty":2.0}],"total":184.10,"id":9007199254740993}'
)
SPACED = SIGNED.replace('":', '" :\t').replace(',"', ',\r\n  "')


def sign(body: str, *, timestamp: int | None = None) -> str:
    material = body if timestamp is None else f"{timestamp},{body}"
    digest = hmac.new(ENDPOINT_SECRET.encode(), material.encode(), hashlib.sha256).hexdigest()
    return f"sha256={digest}" if timestamp is None else f"t={timestamp},v1={digest}"


def accepts(raw: str, signature: str, channel: str = CHANNEL) -> bool:
    result = run_workflow_node(
        template_path(channel),
        "Verify Convoy signature",
        {"body": json.loads(raw), "headers": {"x-convoy-signature": signature}},
        replacements=replacements(),
        raw_body=raw.encode(),
    )
    return result[0]["json"]["signature_valid"]


@pytest.mark.parametrize("channel", [item.value for item in Channel])
def test_signature_of_the_original_body(channel: str) -> None:
    signature = sign(SIGNED, timestamp=int(time.time()))
    assert accepts(SIGNED, signature, channel)
    assert accepts(SPACED, signature, channel)


def test_rejected_signatures() -> None:
    now = int(time.time())
    signature = sign(SIGNED, timestamp=now)
    assert accepts(SIGNED, sign(SIGNED))
    assert not accepts(SIGNED.replace("184.10", "984.10"), signature)
    # A space inside a string is part of the data.
    assert not accepts(SIGNED.replace("a , b", "a, b"), signature)
    assert not accepts(SIGNED, sign(SIGNED, timestamp=now - 400))
    assert not accepts(SIGNED, "sha256=deadbeef")
    assert not accepts(SIGNED, "")


def test_order_of_the_nodes() -> None:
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
