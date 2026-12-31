from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import Settings
from admin_api.core.errors import (
    AppError,
    ConflictError,
    ErrorCode,
    NotFoundError,
    UnauthorizedError,
)
from admin_api.core.logging import get_logger
from admin_api.core.metrics import NOTIFICATION_ATTEMPTS, NOTIFICATION_LATENCY
from admin_api.domain.notifications import (
    CredentialAction,
    NotificationChannel,
    NotificationCredentialAudit,
    NotificationTenant,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.inbox_sessions import InboxSessions
from admin_api.integrations.novu import NovuTrigger
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.notifications import DeliveryRequest, DeliveryResult, InboxSession

logger = get_logger(__name__)

PLATFORM_EMAIL = "platform-email"
CHANNEL_TEST = "channel.test"
# Once a link is revoked or a tenant is suspended, an open inbox lasts this long at most.
# The client of Novu renews the token one minute before.
INBOX_TOKEN_SECONDS = 300

# Workflow and Novu channel name of each notification channel.
_CHANNELS = {
    "in_app": ("deliver-in-app", "in_app"),
    "email": ("deliver-email", "email"),
    "sms": ("deliver-sms", "sms"),
    "telegram": ("deliver-chat", "chat"),
}
_CHANNEL_NAMES = {novu: channel for channel, (_, novu) in _CHANNELS.items()}
_SUBSCRIBER_KIND = {"order": "o", "consumer": "c", "merchant": "u"}
_ALLOWED_CHANNELS = {
    "order": {"in_app"},
    "consumer": {"email", "sms", "telegram"},
    "merchant": {"in_app", "email"},
}


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def subscriber_id(tenant_id: uuid.UUID, kind: str, local_id: str) -> str:
    return f"{tenant_id}:{_SUBSCRIBER_KIND[kind]}:{local_id}"


def integration_identifier(tenant_id: uuid.UUID, channel: str) -> str:
    return f"{tenant_id}-{channel}"


def transaction_id(delivery_id: uuid.UUID, attempt: int) -> str:
    return f"{delivery_id}:{attempt}"


def aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class GatewayTenant:
    def __init__(self, registration: NotificationTenant, status: TenantStatus) -> None:
        self.tenant_id = registration.tenant_id
        self._registration = registration
        self._status = status

    def ensure_can_send(self, occurred_at: datetime | None = None) -> None:
        reactivated_at = self._registration.reactivated_at
        # Events from the suspension period must not be sent after the reactivation.
        outdated = (
            occurred_at is not None
            and reactivated_at is not None
            and occurred_at < aware(reactivated_at)
        )
        if (
            self._registration.suspended_at is not None
            or self._status == TenantStatus.SUSPENDED
            or outdated
        ):
            raise ConflictError(
                code=ErrorCode.TENANT_SUSPENDED,
                detail="The tenant, or what it sent while it was, is suspended",
            )


async def authenticate(session: AsyncSession, token: str | None) -> GatewayTenant:
    if not token:
        raise UnauthorizedError()
    result = await session.execute(
        select(NotificationTenant, Tenant.status)
        .join(Tenant, Tenant.id == NotificationTenant.tenant_id)
        .where(NotificationTenant.token_hash == token_hash(token))
    )
    row = result.first()
    if row is None:
        raise UnauthorizedError("The gateway token is not valid")
    return GatewayTenant(row[0], row[1])


def _unavailable() -> AppError:
    return AppError(
        status_code=503,
        code=ErrorCode.PROVIDER_UNAVAILABLE,
        detail="The notification service is unavailable",
    )


def provider_error(exc: IntegrationError) -> AppError:
    if exc.transient:
        return _unavailable()
    return AppError(
        status_code=502,
        code=ErrorCode.PROVIDER_REJECTED,
        detail="The notification service rejected the operation",
    )


def _invalid_recipient(detail: str) -> AppError:
    return AppError(status_code=422, code=ErrorCode.INVALID_RECIPIENT, detail=detail)


def _check_recipient(request: DeliveryRequest) -> None:
    recipient, channel = request.recipient, request.channel
    is_test = request.event_type == CHANNEL_TEST
    if is_test and recipient.kind != "merchant":
        raise _invalid_recipient("A channel test is only for a merchant user")
    if not is_test and channel not in _ALLOWED_CHANNELS[recipient.kind]:
        raise _invalid_recipient("The channel is not available for this recipient")
    if channel == "email" and not recipient.email:
        raise _invalid_recipient("An email address is required")
    if channel == "sms" and not recipient.phone:
        raise _invalid_recipient("A phone number is required")
    if is_test and channel == "telegram" and not recipient.telegram_chat_id:
        raise _invalid_recipient("A Telegram chat is required")
    if recipient.telegram_chat_id and not (is_test and channel == "telegram"):
        raise _invalid_recipient("A Telegram chat is only accepted in a channel test")


async def send_delivery(
    session: AsyncSession, tenant: GatewayTenant, request: DeliveryRequest, *, novu: Any
) -> str:
    tenant.ensure_can_send(request.occurred_at)
    _check_recipient(request)
    if request.channel == "email" and not request.content.subject:
        # Novu accepts the trigger and then fails the step.
        raise AppError(
            status_code=422, code=ErrorCode.VALIDATION_ERROR, detail="An email needs a subject"
        )

    recipient, channel = request.recipient, request.channel
    workflow, novu_channel = _CHANNELS[channel]
    subscriber = subscriber_id(tenant.tenant_id, recipient.kind, recipient.id)
    transaction = transaction_id(request.delivery_id, request.attempt)
    identifier = integration_identifier(tenant.tenant_id, channel)
    if (
        recipient.kind == "merchant"
        and channel == "email"
        and request.event_type != CHANNEL_TEST
    ):
        identifier = PLATFORM_EMAIL

    payload = {"body": request.content.body}
    if request.content.subject:
        payload["subject"] = request.content.subject
    if request.content.action_url:
        payload["action_url"] = str(request.content.action_url)
    try:
        if recipient.telegram_chat_id:
            await novu.set_telegram_chat(
                subscriber_id=subscriber,
                integration_identifier=identifier,
                tenant_id=str(tenant.tenant_id),
                chat_id=recipient.telegram_chat_id,
            )
        await novu.trigger(
            NovuTrigger(
                workflow=workflow,
                subscriber_id=subscriber,
                transaction_id=transaction,
                tenant_id=str(tenant.tenant_id),
                payload=payload,
                email=recipient.email if channel == "email" else None,
                phone=recipient.phone if channel == "sms" else None,
                integration=None if channel == "in_app" else (novu_channel, identifier),
            )
        )
    except IntegrationError as exc:
        outcome = "unavailable" if exc.transient else "rejected"
        NOTIFICATION_ATTEMPTS.labels(channel=channel, outcome=outcome).inc()
        logger.warning(
            "notification_rejected",
            tenant_id=str(tenant.tenant_id),
            delivery_id=str(request.delivery_id),
            attempt=request.attempt,
            channel=channel,
            error_code=exc.code,
        )
        await _audit_test(session, tenant, request, result=exc.code)
        raise provider_error(exc) from exc
    await _audit_test(session, tenant, request, result="accepted")
    NOTIFICATION_ATTEMPTS.labels(channel=channel, outcome="accepted").inc()
    if request.attempt == 1:
        elapsed = (datetime.now(UTC) - aware(request.occurred_at)).total_seconds()
        NOTIFICATION_LATENCY.labels(channel=channel).observe(max(elapsed, 0))
    logger.info(
        "notification_accepted",
        tenant_id=str(tenant.tenant_id),
        delivery_id=str(request.delivery_id),
        attempt=request.attempt,
        channel=channel,
        event_type=request.event_type,
    )
    return transaction


async def _audit_test(
    session: AsyncSession, tenant: GatewayTenant, request: DeliveryRequest, *, result: str
) -> None:
    if request.event_type != CHANNEL_TEST:
        return
    session.add(
        NotificationCredentialAudit(
            tenant_id=tenant.tenant_id,
            channel=NotificationChannel(request.channel),
            action=CredentialAction.TESTED,
            # A test is always addressed to the panel user who asked for it.
            actor_id=request.recipient.id,
            result=result,
        )
    )
    await session.commit()


_TRANSIENT_CODES = {
    "ECONNREFUSED", "ECONNRESET", "ECONNECTION", "ECONNABORTED", "ESOCKET", "ETIMEDOUT",
    "EAI_AGAIN", "EDNS", "EPIPE", "ERR_NETWORK",
}


def classify_error(error: str) -> DeliveryResult:
    """Map a Novu error to a result. The provider text is never returned or logged."""
    lowered = error.lower()
    if "does not have an active integration" in lowered:
        return DeliveryResult(status="failed_permanent", reason="CHANNEL_NOT_CONFIGURED")
    if "does not have a configured channel" in lowered:
        return DeliveryResult(status="failed_permanent", reason="INVALID_RECIPIENT")

    try:
        parsed = json.loads(error)
    except ValueError:
        parsed = None
    data: dict[str, Any] = parsed if isinstance(parsed, dict) else {}
    # The stack is ignored: its line numbers look like status codes.
    message = str(data.get("message") or ("" if data else error)).lower()
    code = str(data.get("code") or data.get("originalCode") or "").upper()
    smtp = data.get("responseCode")
    http = data.get("statusCode") or data.get("status")
    if not isinstance(http, int):
        match = re.search(r"status code (\d{3})", message)
        http = int(match[1]) if match else None

    if data.get("reason") == "PRIVATE_IP":
        return DeliveryResult(status="failed_permanent", reason="PROVIDER_REJECTED")
    if code == "EAUTH" or smtp in {530, 534, 535} or http == 401:
        return DeliveryResult(status="failed_permanent", reason="CREDENTIALS_REJECTED")
    if (isinstance(smtp, int) and 400 <= smtp < 500) or http == 429 or (http or 0) >= 500:
        return DeliveryResult(status="failed_transient", reason="PROVIDER_UNAVAILABLE")
    # Twilio: 21211 is an invalid number and 21614 one that cannot receive SMS.
    if http == 403 and not code.isdigit():
        # Telegram: the person blocked the bot or never wrote to it. Twilio always has a number.
        return DeliveryResult(status="failed_permanent", reason="INVALID_RECIPIENT")
    if smtp in {550, 551, 553} or code in {"21211", "21614"} or "chat not found" in message or "blocked by the user" in message:
        return DeliveryResult(status="failed_permanent", reason="INVALID_RECIPIENT")
    if isinstance(smtp, int) and smtp >= 500:
        return DeliveryResult(status="failed_permanent", reason="PROVIDER_REJECTED")
    if (
        code in _TRANSIENT_CODES
        or "timeout" in message
        or "timed out" in message
        or "socket disconnected" in message
        or "socket hang up" in message
    ):
        return DeliveryResult(status="failed_transient", reason="PROVIDER_UNAVAILABLE")
    return DeliveryResult(status="failed_unknown", reason="PROVIDER_REJECTED")


async def get_delivery_result(
    tenant: GatewayTenant, delivery_id: uuid.UUID, attempt: int, *, novu: Any
) -> DeliveryResult:
    try:
        outcome = await novu.get_outcome(transaction_id(delivery_id, attempt))
    except IntegrationError as exc:
        # Reading a result has no permanent rejection: the caller asks again later.
        raise provider_error(IntegrationError(exc.code, str(exc), transient=True)) from exc
    # The delivery id comes from the caller, so the owner is checked in the record itself.
    if outcome is None or not outcome.subscriber_id.startswith(f"{tenant.tenant_id}:"):
        raise NotFoundError(code=ErrorCode.DELIVERY_NOT_FOUND, detail="The attempt is not known")
    if outcome.state == "pending":
        return DeliveryResult(status="pending")
    delivered = outcome.state == "sent"
    result = (
        DeliveryResult(status="delivered") if delivered else classify_error(outcome.error)
    )
    # The tenant stops asking once it knows the result, so each one is counted once.
    channel = _CHANNEL_NAMES.get(outcome.channel, "unknown")
    NOTIFICATION_ATTEMPTS.labels(channel=channel, outcome=result.status).inc()
    if delivered:
        return result
    logger.info(
        "notification_failed",
        tenant_id=str(tenant.tenant_id),
        delivery_id=str(delivery_id),
        attempt=attempt,
        channel=channel,
        status=result.status,
        reason=result.reason,
    )
    return result


async def create_inbox_session(
    tenant: GatewayTenant,
    order_id: str,
    *,
    novu: Any,
    sessions: InboxSessions,
    settings: Settings,
) -> InboxSession:
    """Let the browser of the consumer open the inbox of one order, and nothing else."""
    tenant.ensure_can_send()
    inbox_url = settings.inbox_public_url
    if not inbox_url:
        raise _unavailable()
    subscriber = subscriber_id(tenant.tenant_id, "order", order_id)
    try:
        token = await novu.create_inbox_token(
            subscriber_id=subscriber,
            tenant_id=str(tenant.tenant_id),
            expires_in=INBOX_TOKEN_SECONDS,
        )
    except IntegrationError as exc:
        # A rejection is about the installation of Novu, never about the order.
        logger.warning(
            "notification_inbox_session_failed",
            tenant_id=str(tenant.tenant_id),
            error_code=exc.code,
        )
        raise _unavailable() from exc
    await sessions.remember(subscriber, INBOX_TOKEN_SECONDS)
    return InboxSession(
        token=token,
        application_identifier=settings.novu_application_identifier,
        api_url=inbox_url,
        socket_url=inbox_url,
    )


async def create_telegram_link(tenant: GatewayTenant, consumer_id: uuid.UUID, *, novu: Any) -> str:
    """Return the link that connects the consumer with the bot of the tenant."""
    tenant.ensure_can_send()
    try:
        return str(
            await novu.create_telegram_link(
                subscriber_id=subscriber_id(tenant.tenant_id, "consumer", str(consumer_id)),
                integration_identifier=integration_identifier(tenant.tenant_id, "telegram"),
                tenant_id=str(tenant.tenant_id),
            )
        )
    except IntegrationError as exc:
        # Usually the bot token, or an API of Novu without a public HTTPS address.
        logger.warning(
            "notification_telegram_link_failed",
            tenant_id=str(tenant.tenant_id),
            error_code=exc.code,
        )
        raise _unavailable() from exc


async def is_telegram_linked(tenant: GatewayTenant, consumer_id: uuid.UUID, *, novu: Any) -> bool:
    try:
        return bool(
            await novu.is_telegram_linked(
                subscriber_id=subscriber_id(tenant.tenant_id, "consumer", str(consumer_id)),
                integration_identifier=integration_identifier(tenant.tenant_id, "telegram"),
            )
        )
    except IntegrationError as exc:
        raise _unavailable() from exc


async def is_order_online(
    tenant: GatewayTenant, order_id: str, *, novu: Any, sessions: InboxSessions
) -> bool:
    subscriber = subscriber_id(tenant.tenant_id, "order", order_id)
    if not await sessions.is_open(subscriber):
        return False
    try:
        return bool(await novu.is_online(subscriber))
    except IntegrationError as exc:
        raise provider_error(IntegrationError(exc.code, str(exc), transient=True)) from exc
