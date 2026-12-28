from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import SourceConfigStatus


class HmacVerifier(BaseModel):
    header: str
    hash: str
    encoding: str


class RetryPolicy(BaseModel):
    type: str
    duration: int
    retry_count: int


class ChannelSourceConfigView(BaseModel):
    tenant_id: str
    channel: Channel
    status: SourceConfigStatus
    webhook_url: str
    hmac_secret_configured: bool
    verifier: HmacVerifier | None = None
    idempotency_key_locations: list[str] = Field(default_factory=list)
    retry_policy: RetryPolicy | None = None
    source_id: str | None = None
    endpoint_id: str | None = None
    n8n_workflow_id: str | None = None
    configured_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ChannelSourceConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    hmac_secret: str = Field(min_length=1)
    expected_configured_at: datetime | None = Field(
        default=None,
        description="The date that the operator was seeing. It is only checked if it is sent.",
    )


class WebhookMetric(BaseModel):
    channel: Channel
    received: int
    delivered: int
    failed: int
    discarded: int = Field(description="Accepted while the channel was not receiving orders.")
    retried: int
    last_error: str | None = None
    truncated: bool = Field(description="Only the newest were counted, and there are more.")


class WebhookMetricsResponse(BaseModel):
    tenant_id: str
    from_: datetime = Field(alias="from")
    to: datetime
    items: list[WebhookMetric]

    model_config = ConfigDict(populate_by_name=True)


class WebhookDelivery(BaseModel):
    event_id: str
    channel: Channel
    delivery_id: str
    status: Literal["received", "delivered", "failed", "discarded"]
    attempts: int
    last_error: str | None = None
    received_at: datetime
    delivered_at: datetime | None = None


class WebhookDeliveryList(BaseModel):
    items: list[WebhookDelivery]
    next_cursor: str | None = None
    truncated: bool = Field(description="There are older ones that are not in any page.")


class IngestionAlert(BaseModel):
    id: str
    order_id: str
    channel: Channel
    external_order_id: str
    event_id: str
    raw_status: str
    canonical_status: str
    detected_at: datetime
    resolved_at: datetime | None = None


class IngestionAlertList(BaseModel):
    items: list[IngestionAlert]
    next_cursor: str | None = None
