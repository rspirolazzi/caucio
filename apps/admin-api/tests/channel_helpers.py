"""A recording `channel-gateway` and orders of real channels in a tenant."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests.integration.test_user_panel_transitions import CHANGES
from tests.user_panel import run_panel

CONFIRMED = (200, {"result": "confirmed", "notified": True})
NOT_TOLD = (200, {"result": "confirmed", "notified": False})
UNAVAILABLE = (503, {"code": "CHANNEL_UNAVAILABLE", "message": "x"})


def refused(status: str | None = None, code: str = "CHANNEL_ORDER_CHANGED") -> tuple[int, dict]:
    body = {"result": "refused", "notified": True, "raw_status": "raw", "error_code": code}
    return 200, {**body, **({"status": status} if status else {})}


class ChannelGateway:
    def __init__(self) -> None:
        self.received: list[dict] = []
        self.asked: list[str] = []
        # The first ones are used once, and the last one is repeated.
        self.replies: list[tuple] = [CONFIRMED]
        self.order: tuple[int, dict] = (200, {"raw_status": "NOT_OFFERED", "status": None})
        self.delay = 0.0
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self, status: int, body: dict, headers: dict | None = None) -> None:
                payload = json.dumps(body).encode()
                self.send_response(status)
                for name, value in {"Content-Length": len(payload), **(headers or {})}.items():
                    self.send_header(name, str(value))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self) -> None:
                gateway.asked.append(self.path)
                self._answer(*gateway.order)

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                gateway.received.append(
                    {**body, "path": self.path, "token": self.headers["X-Notifications-Token"]}
                )
                replies = gateway.replies
                reply = replies.pop(0) if len(replies) > 1 else replies[0]
                time.sleep(gateway.delay)
                self._answer(*reply)

            def log_message(self, *_args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


CHANNEL = CHANGES + """
const { POST: decideRoute } = await load("api/panel/orders/[order_id]/channel-actions/route.ts");
const { POST: retryRoute } = await load("api/panel/orders/[order_id]/channel-actions/[action_id]/retry/route.ts");
const { requestAction, retryAction } = await load("services/channel-actions/store.ts");
const { runChannelActions } = await load("services/channel-actions/dispatcher.ts");
const run = () => runChannelActions(pool);
const minutes = (value) => new Date(Date.now() + value * 60000).toISOString();
// A new order of Rappi, or of PedidosYa with who delivers it.
const rappi = (id, more = {}) => add(id, { channel_contract: "rappi-v1", created_at: minutes(0), respond_by: minutes(4),
  fulfilment: JSON.stringify({ delivery_by: "channel", minutes: { suggested: 20, min: 10, max: 40 } }), ...more });
const peya = (id, delivery_by = "merchant", more = {}) => add(id, { channel: "pedidosya", channel_contract: "pedidosya-v1",
  created_at: minutes(0), fulfilment: JSON.stringify({ delivery_by, minutes: { suggested: 25 } }), ...more });
const item = async (order_id, id, metadata = {}) => {
  await pool.query("INSERT INTO order_line_item VALUES ($1, $1, 10, $2)", [`${order_id}-${id}`, { external_item_id: id, ...metadata }]);
  await pool.query("INSERT INTO order_item (id, order_id, item_id, version, quantity) VALUES ($1, $2, $1, 1, 1)", [`${order_id}-${id}`, order_id]);
};
const want = (id, kind, more = {}, as = admin) => requestAction(pool, id, as, { kind, key: randomUUID(),
  minutes: kind === "accept" ? 20 : null, reason: null, itemIds: [], ...more });
const reject = (id, as = admin) => want(id, "reject", { reason: "OTHER" }, as);
const actions = async (id) => (await pool.query(
  "SELECT * FROM channel_action WHERE order_id = $1 ORDER BY created_at, id", [id])).rows;
const states = async (id) => (await actions(id)).map((a) => [a.kind, a.status, a.attempts, a.error_code]);
const status = async (id) => (await pool.query('SELECT canonical_status AS s FROM "order" WHERE id = $1', [id])).rows[0].s;
const authors = async (id) => (await pool.query(
  "SELECT to_status, changed_by_type, changed_by = $2 AS own, channel FROM order_status_history WHERE order_id = $1 ORDER BY occurred_at, id", [id, admin])).rows.map(Object.values);
const now = () => pool.query("UPDATE channel_action SET next_attempt_at = now() WHERE status = 'pending'");
const report = (id, to, channel = "rappi") => load("services/order-ingestion.ts").then(({ upsertIngestedOrder }) =>
  upsertIngestedOrder({ updateOrders: async () => {} }, pool, { channel, external_order_id: `R-${id}`, event_id: randomUUID(),
    status: to, raw_status: to, mapping_missing: false, partial: true, channel_contract: `${channel}-v1`, updated_at: minutes(1) }));
"""


def run_channel(url: str, gateway: ChannelGateway | None, body: str):
    return run_panel(
        url, CHANNEL + body,
        CHANNEL_GATEWAY_URL=gateway.url if gateway else "", NOTIFICATIONS_GATEWAY_TOKEN="t",
        NOTIFICATIONS_GATEWAY_URL="",
    )
