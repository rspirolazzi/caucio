"""A recording gateway and a tenant that runs the real dispatcher."""

from __future__ import annotations

import json
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests.node_helpers import run_medusa

GATEWAY_DOWN = "http://127.0.0.1:9/internal/notifications"


class Gateway:
    def __init__(self) -> None:
        self.deliveries: list[dict] = []
        self.reply: tuple[int, dict] = (202, {"transaction_id": "t"})
        self.online = False
        # Result of every attempt. None means that the gateway does not know it.
        self.result: dict | None = {"status": "pending"}
        # Overrides `reply` for one channel.
        self.channel_replies: dict[str, tuple[int, dict]] = {}
        self.delay = 0.0
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self, status: int, body: dict) -> None:
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self) -> None:
                if "/attempts/" not in self.path:
                    self._answer(200, {"online": gateway.online})
                elif gateway.result is None:
                    self._answer(404, {"code": "DELIVERY_NOT_FOUND", "message": "x"})
                else:
                    self._answer(200, gateway.result)

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                delivery = json.loads(raw)
                gateway.deliveries.append(delivery)
                time.sleep(gateway.delay)
                self._answer(*gateway.channel_replies.get(delivery["channel"], gateway.reply))

            def log_message(self, *_args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/internal/notifications"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class Tenant:
    def __init__(self, connection, url: str, gateway: Gateway) -> None:
        self.connection, self.url, self.gateway = connection, url, gateway

    def run(self, body: str, *, gateway_url: str | None = None):
        return run_medusa(
            f"""
const pool = database({json.dumps(self.url)});
const {{ runDispatch, wakeDispatcher }} = await load("services/notifications/dispatcher.ts");
const {{ gatewayClientFromEnv }} = await load("services/notifications/gateway-client.ts");
const {{ transitionOrder }} = await load("services/order-state-transitions.ts");
const {{ upsertIngestedOrder }} = await load("services/order-ingestion.ts");
const dispatch = () => runDispatch(pool, gatewayClientFromEnv());
const move = (id, to) => transitionOrder(pool, id, to, {{ actor: {{ type: "system", id: "system" }}, channel: "rappi" }});
{body}
""",
            {
                "NOTIFICATIONS_GATEWAY_URL": self.gateway.url if gateway_url is None else gateway_url,
                "NOTIFICATIONS_GATEWAY_TOKEN": "token",
                "MERCHANT_NAME": "Pizzería Uno", "TENANT_SLUG": "demo",
                "TRACKING_BASE_URL": "http://track.localhost", "TRACKING_LINK_SECRET": "secret",
            },
        )

    async def order(self, order_id: str, status: str = "READY", **customer) -> None:
        await self.connection.execute(
            """INSERT INTO "order" (id, channel, external_order_id, canonical_status,
                                    external_customer)
               VALUES ($1, 'rappi', 'R-' || $1, $2, $3::jsonb)""",
            order_id, status, json.dumps(customer) if customer else None,
        )

    async def rows(self) -> list[dict]:
        return [
            dict(row)
            for row in await self.connection.fetch(
                "SELECT d.*, e.type, e.order_id, e.to_status FROM notification_delivery d"
                " JOIN notification_event e ON e.id = d.event_id ORDER BY d.created_at"
            )
        ]

    async def enable(self, *channels: str) -> None:
        for channel in channels:
            await self.connection.execute(
                "INSERT INTO notification_channel (channel, is_configured, is_enabled)"
                " VALUES ($1, true, true) ON CONFLICT (channel)"
                " DO UPDATE SET is_configured = true, is_enabled = true",
                channel,
            )

    async def advance(self, minutes: float) -> None:
        """Let time pass: every date of the pending work moves to the past."""
        await self.connection.execute(
            "UPDATE notification_delivery SET next_attempt_at = next_attempt_at - $1::interval,"
            " lease_until = lease_until - $1::interval, expires_at = expires_at - $1::interval",
            timedelta(minutes=minutes),
        )
