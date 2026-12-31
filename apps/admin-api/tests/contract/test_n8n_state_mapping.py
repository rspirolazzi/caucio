from __future__ import annotations

from pathlib import Path

from admin_api.domain.channels import Channel
from admin_api.services.ingestion.channel_profiles import TEST_FORMAT, get_channel_profile

ROOT = Path(__file__).resolve().parents[4]
TEMPLATES = ROOT / "automation" / "n8n" / "templates"


def test_profiles_expose_versioned_mapping() -> None:
    for channel in Channel:
        profile = get_channel_profile(channel, TEST_FORMAT)
        assert profile.mapping_version == profile.profile_version == "test-v1"
        assert set(profile.status_map) >= {
            "created",
            "in_preparation",
            "ready",
            "in_transit",
            "delivered",
            "cancelled",
            "failed",
        }


def test_templates_use_injected_mapping_and_mapping_version() -> None:
    templates = sorted(TEMPLATES.glob("*.json"))
    assert len(templates) == 8
    for path in templates:
        content = path.read_text(encoding="utf-8")
        assert "__STATUS_MAP__" in content
        assert "__MAPPING_VERSION__" in content
        assert "JSON.parse(\"__STATUS_MAP__\")" not in content
