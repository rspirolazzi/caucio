from __future__ import annotations

import json
import uuid

import structlog

from admin_api.core.logging import configure_logging, redact_sensitive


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


LINK_TOKEN = f"{uuid.uuid4()}.{'aB3_-' * 8}xyz"


def test_redacts_credentials_contacts_and_link_tokens() -> None:
    event = {
        "credentials": {"host": "smtp.example.com", "user": "u"},
        "email": "ana@example.com",
        "phone": "+5491155550000",
        "telegram_chat_id": "123",
        "action_url": f"https://track.example.com/demo#{LINK_TOKEN}",
        "detail": ["rejected for ana.perez+1@mail.example.com today"],
        "destination_masked": "a***@example.com",
        "delivery_id": "8f14e45f-ceea-467f-ab1e-2f3b5d6c7a88:1",
    }
    redacted = redact_sensitive(None, "info", event)
    assert redacted == {
        **dict.fromkeys(("credentials", "email", "phone", "telegram_chat_id"), "***"),
        "action_url": "https://track.example.com/demo#***",
        "detail": ["rejected for *** today"],
        "destination_masked": "a***@example.com",
        "delivery_id": "8f14e45f-ceea-467f-ab1e-2f3b5d6c7a88:1",
    }


def test_the_text_of_an_exception_is_redacted(capsys) -> None:
    configure_logging()
    try:
        # A new logger, because the ones already used keep their configuration.
        logger = structlog.get_logger("redaction")
        try:
            raise ValueError(f"parameters: ('ana@example.com', '{LINK_TOKEN}')")
        except ValueError:
            logger.exception("failed")
    finally:
        structlog.reset_defaults()
    output = capsys.readouterr().out
    assert "ValueError" in json.loads(output)["exception"]
    assert "ana@example.com" not in output
    assert LINK_TOKEN not in output
