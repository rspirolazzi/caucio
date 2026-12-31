from __future__ import annotations

from dataclasses import dataclass

from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import ChannelSourceConfig
from admin_api.integrations.protocols import IntegrationError

TEST_FORMAT = "test-v1"
RAPPI_FORMAT = "rappi-v1"
PEDIDOSYA_FORMAT = "pedidosya-v1"


@dataclass(frozen=True)
class ChannelSourceProfile:
    """How the notices of a channel are verified, identified and translated.

    The values are configuration, not secrets. The per-tenant HMAC secret is
    stored in the secret manager and supplied separately.
    """

    channel: Channel
    verifier_header: str
    verifier_hash: str
    verifier_encoding: str
    idempotency_key_locations: tuple[str, ...]
    retry_policy: dict[str, object]
    n8n_template: str
    status_map: dict[str, str]
    required_fields: tuple[str, ...]
    profile_version: str = TEST_FORMAT
    # The notices enter by channel-gateway, that answers while the tenant is suspended.
    through_gateway: bool = False

    @property
    def mapping_version(self) -> str:
        """Version of the raw-to-canonical status table used by n8n."""

        return self.profile_version

    def public_verifier_profile(self) -> dict[str, object]:
        return {
            "type": "hmac",
            "header": self.verifier_header,
            "hash": self.verifier_hash,
            "encoding": self.verifier_encoding,
        }

    def verifier_config(self, secret: str) -> dict[str, object]:
        return {
            "type": "hmac",
            "hmac": {
                "header": self.verifier_header,
                # Convoy only accepts the name in upper case.
                "hash": self.verifier_hash.upper(),
                "encoding": self.verifier_encoding,
                "secret": secret,
            },
        }


_TEST_STATUS_MAP = {
    "created": "CREATED",
    "in_preparation": "IN_PREPARATION",
    "ready": "READY",
    "in_transit": "IN_TRANSIT",
    "delivered": "DELIVERED",
    "cancelled": "CANCELLED",
    "failed": "FAILED",
}


# What the notices say, and what the channel answers when it is asked for an order.
_RAPPI_STATUS_MAP = {
    "new_order": "CREATED",
    "SENT": "CREATED",
    "taken_visible_order": "IN_PREPARATION",
    "ready_for_pick_up": "READY",
    "hand_to_domiciliary": "IN_TRANSIT",
    "close_order": "DELIVERED",
    **dict.fromkeys(
        (
            "cancel_by_user",
            "canceled_with_charge",
            "cancel_without_charges",
            "cancel_by_support",
            "cancel_by_support_with_charge",
            "cancel_by_application_user",
            "canceled_from_cms",
            "canceled_by_fraud_automation",
            "canceled_store_closed",
            "cancel_by_sk_with_charge",
            "REJECTED",
        ),
        "CANCELLED",
    ),
    "TIMEOUT": "FAILED",
}
_PEDIDOSYA_STATUS_MAP = {
    "RECEIVED": "CREATED",
    "ACCEPTED": "IN_PREPARATION",
    "READY_FOR_PICKUP": "READY",
    "DISPATCHED": "IN_TRANSIT",
    "DELIVERED": "DELIVERED",
    # Their documentation spells it in both ways.
    "CANCELLED": "CANCELLED",
    "CANCELED": "CANCELLED",
}

_RETRY_POLICY: dict[str, object] = {"type": "exponential", "duration": 30, "retry_count": 5}


def _test_profile(channel: Channel) -> ChannelSourceProfile:
    return ChannelSourceProfile(
        channel=channel,
        verifier_header="X-Test-Signature",
        verifier_hash="sha256",
        verifier_encoding="hex",
        idempotency_key_locations=("request.body.event_id",),
        retry_policy=dict(_RETRY_POLICY),
        n8n_template=f"{channel.value}.json",
        status_map=dict(_TEST_STATUS_MAP),
        required_fields=("event_id", "order.external_order_id"),
    )


_PROFILES = {(channel, TEST_FORMAT): _test_profile(channel) for channel in Channel} | {
    # Convoy cannot check the signature of Rappi: the channel gateway does, and signs again.
    (Channel.RAPPI, RAPPI_FORMAT): ChannelSourceProfile(
        channel=Channel.RAPPI,
        verifier_header="X-Channel-Gateway-Signature",
        verifier_hash="sha256",
        verifier_encoding="hex",
        idempotency_key_locations=("request.body.event_id",),
        retry_policy=dict(_RETRY_POLICY),
        n8n_template="rappi-v1.json",
        status_map=_RAPPI_STATUS_MAP,
        required_fields=("event_id", "event", "payload"),
        profile_version=RAPPI_FORMAT,
        through_gateway=True,
    ),
    (Channel.PEDIDOSYA, PEDIDOSYA_FORMAT): ChannelSourceProfile(
        channel=Channel.PEDIDOSYA,
        verifier_header="X-DH-Signature",
        verifier_hash="sha256",
        verifier_encoding="hex",
        # The date tells a change of products from a repeated notice.
        idempotency_key_locations=(
            "request.body.order_id",
            "request.body.status",
            "request.body.sys.updated_at",
        ),
        retry_policy=dict(_RETRY_POLICY),
        n8n_template="pedidosya-v1.json",
        status_map=_PEDIDOSYA_STATUS_MAP,
        required_fields=("order_id", "status"),
        profile_version=PEDIDOSYA_FORMAT,
    ),
}


def get_channel_profile(channel: Channel, version: str) -> ChannelSourceProfile:
    profile = _PROFILES.get((channel, version))
    if profile is None:
        # Falling back to another format would accept notices that nobody can check.
        raise IntegrationError(
            "CHANNEL_FORMAT_UNKNOWN", f"{channel.value} has no format {version}"
        )
    return profile


def current_profile(channel: Channel, config: ChannelSourceConfig | None) -> ChannelSourceProfile:
    """The format that the channel uses now. A new channel starts with the test one."""
    version = config.verifier_profile_version if config else TEST_FORMAT
    return get_channel_profile(channel, version)


__all__ = [
    "PEDIDOSYA_FORMAT",
    "RAPPI_FORMAT",
    "TEST_FORMAT",
    "ChannelSourceProfile",
    "current_profile",
    "get_channel_profile",
]
