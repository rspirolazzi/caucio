from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import (
    AnyUrl,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
)

# An empty secret would be saved and only fail when something is sent.
Secret = Annotated[SecretStr, Field(min_length=1, max_length=512)]
LocalId = Annotated[str, StringConstraints(min_length=1, max_length=64)]
EventType = Literal[
    "order.created", "order.status_changed", "order.cancelled", "ingestion.failed",
    "channel.action_failed", "channel.credentials_rejected", "channel.test",
]


class _Strict(BaseModel):
    # Rejected values must not be echoed in errors: they can be contacts or secrets.
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class GatewayError(BaseModel):
    code: str
    message: str


class DeliveryRecipient(_Strict):
    kind: Literal["order", "consumer", "merchant"]
    id: LocalId
    email: EmailStr | None = None
    phone: Annotated[str, StringConstraints(pattern=r"^\+[1-9][0-9]{6,14}$")] | None = None
    telegram_chat_id: Annotated[str, StringConstraints(min_length=1, max_length=32)] | None = None


class DeliveryContent(_Strict):
    subject: Annotated[str, StringConstraints(max_length=200)] | None = None
    body: Annotated[str, StringConstraints(max_length=4000)]
    action_url: AnyUrl | None = None


class DeliveryRequest(_Strict):
    delivery_id: uuid.UUID
    attempt: Annotated[int, Field(ge=1, le=6)]
    occurred_at: AwareDatetime
    event_type: EventType
    channel: Literal["in_app", "email", "sms", "telegram"]
    recipient: DeliveryRecipient
    content: DeliveryContent


class DeliveryAccepted(BaseModel):
    transaction_id: str


class DeliveryResult(BaseModel):
    status: Literal["pending", "delivered", "failed_transient", "failed_permanent", "failed_unknown"]
    reason: Annotated[str, StringConstraints(max_length=64)] | None = None


class OrderPresence(BaseModel):
    online: bool


class InboxSessionRequest(_Strict):
    # The inbox of the merchant does not use Novu.
    kind: Literal["order"]
    id: LocalId


class InboxSession(BaseModel):
    token: str
    application_identifier: str
    api_url: str
    socket_url: str


class TelegramLinkRequest(_Strict):
    consumer_id: uuid.UUID


class TelegramLink(BaseModel):
    url: str


class TelegramLinkStatus(BaseModel):
    linked: bool


class SmtpCredentials(_Strict):
    host: Annotated[str, StringConstraints(min_length=1, max_length=255)]
    port: Annotated[int, Field(ge=1, le=65535)]
    secure: bool = True
    username: Annotated[str, StringConstraints(max_length=255)]
    password: Secret
    from_email: EmailStr
    from_name: Annotated[str, StringConstraints(max_length=128)]


class TwilioCredentials(_Strict):
    account_sid: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    auth_token: Secret
    from_number: Annotated[str, StringConstraints(min_length=1, max_length=20)]


class TelegramCredentials(_Strict):
    bot_token: Secret


class ChannelCredentialsRequest(_Strict):
    actor_id: Annotated[str, StringConstraints(min_length=1, max_length=255)]
    credentials: SmtpCredentials | TwilioCredentials | TelegramCredentials


class ChannelPublicConfig(BaseModel):
    channel: str
    configured: bool
    sender: str | None = None
