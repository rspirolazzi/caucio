"""Rappi as its documentation describes it: https://dev-portal.dev.rappi.com/api/"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import time
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from channel_simulator.failures import too_many
from channel_simulator.state import DeliveryBy, Order, State, Store, Webhook, iso, now

API = "/api/v2/restaurants-integrations-public-api"
WEBHOOK_EVENTS = (
    "NEW_ORDER",
    "ORDER_EVENT_CANCEL",
    "ORDER_OTHER_EVENT",
    "MENU_APPROVED",
    "MENU_REJECTED",
    "PING",
    "STORE_CONNECTIVITY",
)
CANCEL_TYPES = {
    "ITEM_WRONG_PRICE": True,
    "ITEM_NOT_FOUND": True,
    "ITEM_OUT_OF_STOCK": True,
    "ORDER_MISSING_INFORMATION": False,
    "ORDER_MISSING_ADDRESS_INFORMATION": False,
    "ORDER_TOTAL_INCORRECT": False,
}
DELIVERY_METHODS: dict[DeliveryBy, str] = {
    "channel": "delivery",
    "merchant": "marketplace",
    "customer": "pickup",
}
# What the control API can do, and the events that Rappi sends for it.
STEPS = {
    "courier_at_store": ["domiciliary_in_store"],
    "picked_up": ["hand_to_domiciliary"],
    "delivered": ["arrive", "close_order"],
    "cancelled": ["cancel_by_user"],
}

router = APIRouter()


def signature(content: bytes, secret: str, timestamp: str) -> str:
    message = timestamp.encode() + b"." + content
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def sign(content: bytes, secret: str) -> dict[str, str]:
    timestamp = str(int(time.time()))
    return {"Rappi-Signature": f"t={timestamp},sign={signature(content, secret, timestamp)}"}


def _state(request: Request) -> State:
    return request.app.state.simulator


def _stores(request: Request) -> list[Store]:
    scheme, _, token = request.headers.get("x-authorization", "").partition(" ")
    return _state(request).stores_of("rappi", token) if scheme.lower() == "bearer" else []


def _error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse({"message": message}, status_code=status_code)


def _invalid_token() -> JSONResponse:
    return _error(401, "Not a valid token")


@router.post("/oauth/token")
async def create_token(request: Request) -> Response:
    body = await request.json()
    token = _state(request).new_token("rappi", body.get("client_id"), body.get("client_secret"))
    if token is None or body.get("grant_type") != "client_credentials" or not body.get("audience"):
        return _error(401, "Unauthorized")
    return JSONResponse({"access_token": token, "expires_in": 604800, "token_type": "Bearer"})


@router.get(f"{API}/stores-pa")
async def list_stores(request: Request) -> Response:
    stores = _stores(request)
    if not stores:
        return _invalid_token()
    return JSONResponse(
        [
            {"integrationId": f"ext-{item.store_id}", "rappiId": item.store_id, "name": item.name}
            for item in stores
        ]
    )


@router.post(f"{API}/webhook")
async def create_webhook(request: Request) -> Response:
    stores = {store.store_id: store for store in _stores(request)}
    if not stores:
        return _invalid_token()
    body = await request.json()
    event = body["event"]
    if event not in WEBHOOK_EVENTS:
        return _error(406, "Invalid event")
    secret = secrets.token_hex(16)
    answer = []
    for item in body["data"]:
        for store_id in item.get("stores") or list(stores):
            if store_id not in stores:
                return _error(404, "The list of stores are invalid for the authenticated client")
            stores[store_id].webhooks[event] = Webhook(item["url"], secret)
            answer.append({"url": item["url"], "store_id": store_id, "state": "ENABLE"})
    return JSONResponse({"event": event, "stores": answer, "secret": secret})


@router.delete(f"{API}/webhook/{{event}}/remove-stores")
async def remove_stores(request: Request, event: str) -> Response:
    stores = {store.store_id: store for store in _stores(request)}
    if not stores:
        return _invalid_token()
    removed = (await request.json())["stores"]
    if any(store_id not in stores for store_id in removed):
        return _error(404, "The list of stores are invalid for the authenticated client")
    for store_id in removed:
        stores[store_id].webhooks.pop(event, None)
    return JSONResponse({"stores": removed, "message": "Store settings removed successfully."})


async def _orders(request: Request, status: str) -> tuple[list[Order], Response]:
    stores = _stores(request)
    if not stores:
        return [], _invalid_token()
    wanted = request.query_params.get("storeId")
    ids = {store.store_id for store in stores}
    if wanted and wanted not in ids:
        return [], _error(400, "The store don't belong to the appClient of given id")
    ids = {wanted} if wanted else ids
    state = _state(request)
    if state.rappi_list_seconds:
        account = f"rappi:{stores[0].client_id}"
        if wait := state.failures.wait_for_limit(account, 1, state.rappi_list_seconds):
            return [], too_many(wait)
    found = [
        order
        for order in state.orders.values()
        if order.channel == "rappi" and order.store_id in ids and order.status == status
    ]
    return found, JSONResponse([order.body for order in found])


@router.get(f"{API}/orders")
async def list_new_orders(request: Request) -> Response:
    """Each order only once: afterwards it is in SENT."""
    found, response = await _orders(request, "READY")
    for order in found:
        order.status = "SENT"
    return response


@router.get(f"{API}/orders/status/sent")
async def list_sent_orders(request: Request) -> Response:
    return (await _orders(request, "SENT"))[1]


def _find(request: Request, order_id: str) -> tuple[Store, Order] | Response:
    stores = {store.store_id: store for store in _stores(request)}
    if not stores:
        return _invalid_token()
    order = _state(request).orders.get(("rappi", order_id))
    if order is None or order.store_id not in stores:
        return _error(404, "Order not found")
    return stores[order.store_id], order


def add_event(state: State, store: Store, order: Order, event: str) -> None:
    order.events.insert(0, {"event": event, "event_time": iso(now()), "additional_information": {}})
    kind = "ORDER_EVENT_CANCEL" if event.startswith("cancel") else "ORDER_OTHER_EVENT"
    body = {"event": event, "order_id": order.order_id, "store_id": store.store_id}
    state.start(_send(state, store, kind, body))


async def _send(state: State, store: Store, kind: str, body: dict[str, Any]) -> None:
    await state.notify(store, kind, body, sign)


async def _change(
    request: Request, order_id: str, action: str, allowed: str, status: str, event: str, body: Any
) -> Response:
    state = _state(request)
    found = _find(request, order_id)
    if isinstance(found, Response):
        state.record("rappi", action, order_id, found.status_code, body)
        return found
    store, order = found
    if order.status != allowed:
        state.record("rappi", action, order_id, 400, body)
        return _error(400, "Invalid state transition")
    order.status = status
    add_event(state, store, order, event)
    state.record("rappi", action, order_id, 200, body)
    return Response(status_code=200)


@router.put(f"{API}/orders/{{order_id}}/take/{{minutes}}")
async def take_order(request: Request, order_id: str, minutes: int) -> Response:
    return await _change(
        request, order_id, "take", "SENT", "TAKEN", "taken_visible_order", {"minutes": minutes}
    )


@router.put(f"{API}/orders/{{order_id}}/take/")
async def take_order_with_its_minutes(request: Request, order_id: str) -> Response:
    return await _change(request, order_id, "take", "SENT", "TAKEN", "taken_visible_order", {})


@router.put(f"{API}/orders/{{order_id}}/reject")
async def reject_order(request: Request, order_id: str) -> Response:
    body = await request.json()
    kind = body.get("cancel_type")
    items = body.get("items_ids") or body.get("items_skus")
    if (
        not body.get("reason")
        or (kind is not None and kind not in CANCEL_TYPES)
        or (CANCEL_TYPES.get(kind) and not items)
    ):
        _state(request).record("rappi", "reject", order_id, 400, body)
        return _error(400, "Invalid request")
    return await _change(
        request, order_id, "reject", "SENT", "REJECTED", "cancel_by_application_user", body
    )


@router.post(f"{API}/orders/{{order_id}}/ready-for-pickup")
async def order_ready(request: Request, order_id: str) -> Response:
    return await _change(
        request, order_id, "ready", "TAKEN", "READY_FOR_PICKUP", "ready_for_pick_up", None
    )


@router.get(f"{API}/orders/{{order_id}}/events")
async def list_events(request: Request, order_id: str) -> Response:
    found = _find(request, order_id)
    return found if isinstance(found, Response) else JSONResponse(found[1].events)


def create_order(
    state: State, store: Store, delivery_by: DeliveryBy, values: dict[str, Any]
) -> Order:
    order_id = str(secrets.randbelow(9 * 10**8) + 10**8)
    products = [
        {
            "sku": item["sku"],
            "id": str(secrets.randbelow(9 * 10**9) + 10**9),
            "name": item["name"],
            "type": "PRODUCT",
            "comments": item["comments"],
            "price": item["price"],
            "quantity": item["quantity"],
            "subitems": [
                {
                    "sku": option["sku"],
                    "id": str(secrets.randbelow(9 * 10**7) + 10**7),
                    "name": option["name"],
                    "type": "TOPPING",
                    "price": option["price"],
                    "quantity": option["quantity"],
                }
                for option in item["options"]
            ],
        }
        for item in values["items"]
    ]
    total = sum(
        item["quantity"]
        * (item["price"] + sum(option["price"] * option["quantity"] for option in item["options"]))
        for item in values["items"]
    )
    cash = values["cash"] and delivery_by != "channel"
    detail: dict[str, Any] = {
        "order_id": order_id,
        "cooking_time": 10,
        "min_cooking_time": 5,
        "max_cooking_time": 20,
        "created_at": iso(now()),
        "delivery_method": DELIVERY_METHODS[delivery_by],
        "payment_method": "cash" if cash else "cc",
        "totals": {
            "total_products": total,
            "total_discounts": 0,
            "total_order": total,
            "total_to_pay": total if cash else 0,
            "charges": {"shipping": 0, "service_fee": 0},
            "other_totals": {"tip": 0, "total_rappi_pay": 0, "total_rappi_credits": 0},
        },
        "items": products,
        "discounts": [],
    }
    body: dict[str, Any] = {
        "order_detail": detail,
        "store": {
            "internal_id": store.store_id,
            "external_id": f"ext-{store.store_id}",
            "name": store.name,
        },
    }
    if delivery_by == "merchant":
        detail["delivery_information"] = {
            "city": "Buenos Aires",
            "complete_address": "Calle Falsa 123",
            "street_name": "Calle Falsa",
            "street_number": "123",
        }
        body["customer"] = {
            "first_name": values["customer_name"],
            "last_name": "Prueba",
            "phone_number": values["customer_phone"],
        }
    order = Order("rappi", order_id, store.store_id, delivery_by, body, "SENT")
    state.orders["rappi", order_id] = order
    state.start(_send(state, store, "NEW_ORDER", body))
    asyncio.get_running_loop().call_later(state.rappi_expiry_seconds, _expire, order)
    return order


async def ping(state: State, store: Store) -> None:
    """Without an answer that says OK, no more orders arrive until there is one."""
    if "PING" not in store.webhooks:
        return
    response = await state.post(store, "PING", {"store_id": store.store_id}, sign)
    try:
        answer = response.json() if response is not None and response.is_success else {}
    except ValueError:
        answer = {}
    store.enabled = isinstance(answer, dict) and answer.get("status") == "OK"
    store.checked_at = now()


async def ping_always(state: State) -> None:
    while True:
        await asyncio.sleep(state.rappi_ping_seconds)
        stores = [store for store in state.stores.values() if store.channel == "rappi"]
        await asyncio.gather(*(ping(state, store) for store in stores))


def _expire(order: Order) -> None:
    """Without an event: its documentation has none for it."""
    if order.status == "SENT":
        order.status = "TIMEOUT"


def steps(order: Order) -> list[str]:
    """What can happen to it now. Rappi has no event for a change of products."""
    told = {event["event"] for event in order.events}
    if order.status == "SENT":
        return ["cancelled"]
    if order.status not in ("TAKEN", "READY_FOR_PICKUP") or "close_order" in told:
        return []
    return [step for step, events in STEPS.items() if events[-1] not in told]


def advance(state: State, store: Store, order: Order, step: str) -> bool:
    if step not in steps(order):
        return False
    if step == "cancelled":
        order.status = "CANCELLED"
    for event in STEPS[step]:
        add_event(state, store, order, event)
    return True
