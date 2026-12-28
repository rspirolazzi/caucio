from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from tests.node_helpers import run_medusa
from tests.tenant_db import tenant_database

LINK = "3f0c1d7a-0d5b-4a53-9b8e-0a4a4f1d2c3b"
OTHER = "3f0c1d7a-0d5b-4a53-9b8e-0a4a4f1d2c3c"


def resolve(tokens: list, row: dict | None) -> list:
    """Resolve tokens against one stored link. Placeholders: {token}, {other}."""
    return run_medusa(f"""
const links = await load("services/notifications/tracking-links.ts");
const token = links.trackingToken("secret", {{ id: "{LINK}", version: 1 }});
const other = links.trackingToken("other-secret", {{ id: "{LINK}", version: 1 }});
const row = {json.dumps(row)};
const pool = {{ query: async (_sql, [id]) => ({{ rows: row && id === row.id ? [row] : [] }}) }};
const out = [];
for (const item of {json.dumps(tokens)}) {{
  const value = typeof item === "string" ? item.replace("{{token}}", token).replace("{{other}}", other) : item;
  out.push(await links.resolveTrackingToken(pool, "secret", value));
}}
emit(out);
""")


ROW = {"id": LINK, "order_id": "o-1", "consumer_id": "c-1", "version": 1, "active": True}


def test_the_token_is_stable_and_has_no_personal_data() -> None:
    result = run_medusa(f"""
const {{ trackingToken, trackingUrl }} = await load("services/notifications/tracking-links.ts");
const link = {{ id: "{LINK}", version: 1, active: true }};
emit({{
  tokens: [trackingToken("secret", link), trackingToken("secret", link),
           trackingToken("secret", {{ ...link, version: 2 }}), trackingToken("other", link)],
  url: trackingUrl({{ baseUrl: "https://track.example.com", slug: "demo", secret: "secret" }}, link),
}});
""")
    first, second, newer, foreign = result["tokens"]
    assert first == second
    assert len({first, newer, foreign}) == 3
    assert result["url"] == f"https://track.example.com/demo#{first}"


def test_only_the_exact_token_opens_the_link() -> None:
    good, *bad = resolve(
        ["{token}", "{other}", "{token}x", "x{token}", f"{LINK}.", LINK, "", None, ["{token}"],
         f"{LINK}." + "A" * 43, f"{OTHER}." + "A" * 43],
        ROW,
    )
    assert good == {"orderId": "o-1", "consumerId": "c-1"}
    assert bad == [None] * len(bad)


@pytest.mark.parametrize("change", [{"active": False}, {"version": 2}])
def test_a_revoked_or_expired_link_does_not_open(change) -> None:
    assert resolve(["{token}"], {**ROW, **change}) == [None]


def test_a_missing_link_does_not_open() -> None:
    assert resolve(["{token}"], None) == [None]


@pytest.mark.integration
async def test_the_link_expires_30_days_after_the_order_is_closed(postgres_container) -> None:
    async with tenant_database(postgres_container) as (connection, url):
        script = f"""
const pool = database({json.dumps(url)});
const {{ attachConsumer }} = await load("services/notifications/recipients.ts");
const {{ ensureTrackingLink }} = await load("services/notifications/tracking-links.ts");
const {{ transitionOrder, withTransaction }} = await load("services/order-state-transitions.ts");
const ensure = () => withTransaction(pool, async (client) => {{
  const consumer = await attachConsumer(client, {{ id: "old", channel: "rappi", customer: null }});
  return ensureTrackingLink(client, "old", consumer);
}});
const actor = {{ type: "system", id: "system" }};
const move = (to) => transitionOrder(pool, "old", to, {{ actor, channel: "rappi" }});
const out = [];
const step = async () => out.push([await ensure(),
  (await pool.query("SELECT expires_at FROM tracking_link")).rows[0].expires_at]);
await step();
await move("IN_TRANSIT"); await step();
await move("DELIVERED"); await step();
await pool.query("UPDATE tracking_link SET expires_at = now() - interval '1 second'"); await step();
emit(out);
"""
        opened, moving, closed, expired = run_medusa(script)
        assert opened[1] is None and moving[1] is None
        assert closed[1] is not None and closed[0]["active"]
        assert not expired[0]["active"]
        assert {item[0]["id"] for item in (opened, moving, closed, expired)} == {opened[0]["id"]}
        closed_at = await connection.fetchval(
            "SELECT occurred_at FROM order_status_history WHERE to_status = 'DELIVERED'"
        )
        expires_at = datetime.fromisoformat(closed[1])
        assert abs(expires_at - closed_at - timedelta(days=30)) < timedelta(seconds=1)
