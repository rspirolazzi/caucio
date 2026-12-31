"""PedidosYa as its documentation describes it: https://developer.pedidosya.com/api-specifications"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from channel_simulator.failures import too_many
from channel_simulator.state import DeliveryBy, Order, State, Store, iso, now

CANCEL_REASONS = {
    "CLOSED",
    "ITEM_UNAVAILABLE",
    "TOO_BUSY",
    "LATE_DELIVERY",
    "UNABLE_TO_FIND",
    "NO_PICKER",
    "WILL_NOT_WORK_WITH_PLATFORM",
}
# From which states the partner can go to each one, depending on who delivers.
TRANSITIONS = {
    "VENDOR_DELIVERY": {
        "ACCEPTED": {"RECEIVED"},
        "DISPATCHED": {"RECEIVED", "ACCEPTED"},
        "CANCELLED": {"RECEIVED", "ACCEPTED"},
    },
    "LOGISTICS_DELIVERY": {
        "READY_FOR_PICKUP": {"RECEIVED"},
        "CANCELLED": {"RECEIVED"},
    },
}
MASKED = "***"

router = APIRouter()


def signature(content: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), content, hashlib.sha256).hexdigest()


def sign(content: bytes, secret: str) -> dict[str, str]:
    return {"X-DH-Signature": signature(content, secret)}


def _state(request: Request) -> State:
    return request.app.state.simulator


def _error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse({"message": message}, status_code=status_code)


@router.post("/v2/oauth/token")
async def create_token(request: Request) -> Response:
    if not request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
        return _error(400, "Bad Request")
    form = {key: values[0] for key, values in parse_qs((await request.body()).decode()).items()}
    token = _state(request).new_token(
        "pedidosya", form.get("client_id"), form.get("client_secret")
    )
    if token is None or form.get("grant_type") != "client_credentials":
        return _error(400, "Bad Request")
    return JSONResponse({"access_token": token, "token_type": "Bearer", "expires_in": 7200})


def _stores(request: Request, chain_id: str) -> list[Store] | Response:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    stores = _state(request).stores_of("pedidosya", token) if scheme == "Bearer" else []
    if not stores:
        return _error(401, "Unauthorized")
    state = _state(request)
    account = f"pedidosya:{stores[0].client_id}"
    if wait := state.failures.wait_for_limit(account, state.pedidosya_per_minute, 60):
        return too_many(wait)
    stores = [store for store in stores if store.chain_id == chain_id]
    return stores or _error(403, "Forbidden")


def _find(request: Request, chain_id: str, order_id: str) -> tuple[Store, Order] | Response:
    stores = _stores(request, chain_id)
    if isinstance(stores, Response):
        return stores
    order = _state(request).orders.get(("pedidosya", order_id))
    for store in stores:
        if order is not None and order.store_id == store.store_id:
            return store, order
    return _error(404, "Document not found")


@router.get("/v2/chains/{chain_id}/orders/{order_id}")
async def get_order(request: Request, chain_id: str, order_id: str) -> Response:
    found = _find(request, chain_id, order_id)
    return found if isinstance(found, Response) else JSONResponse(found[1].body)


def _invalid(order: Order, body: dict[str, Any]) -> str | None:
    status = body.get("status")
    transport = order.body["transport_type"]
    if body.get("order_id") != order.order_id or not body.get("items"):
        return "order_id and items are required"
    known = {item["_id"] for item in order.body["items"]} | {
        item["sku"] for item in order.body["items"]
    }
    for item in body["items"]:
        if not item.get("status") or not item.get("pricing"):
            return "status and pricing are required in every item"
        if (item.get("_id") or item.get("sku")) not in known:
            return "The item is not in the order"
    if order.status not in TRANSITIONS[transport].get(str(status), set()):
        return f"{order.status} cannot change to {status} with {transport}"
    if status == "ACCEPTED" and not body.get("accepted_for"):
        return "accepted_for is required"
    if status == "CANCELLED":
        reason = (body.get("cancellation") or {}).get("reason")
        if reason not in CANCEL_REASONS:
            return "The cancellation reason is required"
    return None


@router.put("/v2/chains/{chain_id}/orders/{order_id}")
async def update_order(request: Request, chain_id: str, order_id: str) -> Response:
    state = _state(request)
    body = await request.json()
    action = str(body.get("status"))
    found = _find(request, chain_id, order_id)
    if isinstance(found, Response):
        state.record("pedidosya", action, order_id, found.status_code, body)
        return found
    store, order = found
    if problem := _invalid(order, body):
        state.record("pedidosya", action, order_id, 400, body)
        return _error(400, problem)
    if action == "ACCEPTED":
        order.body["accepted_for"] = body["accepted_for"]
    if action == "CANCELLED":
        order.body["cancellation"] = {
            "cancelled_by": "VENDOR",
            "post_picked_up": False,
            "reason": body["cancellation"]["reason"],
        }
    # Neither the acceptance nor a cancellation of the partner are sent to its webhook.
    _move(state, store, order, action, notify=action in ("READY_FOR_PICKUP", "DISPATCHED"))
    state.record("pedidosya", action, order_id, 200, body)
    return JSONResponse(order.body)


@router.get("/v2/chains/{chain_id}/vendors/{vendor_id}/orders")
async def list_orders(request: Request, chain_id: str, vendor_id: str) -> Response:
    stores = _stores(request, chain_id)
    if isinstance(stores, Response):
        return stores
    if vendor_id not in {store.store_id for store in stores}:
        return _error(404, "Document not found")
    query = request.query_params
    try:
        midnight = now().replace(hour=0, minute=0, second=0, microsecond=0)
        start = _date(query.get("start_time"), midnight)
        end = _date(query.get("end_time"), now())
        size, page = int(query.get("page_size", 20)), int(query.get("page", 1))
    except ValueError:
        return _error(400, "Bad Request")
    if not 1 <= size <= 500 or page < 1:
        return _error(400, "Bad Request")
    found = [
        order.body
        for order in _state(request).orders.values()
        if order.channel == "pedidosya"
        and order.store_id == vendor_id
        and start <= order.created_at <= end
    ]
    return JSONResponse(
        {
            "orders": found[(page - 1) * size : page * size],
            "page_number": page,
            "page_size": size,
            "total_pages": -(-len(found) // size),
        }
    )


def _date(value: str | None, default: datetime) -> datetime:
    if value is None:
        return default
    date = datetime.fromisoformat(value)
    return date if date.tzinfo else date.replace(tzinfo=default.tzinfo)


def _move(state: State, store: Store, order: Order, status: str, *, notify: bool) -> None:
    order.status = order.body["status"] = status
    order.body["sys"] = {**order.body["sys"], "updated_at": iso(now())}
    if notify:
        _announce(state, store, order)


def _announce(state: State, store: Store, order: Order) -> None:
    async def send(body: dict[str, Any]) -> None:
        await state.notify(store, "order", body, sign)

    # As it is now: it can change before it is sent.
    state.start(send(dict(order.body)))


def create_order(
    state: State, store: Store, delivery_by: DeliveryBy, values: dict[str, Any]
) -> Order:
    order_id = str(uuid.uuid4())
    created = now()
    items = []
    for item in values["items"]:
        pricing = {
            "pricing_type": "UNIT",
            "quantity": item["quantity"],
            "unit_price": item["price"],
            "total_price": round(item["price"] * item["quantity"], 2),
            "vat_percent": 0,
        }
        items.append(
            {
                "_id": str(uuid.uuid4()),
                "sku": item["sku"],
                "name": item["name"],
                "instructions": item["comments"],
                "pricing": pricing,
                "original_pricing": dict(pricing),
                "status": "IN_CART",
                "discount": 0,
                "promotion": [],
            }
        )
    total = round(sum(item["pricing"]["total_price"] for item in items), 2)
    promised = created + timedelta(minutes=values["scheduled_in_minutes"] or 40)
    body: dict[str, Any] = {
        "accepted_for": None,
        "promised_for": iso(promised),
        "comment": values["comment"],
        "external_order_id": f"order-{secrets.randbelow(10**6)}",
        "isPreorder": values["scheduled_in_minutes"] is not None,
        "order_code": f"{secrets.token_hex(2)}-{secrets.randbelow(9000) + 1000}",
        "order_id": order_id,
        "order_type": "PICKUP" if delivery_by == "customer" else "DELIVERY",
        "client": {
            "chain_id": store.chain_id,
            "country_code": store.country.lower(),
            "id": str(uuid.uuid4()),
            "name": store.name,
            "store_id": store.store_id,
        },
        "customer": {
            "_id": secrets.token_hex(4),
            "first_name": MASKED,
            "last_name": MASKED,
            "national_id": MASKED,
            "phone_number": MASKED,
            "tax_id": "",
        },
        "items": items,
        "payment": {
            "additional_fees": {},
            "collect_at_pickup": total if values["cash"] else 0,
            "container_charge": 0,
            "delivery_fee": 0,
            "difference_to_minimum": 0,
            "discount": 0,
            "discounts": [],
            "order_total": total,
            "service_fee": 0,
            "sub_total": total,
            "total_taxes": 0,
            "type": "UNPAID" if values["cash"] else "PAID",
        },
        "status": "RECEIVED",
        "sys": {"created_at": iso(created), "updated_at": iso(created)},
        "transport_type": "LOGISTICS_DELIVERY" if delivery_by == "channel" else "VENDOR_DELIVERY",
        "promotion_status": "AVAILABLE",
    }
    order = Order("pedidosya", order_id, store.store_id, delivery_by, body, "RECEIVED", created)
    state.orders["pedidosya", order_id] = order
    _announce(state, store, order)
    return order


def steps(order: Order) -> list[str]:
    """It has no event for the arrival of the courier nor for the delivery."""
    possible = {
        "RECEIVED": ["modified", "cancelled"],
        "ACCEPTED": ["modified", "cancelled"],
        "READY_FOR_PICKUP": ["picked_up", "modified", "cancelled"],
    }
    return possible.get(order.status, [])


def advance(state: State, store: Store, order: Order, step: str) -> bool:
    if step not in steps(order):
        return False
    status = {"picked_up": "DISPATCHED", "cancelled": "CANCELLED"}.get(step, order.status)
    if step == "cancelled":
        order.body["cancellation"] = {
            "cancelled_by": "CUSTOMER",
            "post_picked_up": False,
            "reason": "MISTAKE_ERROR",
        }
    if step == "modified":
        _add_one(order)
    _move(state, store, order, status, notify=True)
    return True


def _add_one(order: Order) -> None:
    """One more of the first product. What was already sent does not change."""
    first, *others = order.body["items"]
    pricing, payment = first["pricing"], order.body["payment"]
    quantity, price = pricing["quantity"] + 1, pricing["unit_price"]
    pricing = {**pricing, "quantity": quantity, "total_price": round(quantity * price, 2)}
    total = round(payment["order_total"] + price, 2)
    payment = {**payment, "order_total": total, "sub_total": total}
    if payment["collect_at_pickup"]:
        payment["collect_at_pickup"] = total
    order.body |= {"items": [{**first, "pricing": pricing}, *others], "payment": payment}
