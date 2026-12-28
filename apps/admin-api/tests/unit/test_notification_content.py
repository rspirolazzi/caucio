from __future__ import annotations

import json

import pytest

from tests.node_helpers import run_medusa

URL = "http://track.localhost/demo#token"
BASE = {
    "eventType": "order.status_changed", "channel": "email", "merchantName": "Pizzería Uno",
    "orderReference": "R-100", "statusLabel": "En preparación", "trackingUrl": URL,
}


def contents(*changes: dict) -> list[dict]:
    return run_medusa(f"""
const {{ orderContent }} = await load("services/notifications/content.ts");
emit({json.dumps([{**BASE, **change} for change in changes])}.map(orderContent));
""")


def test_every_message_names_the_merchant_the_order_and_the_state() -> None:
    email, sms, inbox, cancelled, created = contents(
        {}, {"channel": "sms"}, {"channel": "in_app"},
        {"eventType": "order.cancelled"}, {"eventType": "order.created"},
    )
    for content in (email, sms, inbox):
        assert "Pizzería Uno" in content["body"] and "R-100" in content["body"]
        assert "En preparación" in content["body"]
        assert content["subject"] == "Tu pedido R-100: En preparación"
        assert content["action_url"] == URL
    assert f'<a href="{URL}">Ver el pedido</a>' in email["body"]
    assert sms["body"].endswith(f"Ver el pedido: {URL}")
    assert URL not in inbox["body"]
    assert "cancelado" in cancelled["subject"] and "Pizzería Uno" in cancelled["body"]
    assert "Recibimos" in created["subject"]


def test_values_are_escaped_only_in_email() -> None:
    hostile = {"merchantName": '<img src=x onerror="a">', "orderReference": "A&B"}
    email, sms = contents(hostile, {**hostile, "channel": "sms"})
    assert "<img" not in email["body"]
    assert "&lt;img src=x onerror=&quot;a&quot;&gt;" in email["body"]
    assert "A&amp;B" in email["body"]
    assert "A&B" in sms["body"] and '<img src=x onerror="a">' in sms["body"]


def test_values_cannot_add_lines_or_placeholders() -> None:
    [content] = contents({"orderReference": "R\r\nBcc: x@example.com", "merchantName": "{status}"})
    assert "\n" not in content["subject"] and "\r" not in content["subject"]
    assert "{status}" in content["body"]


def test_limits_of_the_gateway_and_missing_link() -> None:
    long, no_link = contents(
        {"merchantName": "<" * 5000, "orderReference": "9" * 500}, {"trackingUrl": None}
    )
    assert len(long["subject"]) <= 200
    # Escaping multiplies the length, and the whole markup must still be there.
    assert long["body"].endswith("</a></p>")
    assert "action_url" not in no_link and "href" not in no_link["body"]


@pytest.mark.parametrize("channel", ["email", "sms", "telegram", "in_app"])
def test_body_fits_the_contract(channel) -> None:
    [content] = contents({"merchantName": "<" * 5000, "channel": channel})
    assert len(content["body"]) <= 4000


def test_labels_come_from_the_version_of_the_catalog() -> None:
    labels = run_medusa("""
const { loadStateLabels } = await load("services/order-state-catalog.ts");
const rows = {
  1: [{ code: "READY", label_key: "order.status.ready", label: null, kind: "canonical" }],
  2: [{ code: "READY", label_key: "order.status.ready", label: null, kind: "canonical" },
      { code: "PACKED", label_key: null, label: "Empaquetado", kind: "custom" }],
};
const client = { query: async (_sql, [version]) => ({ rows: rows[version] }) };
emit(await Promise.all([1, 2].map(async (v) => Object.fromEntries(await loadStateLabels(client, v)))));
""")
    assert "PACKED" not in labels[0]
    assert labels[1]["PACKED"] == "Empaquetado"
    assert labels[1]["READY"] == labels[0]["READY"] and labels[0]["READY"] != "READY"
