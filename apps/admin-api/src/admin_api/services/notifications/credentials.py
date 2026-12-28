"""Channel credentials of a tenant.

The values are kept only by Novu. Nothing here stores, returns or logs them.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.errors import AppError, ErrorCode
from admin_api.core.logging import get_logger
from admin_api.domain.notifications import (
    CredentialAction,
    NotificationChannel,
    NotificationCredentialAudit,
    NotificationTenant,
)
from admin_api.integrations.protocols import IntegrationError
from admin_api.schemas.notifications import (
    ChannelPublicConfig,
    SmtpCredentials,
    TelegramCredentials,
    TwilioCredentials,
)
from admin_api.services.notifications.gateway import (
    GatewayTenant,
    integration_identifier,
    provider_error,
)

logger = get_logger(__name__)

Credentials = SmtpCredentials | TwilioCredentials | TelegramCredentials


def _novu_integration(channel: str, values: Credentials) -> tuple[str, str, dict[str, Any]]:
    """Return the Novu provider, its channel and its credentials."""
    if channel == "email" and isinstance(values, SmtpCredentials):
        return (
            "nodemailer",
            "email",
            {
                "host": values.host,
                "port": str(values.port),
                "secure": values.secure,
                "user": values.username,
                "password": values.password.get_secret_value(),
                "from": values.from_email,
                "senderName": values.from_name,
            },
        )
    if channel == "sms" and isinstance(values, TwilioCredentials):
        return (
            "twilio",
            "sms",
            {
                "accountSid": values.account_sid,
                "token": values.auth_token.get_secret_value(),
                "from": values.from_number,
            },
        )
    if channel == "telegram" and isinstance(values, TelegramCredentials):
        return "telegram", "chat", {"apiToken": values.bot_token.get_secret_value()}
    raise AppError(
        status_code=422,
        code=ErrorCode.VALIDATION_ERROR,
        detail="The credentials do not belong to this channel",
    )


def _sender(values: Credentials) -> str | None:
    if isinstance(values, SmtpCredentials):
        return str(values.from_email)
    if isinstance(values, TwilioCredentials):
        return values.from_number
    return None


async def _lock(session: AsyncSession, tenant: GatewayTenant) -> None:
    """One change at a time per tenant, so that two saves do not create two integrations."""
    await session.execute(
        select(NotificationTenant.tenant_id)
        .where(NotificationTenant.tenant_id == tenant.tenant_id)
        .with_for_update()
    )


async def _record(
    session: AsyncSession,
    tenant: GatewayTenant,
    *,
    channel: str,
    action: CredentialAction,
    actor_id: str,
    result: str,
) -> None:
    session.add(
        NotificationCredentialAudit(
            tenant_id=tenant.tenant_id,
            channel=NotificationChannel(channel),
            action=action,
            actor_id=actor_id,
            result=result,
        )
    )
    await session.commit()
    logger.info(
        "notification_channel_changed",
        tenant_id=str(tenant.tenant_id),
        channel=channel,
        action=action.value,
        result=result,
    )


async def save(
    session: AsyncSession,
    tenant: GatewayTenant,
    *,
    channel: str,
    actor_id: str,
    values: Credentials,
    novu: Any,
) -> ChannelPublicConfig:
    tenant.ensure_can_send()
    provider, novu_channel, novu_credentials = _novu_integration(channel, values)
    identifier = integration_identifier(tenant.tenant_id, channel)
    await _lock(session, tenant)
    action = CredentialAction.CREATED
    try:
        existing = {item.get("identifier") for item in await novu.list_integrations()}
        if identifier in existing:
            action = CredentialAction.REPLACED
        saved = await novu.upsert_integration(
            identifier=identifier,
            provider=provider,
            channel=novu_channel,
            credentials=novu_credentials,
        )
    except IntegrationError as exc:
        await _record(
            session, tenant, channel=channel, action=action, actor_id=actor_id, result=exc.code
        )
        raise provider_error(exc) from exc
    await _record(
        session, tenant, channel=channel, action=action, actor_id=actor_id, result="success"
    )
    if saved.primary:
        # Harmless while every trigger names its integration, which the gateway always does.
        logger.warning(
            "notification_integration_is_primary",
            tenant_id=str(tenant.tenant_id),
            channel=channel,
        )
    return ChannelPublicConfig(channel=channel, configured=True, sender=_sender(values))


async def delete(
    session: AsyncSession, tenant: GatewayTenant, *, channel: str, actor_id: str, novu: Any
) -> None:
    tenant.ensure_can_send()
    await _lock(session, tenant)
    try:
        existed = await novu.delete_integration(integration_identifier(tenant.tenant_id, channel))
    except IntegrationError as exc:
        await _record(
            session,
            tenant,
            channel=channel,
            action=CredentialAction.DELETED,
            actor_id=actor_id,
            result=exc.code,
        )
        raise provider_error(exc) from exc
    await _record(
        session,
        tenant,
        channel=channel,
        action=CredentialAction.DELETED,
        actor_id=actor_id,
        result="success" if existed else "not_found",
    )
