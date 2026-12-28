from __future__ import annotations

from dataclasses import dataclass

from admin_api.domain.channels import Channel


@dataclass(frozen=True)
class ChannelSourceProfile:
    """Channel-level ingestion contract owned by SPEC-007.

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
    profile_version: str = "test-v1"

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


def _test_profile(channel: Channel) -> ChannelSourceProfile:
    return ChannelSourceProfile(
        channel=channel,
        verifier_header="X-Test-Signature",
        verifier_hash="sha256",
        verifier_encoding="hex",
        idempotency_key_locations=("request.body.event_id",),
        retry_policy={"type": "exponential", "duration": 30, "retry_count": 5},
        n8n_template=f"{channel.value}.json",
        status_map=dict(_TEST_STATUS_MAP),
        required_fields=("event_id", "order.external_order_id"),
        profile_version="test-v1",
    )


_PROFILES = {channel: _test_profile(channel) for channel in Channel}


def get_channel_profile(channel: Channel) -> ChannelSourceProfile:
    """Return the active source profile for a channel.

    The registry uses the documented test profile until SPEC-007 provides the
    real per-channel verification/payload contracts. The shape is stable.
    """

    return _PROFILES[channel]


def all_channel_profiles() -> dict[Channel, ChannelSourceProfile]:
    return dict(_PROFILES)


__all__ = [
    "ChannelSourceProfile",
    "all_channel_profiles",
    "get_channel_profile",
]
