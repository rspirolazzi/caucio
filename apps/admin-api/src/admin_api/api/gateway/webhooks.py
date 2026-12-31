"""The notices of Rappi, before they enter Convoy.

Convoy can neither check a signature that includes the time nor answer the PING of Rappi. Nothing
here logs a body: it can carry data of a buyer.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.api.deps import get_session
from admin_api.core.config import Settings, get_settings
from admin_api.core.errors import AppError, ErrorCode, NotFoundError
from admin_api.core.logging import get_logger
from admin_api.core.metrics import CHANNEL_NOTICES
from admin_api.domain.channels import Channel
from admin_api.domain.connections import ChannelConnection
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.channels.rappi import WEBHOOK_EVENTS
from admin_api.integrations.factory import build_secret_store
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.connections.notices import (
    NEW_ORDER,
    convoy_client,
    deliver,
    rappi_envelope,
    rappi_event_id,
)
from admin_api.services.ingestion.channel_profiles import RAPPI_FORMAT, get_channel_profile

logger = get_logger(__name__)
router = APIRouter()

MAX_BODY_BYTES = 1_000_000
MAX_AGE_SECONDS = 300
# Rappi turns the store off if nobody answers in time.
PING_SECONDS = 2.0
_EVENTS = {path: event for event, path in WEBHOOK_EVENTS.items()}
_ORDER_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
_EVENT_NAME = re.compile(r"\w{1,64}", re.ASCII)


async def get_secret_store(settings: Settings = Depends(get_settings)) -> Any:
    return build_secret_store(settings)


@dataclass(frozen=True)
class _Store:
    """The connected Rappi of a tenant."""

    store_id: str
    source_url: str
    secrets_ref: str
    source_secret_ref: str | None
    accepts_orders: bool


async def _find_store(session: AsyncSession, slug: str) -> _Store | None:
    result = await session.execute(
        select(Tenant.status, ChannelConnection, ChannelSourceConfig)
        .join(ChannelConnection, ChannelConnection.tenant_id == Tenant.id)
        .join(ChannelSourceConfig, ChannelSourceConfig.tenant_id == Tenant.id)
        .where(
            Tenant.slug == slug,
            ChannelConnection.channel == Channel.RAPPI,
            ChannelSourceConfig.channel == Channel.RAPPI,
            # Otherwise its source still has the test format.
            ChannelSourceConfig.verifier_profile_version == RAPPI_FORMAT,
        )
    )
    found = result.first()
    # Do not keep a transaction open while Convoy answers.
    await session.commit()
    if found is None:
        return None
    status, connection, config = found
    secrets_ref = connection.webhook_secrets_ref
    if secrets_ref is None:
        return None
    return _Store(
        store_id=connection.store_id,
        source_url=config.source_url,
        secrets_ref=secrets_ref,
        source_secret_ref=config.hmac_secret_ref,
        accepts_orders=status == TenantStatus.ACTIVE
        and config.status == SourceConfigStatus.CONFIGURED,
    )


def _refuse(status_code: int, code: str, detail: str) -> AppError:
    return AppError(status_code=status_code, code=code, detail=detail)


async def _read_body(request: Request) -> bytes:
    """Without trusting the length that the sender says."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise _refuse(413, "BODY_TOO_LARGE", "The body is too large")
    return bytes(body)


def _signed_at(header: str, body: bytes, secret: str) -> int:
    """The time of the signature, if both are valid."""
    parts = dict(part.strip().partition("=")[::2] for part in header.split(","))
    moment = parts.get("t", "")
    expected = hmac.new(
        secret.encode("utf-8"), moment.encode("utf-8") + b"." + body, hashlib.sha256
    ).hexdigest()
    valid = hmac.compare_digest(expected.encode(), parts.get("sign", "").encode("utf-8"))
    if not valid or not re.fullmatch(r"[0-9]{1,12}", moment):
        raise _refuse(401, "SIGNATURE_INVALID", "The signature is not valid")
    if abs(time.time() - int(moment)) > MAX_AGE_SECONDS:
        raise _refuse(401, "SIGNATURE_EXPIRED", "The signature is too old")
    return int(moment)


def _invalid_body() -> AppError:
    return _refuse(422, ErrorCode.VALIDATION_ERROR, "The body is not the expected one")


def _parse(body: bytes) -> tuple[str, dict[str, Any]]:
    try:
        text = body.decode("utf-8")
        payload = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise _invalid_body() from exc
    if not isinstance(payload, dict):
        raise _invalid_body()
    return text, payload


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _envelope(kind: str, text: str, payload: dict[str, Any], signed_at: int) -> tuple[str, bytes]:
    if kind == "NEW_ORDER":
        event, order = NEW_ORDER, _object(payload.get("order_detail"))
    else:
        event, order = str(payload.get("event") or ""), payload
    order_id = str(order.get("order_id") or "")
    if not _EVENT_NAME.fullmatch(event) or not _ORDER_ID.fullmatch(order_id):
        raise _invalid_body()
    event_id = rappi_event_id(order_id, event)
    # The payload as it arrived: writing it again would change numbers such as 184.10.
    return event_id, rappi_envelope(event_id, event, datetime.fromtimestamp(signed_at, UTC), text)


async def _convoy_answers(settings: Settings) -> bool:
    try:
        async with convoy_client(settings, PING_SECONDS) as client:
            return (await client.get("/health")).is_success
    except httpx.HTTPError:
        return False


@router.post("/webhooks/{tenant_slug}/rappi/{event_path}")
async def receive_rappi_notice(
    tenant_slug: str,
    event_path: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    secret_store: Any = Depends(get_secret_store),
) -> dict[str, str]:
    kind = _EVENTS.get(event_path)
    store = await _find_store(session, tenant_slug) if kind else None
    if kind is None or store is None:
        raise NotFoundError(code=ErrorCode.NOT_FOUND, detail="There is no such address")
    counted = {"channel": Channel.RAPPI.value, "event": kind.lower()}
    try:
        answer = await _receive(tenant_slug, kind, store, request, settings, secret_store)
    except AppError as exc:
        outcome = "unavailable" if exc.status_code == 503 else "rejected"
        CHANNEL_NOTICES.labels(**counted, outcome=outcome).inc()
        raise
    outcome = "accepted" if answer["status"] == "OK" else "unavailable"
    CHANNEL_NOTICES.labels(**counted, outcome=outcome).inc()
    return answer


async def _receive(
    tenant_slug: str,
    kind: str,
    store: _Store,
    request: Request,
    settings: Settings,
    secret_store: Any,
) -> dict[str, str]:
    """The order of the checks is part of the contract."""
    body = await _read_body(request)
    unavailable = _refuse(503, ErrorCode.SERVICE_UNAVAILABLE, "Try again later")
    try:
        secret = json.loads(await secret_store.read(store.secrets_ref)).get(kind)
        source_secret = await secret_store.read(store.source_secret_ref or "")
    except IntegrationError as exc:
        logger.error("channel_secret_not_read", tenant=tenant_slug, code=exc.code)
        raise unavailable from exc
    if not secret:
        raise _refuse(401, "SIGNATURE_INVALID", "The signature is not valid")
    signed_at = _signed_at(request.headers.get("Rappi-Signature", ""), body, secret)
    text, payload = _parse(body)
    store_id = (
        _object(payload.get("store")).get("internal_id")
        if kind == "NEW_ORDER"
        else payload.get("store_id")
    )
    if str(store_id) != store.store_id:
        logger.warning("channel_notice_of_another_store", tenant=tenant_slug, channel="rappi")
        raise _refuse(403, "STORE_MISMATCH", "The notice is of another store")

    if kind == "PING":
        available = store.accepts_orders and await _convoy_answers(settings)
        return {"status": "OK" if available else "UNAVAILABLE"}

    if not store.accepts_orders:
        raise unavailable
    event_id, content = _envelope(kind, text, payload, signed_at)
    profile = get_channel_profile(Channel.RAPPI, RAPPI_FORMAT)
    if not await deliver(settings, profile, store.source_url, source_secret, content):
        logger.error("channel_notice_not_delivered", tenant=tenant_slug, event_id=event_id)
        raise unavailable
    logger.info("channel_notice_delivered", tenant=tenant_slug, event_id=event_id)
    return {"status": "OK"}
