from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from admin_api.domain.channels import Channel
from admin_api.domain.connections import ConnectionEnvironment, ConnectionStatus
from admin_api.schemas.channel_changes import ChannelChangeView

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,64}$")]
Secret = Annotated[str, StringConstraints(min_length=1, max_length=512)]


class ConnectionRequest(BaseModel):
    """Everything, also to replace only one value: what is stored is never shown."""

    # Rejected values must not be echoed in errors: they can be secrets.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)

    environment: ConnectionEnvironment
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    store_id: Identifier
    client_id: Secret
    client_secret: Secret
    chain_id: Identifier | None = Field(default=None, description="Only of PedidosYa.")
    webhook_secret: Annotated[
        str, StringConstraints(min_length=12, max_length=512)
    ] | None = Field(default=None, description="Only of PedidosYa. The one of its portal.")
    expected_configured_at: datetime | None = Field(
        description="The date that the operator was seeing. Null if there was no connection."
    )


class ConnectionView(BaseModel):
    channel: Channel
    webhook_url: str = Field(description="Where the channel sends its notices.")
    countries: list[str] = Field(description="Where this channel can be connected.")
    status: ConnectionStatus | None = Field(description="Null if there is no connection.")
    environment: ConnectionEnvironment | None
    country: str | None
    store_id: str | None
    chain_id: str | None
    error_code: str | None = Field(description="Of the last check. Null if it was right.")
    checked_at: datetime | None
    configured_at: datetime | None
    change: ChannelChangeView | None = Field(description="The one that has not finished.")
