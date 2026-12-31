"""How a notice of a real channel enters its source of Convoy.

What a channel sends and what the recovery finds out use the same way, so the rules are the same.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx

from admin_api.core.config import Settings
from admin_api.services.ingestion.channel_profiles import ChannelSourceProfile

DELIVERY_SECONDS = 8.0
NEW_ORDER = "new_order"


def rappi_event_id(order_id: str, event: str) -> str:
    """Rappi has no identifier for a notice, and none of them repeats itself in an order."""
    return f"rappi:{order_id}:{event}"


def rappi_envelope(event_id: str, event: str, sent_at: datetime, payload: str) -> bytes:
    moment = sent_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    head = json.dumps({"event_id": event_id, "event": event, "sent_at": moment})
    return f'{head[:-1]}, "payload": {payload}}}'.encode()


def convoy_client(settings: Settings, seconds: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=settings.convoy_internal_url, timeout=seconds)


async def deliver(
    settings: Settings, profile: ChannelSourceProfile, source_url: str, secret: str, content: bytes
) -> bool:
    signature = hmac.new(secret.encode("utf-8"), content, hashlib.sha256).hexdigest()
    headers = {"Content-Type": "application/json", profile.verifier_header: signature}
    try:
        async with convoy_client(settings, DELIVERY_SECONDS) as client:
            path = urlparse(source_url).path or "/"
            return (await client.post(path, content=content, headers=headers)).is_success
    except httpx.HTTPError:
        return False
