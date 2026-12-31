"""What a person does: create stores and orders, move them, and see what the platform sent."""

from __future__ import annotations

import secrets
import uuid
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from channel_simulator import pedidosya, rappi
from channel_simulator.failures import Kind
from channel_simulator.state import Channel, DeliveryBy, Order, State, Store, Webhook, iso

CHANNELS = {"rappi": rappi, "pedidosya": pedidosya}

router = APIRouter(prefix="/control")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewStore(Body):
    channel: Channel
    name: str = Field(default="Local de prueba", min_length=1, max_length=100)
    country: str = Field(default="AR", pattern="^[A-Z]{2}$")


class NewWebhook(Body):
    url: str = Field(pattern="^https?://")


class Option(Body):
    name: str
    sku: str = "opcion"
    price: float = Field(default=0, ge=0)
    quantity: int = Field(default=1, ge=1)


class Item(Body):
    name: str
    sku: str = "producto"
    price: float = Field(ge=0)
    quantity: int = Field(default=1, ge=1)
    comments: str = ""
    options: list[Option] = []


def _default_items() -> list[Item]:
    return [
        Item(
            name="Pizza muzzarella",
            sku="pizza",
            price=184.10,
            quantity=2,
            comments="Sin orégano",
            options=[Option(name="Extra queso", sku="queso", price=20.5)],
        ),
        Item(name="Agua", sku="agua", price=30),
    ]


class NewOrder(Body):
    channel: Channel
    store_id: str
    delivery_by: DeliveryBy = "channel"
    items: list[Item] = Field(default_factory=_default_items, min_length=1)
    comment: str = ""
    cash: bool = False
    # Rappi does not have scheduled orders.
    scheduled_in_minutes: int | None = Field(default=None, ge=1)
    customer_name: str = "Persona"
    customer_phone: str = "1100000000"


class Step(Body):
    step: Literal["courier_at_store", "picked_up", "delivered", "modified", "cancelled"]


class NewFailure(Body):
    channel: Channel
    kind: Kind
    # Without it, until it is turned off.
    times: int | None = Field(default=None, ge=1)
    # Only for "delay", and for every channel.
    seconds: float | None = Field(default=None, gt=0, le=60)


def _state(request: Request) -> State:
    return request.app.state.simulator


def _store(request: Request, channel: Channel, store_id: str) -> Store:
    store = _state(request).stores.get((channel, store_id))
    if store is None:
        raise HTTPException(404, "There is no such store")
    return store


def _view(order: Order) -> dict[str, Any]:
    return {
        "channel": order.channel,
        "order_id": order.order_id,
        "store_id": order.store_id,
        "delivery_by": order.delivery_by,
        "status": order.status,
        "steps": CHANNELS[order.channel].steps(order),
        "created_at": iso(order.created_at),
        "events": [event["event"] for event in order.events],
        "body": order.body,
    }


@router.post("/stores", status_code=201)
async def create_store(request: Request, body: NewStore) -> dict[str, Any]:
    """The only time that it shows its credentials."""
    is_rappi = body.channel == "rappi"
    store = Store(
        channel=body.channel,
        store_id=str(secrets.randbelow(9 * 10**8) + 10**8) if is_rappi else secrets.token_hex(3),
        name=body.name,
        country=body.country,
        client_id=secrets.token_hex(16),
        client_secret=secrets.token_urlsafe(32),
        chain_id=None if is_rappi else str(uuid.uuid4()),
    )
    _state(request).stores[store.channel, store.store_id] = store
    return {
        "channel": store.channel,
        "store_id": store.store_id,
        "chain_id": store.chain_id,
        "country": store.country,
        "client_id": store.client_id,
        "client_secret": store.client_secret,
    }


@router.get("/stores")
async def list_stores(request: Request) -> list[dict[str, Any]]:
    return [
        {
            "channel": store.channel,
            "store_id": store.store_id,
            "chain_id": store.chain_id,
            "name": store.name,
            "connected": bool(store.webhooks),
            "enabled": store.enabled,
            "checked_at": iso(store.checked_at) if store.checked_at else None,
        }
        for store in _state(request).stores.values()
    ]


@router.post("/stores/{store_id}/webhook")
async def set_webhook(request: Request, store_id: str, body: NewWebhook) -> dict[str, str]:
    """What the operator writes in the portal of PedidosYa. Rappi has an operation for it."""
    store = _store(request, "pedidosya", store_id)
    webhook = Webhook(body.url, secrets.token_hex(16))
    store.webhooks["order"] = webhook
    return {"secret": webhook.secret}


@router.post("/orders", status_code=201)
async def create_order(request: Request, body: NewOrder) -> dict[str, Any]:
    if body.channel == "rappi" and body.scheduled_in_minutes is not None:
        raise HTTPException(422, "Rappi does not have scheduled orders")
    store = _store(request, body.channel, body.store_id)
    if not store.enabled:
        raise HTTPException(409, "Rappi turned the store off: it did not answer the PING")
    order = CHANNELS[body.channel].create_order(
        _state(request), store, body.delivery_by, body.model_dump()
    )
    return _view(order)


@router.get("/orders")
async def list_orders(request: Request) -> list[dict[str, Any]]:
    return [_view(order) for order in _state(request).orders.values()]


@router.post("/orders/{channel}/{order_id}/advance")
async def advance_order(
    request: Request, channel: Channel, order_id: str, body: Step
) -> dict[str, Any]:
    state = _state(request)
    order = state.orders.get((channel, order_id))
    if order is None:
        raise HTTPException(404, "There is no such order")
    store = _store(request, channel, order.store_id)
    if not CHANNELS[channel].advance(state, store, order, body.step):
        raise HTTPException(409, f"The order cannot do it from {order.status}")
    return _view(order)


@router.get("/received")
async def list_received(request: Request) -> list[dict[str, Any]]:
    """What the platform asked for in each order, with the answer. Without credentials."""
    return list(_state(request).received)


@router.get("/sent")
async def list_sent(request: Request) -> list[dict[str, Any]]:
    return list(_state(request).sent)


@router.get("/failures")
async def list_failures(request: Request) -> list[dict[str, Any]]:
    active = _state(request).failures.active
    return [
        {"channel": channel, "kind": kind, "times": times}
        for (channel, kind), times in active.items()
    ]


@router.post("/failures", status_code=201)
async def start_failure(request: Request, body: NewFailure) -> list[dict[str, Any]]:
    failures = _state(request).failures
    if body.kind == "credentials" and body.times is not None:
        raise HTTPException(422, "The credentials are rejected until it is turned off")
    if body.seconds is not None:
        failures.delay_seconds = body.seconds
    failures.active[body.channel, body.kind] = body.times
    return await list_failures(request)


@router.delete("/failures/{channel}/{kind}")
async def stop_failure(request: Request, channel: Channel, kind: Kind) -> list[dict[str, Any]]:
    _state(request).failures.active.pop((channel, kind), None)
    return await list_failures(request)
