"""Send many orders from the channel simulator to a merchant, and compare both at the end (SC-004).

The notices repeat and change their order, the answers of the merchant fail, and some orders are
cancelled. It needs a test merchant with Rappi or PedidosYa connected to the simulator, and a user
of its panel with the role `write`. The password is read from `CHANNEL_LOAD_PASSWORD`:

    python -m admin_api.scripts.channel_load --panel http://medusa-backend-<merchant>:9000/panel \
        --simulator http://channel-simulator:8000 --email <email>

It ends with 1 if an order is missing, repeated or in another state, or if the channel did
something twice.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import random
import sys
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

# The failures that end by themselves, and how many times each one can happen in a row.
FAILURES = {
    "repeat_notices": 5, "shuffle_notices": 3, "error": 3, "lost_answer": 2, "rate_limit": 1,
    "delay": 1,
}
DELAY_SECONDS = 3
# What happens with each order, and how many of every 100.
PLANS = {"cancelled": 10, "rejected": 10, "accepted": 30, "ready": 20, "picked_up": 30}
# PedidosYa admits 60 requests per minute.
PEDIDOSYA_SHARE = 0.15
ARRIVES_SECONDS = 200

STATES = {
    "SENT": "CREATED", "TAKEN": "IN_PREPARATION", "READY_FOR_PICKUP": "READY",
    "REJECTED": "CANCELLED", "CANCELLED": "CANCELLED", "TIMEOUT": "FAILED",
    "RECEIVED": "CREATED", "ACCEPTED": "IN_PREPARATION", "DISPATCHED": "IN_TRANSIT",
}  # fmt: skip


def channel_state(order: dict[str, Any]) -> str:
    """The state of the platform for what the simulator says."""
    if order["channel"] == "rappi" and "close_order" in order["events"]:
        return "DELIVERED"
    if order["channel"] == "rappi" and "hand_to_domiciliary" in order["events"]:
        return "IN_TRANSIT"
    return STATES.get(order["status"], order["status"])


def _agrees(real: dict[str, Any], here: dict[str, Any]) -> bool:
    state, action = channel_state(real), here["channel_action"]
    if action and action["status"] in ("pending", "sending", "failed"):
        return False
    if here["status"]["code"] == state:
        return True
    # PedidosYa has no notice of "ready" when the merchant delivers the order.
    if real["channel"] == "pedidosya" and real["delivery_by"] == "merchant":
        if (state, here["status"]["code"]) == ("IN_PREPARATION", "READY"):
            return True
    # PedidosYa does not wait for an acceptance when it delivers the order.
    untold = action is not None and action["status"] == "confirmed" and not action["notified"]
    return untold and (state, here["status"]["code"]) == ("CREATED", "IN_PREPARATION")


def compare(
    created: set[str],
    real: list[dict[str, Any]],
    here: list[dict[str, Any]],
    received: list[dict[str, Any]],
) -> dict[str, list[str]]:
    """The orders with each problem. `received` is what the simulator was asked to do."""
    known = {order["reference"]: order for order in here}
    times = Counter(order["reference"] for order in here)
    done = Counter(
        (item["order_id"], item["action"]) for item in received if item["status_code"] == 200
    )
    return {
        "missing": sorted(created - known.keys()),
        "repeated": sorted(name for name, count in times.items() if count > 1),
        "different": sorted(
            order["order_id"]
            for order in real
            if order["order_id"] in created & known.keys()
            and not _agrees(order, known[order["order_id"]])
        ),
        "done_twice": sorted({order_id for (order_id, _), count in done.items() if count > 1}),
    }


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return round(ordered[max(math.ceil(len(ordered) * share) - 1, 0)], 1) if ordered else 0.0


def _date(value: str) -> datetime:
    return datetime.fromisoformat(value)


@dataclass
class Load:
    simulator: httpx.AsyncClient
    panel: httpx.AsyncClient
    stores: dict[str, str]
    chance: random.Random
    created: set[str] = field(default_factory=set)
    # The orders that can be answered, by their identifier in the channel.
    waiting: dict[str, str] = field(default_factory=dict)
    events: Counter[str] = field(default_factory=Counter)
    unexpected: Counter[str] = field(default_factory=Counter)

    async def orders(self, **query: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            params = {"limit": "200", **query, **({"cursor": cursor} if cursor else {})}
            answer = await self.panel.get("/orders", params=params)
            answer.raise_for_status()
            page = answer.json()
            found += page["items"]
            cursor = page["next_cursor"]
            if not cursor:
                return found

    async def watch(self) -> None:
        while True:
            try:
                for order in await self.orders(status="CREATED"):
                    if order["can_answer"]:
                        self.waiting.setdefault(order["reference"], order["id"])
            except httpx.HTTPError as exc:
                self.unexpected[f"list: {type(exc).__name__}"] += 1
            await asyncio.sleep(1)

    async def disturb(self) -> None:
        while True:
            await asyncio.sleep(self.chance.uniform(1, 4))
            channel = self.chance.choice(list(self.stores))
            kind = self.chance.choice(list(FAILURES))
            times = self.chance.randint(1, FAILURES[kind])
            body = {"channel": channel, "kind": kind, "times": times}
            if kind == "delay":
                body["seconds"] = DELAY_SECONDS
            (await self.simulator.post("/failures", json=body)).raise_for_status()
            self.events[f"failure {kind}"] += times

    async def create(self) -> tuple[str, str]:
        channel = "rappi" if self.chance.random() >= PEDIDOSYA_SHARE else "pedidosya"
        if channel not in self.stores:
            [channel] = self.stores
        body = {
            "channel": channel, "store_id": self.stores[channel],
            "delivery_by": self.chance.choice(("channel", "channel", "merchant")),
        }
        while True:
            answer = await self.simulator.post("/orders", json=body)
            if answer.status_code != 409:
                break
            # Rappi turned the store off, and it comes back with the next PING.
            self.events["store off"] += 1
            await asyncio.sleep(5)
        answer.raise_for_status()
        order_id = str(answer.json()["order_id"])
        self.created.add(order_id)
        return channel, order_id

    async def advance(self, channel: str, order_id: str, step: str) -> bool:
        path = f"/orders/{channel}/{order_id}/advance"
        answer = await self.simulator.post(path, json={"step": step})
        return answer.is_success

    async def _until(self, id_: str, *states: str) -> bool:
        limit = time.monotonic() + ARRIVES_SECONDS
        while time.monotonic() < limit:
            answer = await self.panel.get(f"/orders/{id_}")
            if answer.is_success and answer.json()["status"]["code"] in states:
                return True
            await asyncio.sleep(1)
        return False

    async def _post(self, path: str, body: dict[str, Any]) -> bool:
        body["idempotency_key"] = str(uuid.uuid4())
        answer = await self.panel.post(path, json=body)
        if not answer.is_success:
            # A cancellation can arrive first.
            self.unexpected[f"{path.rsplit('/', 1)[1]}: {answer.json().get('code')}"] += 1
        return answer.is_success

    async def live(self, plan: str) -> None:
        channel, order_id = await self.create()
        self.events[f"plan {plan}"] += 1
        if plan == "cancelled":
            await asyncio.sleep(self.chance.choice((0, 0, 2)))
            await self.advance(channel, order_id, "cancelled")
            return
        limit = time.monotonic() + ARRIVES_SECONDS
        while order_id not in self.waiting:
            if time.monotonic() > limit:
                self.unexpected["did not arrive in time to be answered"] += 1
                return
            await asyncio.sleep(0.5)
        id_ = self.waiting[order_id]
        detail = await self.panel.get(f"/orders/{id_}")
        detail.raise_for_status()
        options = detail.json()["channel_options"]
        if plan == "rejected":
            reasons = (options.get("reject") or {}).get("reasons") or []
            reason = next((r["code"] for r in reasons if not r.get("needs_items")), "OTHER")
            await self._post(f"/orders/{id_}/channel-actions", {"kind": "reject", "reason": reason})
            return
        minutes = (options.get("accept") or {}).get("minutes")
        accept: dict[str, Any] = {"kind": "accept"}
        if minutes:
            accept["minutes"] = minutes["suggested"]
        if not await self._post(f"/orders/{id_}/channel-actions", accept) or plan == "accepted":
            return
        if not await self._until(id_, "IN_PREPARATION"):
            self.unexpected["not confirmed in time"] += 1
            return
        moved = {"from_status": "IN_PREPARATION", "to_status": "READY"}
        if not await self._post(f"/orders/{id_}/transitions", moved) or plan == "ready":
            return
        await asyncio.sleep(self.chance.uniform(1, 5))
        if await self.advance(channel, order_id, "picked_up") and channel == "rappi":
            await asyncio.sleep(self.chance.uniform(0, 2))
            await self.advance(channel, order_id, "delivered")

    async def compared(self) -> tuple[dict[str, list[str]], list[dict[str, Any]], list[Any]]:
        real = (await self.simulator.get("/orders")).json()
        received = (await self.simulator.get("/received")).json()
        here = [o for o in await self.orders() if o["reference"] in self.created]
        return compare(self.created, real, here, received), here, real


async def run(args: argparse.Namespace, password: str) -> int:
    if args.orders < 1 or args.per_second <= 0:
        raise SystemExit("--orders and --per-second have to be positive")
    # A connection per request would use up the ports of the computer.
    async with (
        httpx.AsyncClient(base_url=f"{args.simulator.rstrip('/')}/control", timeout=60) as simulator,
        httpx.AsyncClient(base_url=args.panel.rstrip("/"), timeout=60) as panel,
    ):
        login = {"email": args.email, "password": password, "client": "android"}
        session = await panel.post("/session", json=login)
        if not session.is_success:
            raise SystemExit(f"The panel did not accept the user: {session.status_code}")
        panel.headers["Authorization"] = f"Bearer {session.json()['token']}"
        stores = {
            store["channel"]: store["store_id"]
            for store in (await simulator.get("/stores")).json()
            if store["connected"]
        }
        if not stores:
            raise SystemExit("The simulator has no connected store")
        load = Load(simulator, panel, stores, random.Random(args.seed))
        plans = load.chance.choices(list(PLANS), list(PLANS.values()), k=args.orders)
        started = time.monotonic()
        background = [asyncio.create_task(load.watch()), asyncio.create_task(load.disturb())]
        lives = []
        for number, plan in enumerate(plans):
            await asyncio.sleep(max(started + number / args.per_second - time.monotonic(), 0))
            lives.append(asyncio.create_task(load.live(plan)))
            if number and number % 100 == 0:
                print(f"{number} orders in {time.monotonic() - started:.0f} s", flush=True)
        for result in await asyncio.gather(*lives, return_exceptions=True):
            if isinstance(result, BaseException):
                load.unexpected[type(result).__name__] += 1
        for task in background:
            task.cancel()
        for channel in stores:
            for kind in FAILURES:
                await simulator.delete(f"/failures/{channel}/{kind}")

        limit = time.monotonic() + args.wait
        while True:
            problems, here, real = await load.compared()
            if not any(problems.values()) or time.monotonic() > limit:
                break
            await asyncio.sleep(5)

        born = {order["order_id"]: _date(order["created_at"]) for order in real}
        arrival = [
            (_date(o["created_at"]) - born[o["reference"]]).total_seconds() for o in here
        ]
        confirmed = [
            (_date(a["finished_at"]) - _date(a["created_at"])).total_seconds()
            for a in (order["channel_action"] for order in here)
            if a and a["status"] == "confirmed"
        ]
        print(f"\n{len(load.created)} orders, {time.monotonic() - started:.0f} s in all")
        print("states:", dict(Counter(order["status"]["code"] for order in here)))
        print("asked for:", dict(sorted(load.events.items())))
        if load.unexpected:
            print("on the way:", dict(load.unexpected))
        for name, values in (("until it is here", arrival), ("until it is confirmed", confirmed)):
            shares = [percentile(values, share) for share in (0.5, 0.95, 1)]
            print(f"{name}: median {shares[0]} s, 95 % {shares[1]} s, maximum {shares[2]} s")
        for name, orders in problems.items():
            print(f"{name}: {len(orders)}", " ".join(orders[:10]))
        return 1 if any(problems.values()) else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--simulator", required=True)
    parser.add_argument("--panel", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--orders", type=int, default=1000)
    parser.add_argument("--per-second", type=float, default=4)
    parser.add_argument("--wait", type=float, default=300, help="for both to agree, in seconds")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    password = os.environ.get("CHANNEL_LOAD_PASSWORD")
    if not password:
        raise SystemExit("CHANNEL_LOAD_PASSWORD is required")
    sys.exit(asyncio.run(run(args, password)))


if __name__ == "__main__":
    main()
