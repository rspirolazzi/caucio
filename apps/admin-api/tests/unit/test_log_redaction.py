from __future__ import annotations

from admin_api.core.logging import redact_sensitive


def test_redacts_secret_like_fields() -> None:
    event = {
        "tenant_id": "tenant-1",
        "password": "super-secret",
        "medusa_jwt_secret": "jwt-secret",
        "authorization": "Bearer abc",
        "nested": {"api_token": "token-value", "step": "convoy_project"},
    }
    redacted = redact_sensitive(None, "info", event)
    assert redacted["password"] == "***"
    assert redacted["medusa_jwt_secret"] == "***"
    assert redacted["authorization"] == "***"
    assert redacted["nested"]["api_token"] == "***"
    assert redacted["tenant_id"] == "tenant-1"
    assert redacted["nested"]["step"] == "convoy_project"
