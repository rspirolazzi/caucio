from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import MutableMapping
from typing import Any

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_SENSITIVE_PARTS = ("secret", "password", "token", "authorization", "api_key", "apikey", "credential")
# Contact data and notification content. Exact names: masked fields can be logged.
_SENSITIVE_KEYS = {
    "email", "phone", "telegram_chat_id", "recipient", "destination", "content", "subject", "body",
    # Second factor of the operators.
    "code", "recovery_codes", "otpauth_uri", "cookie",
}

# Values that can appear inside other texts, such as the message of an exception. A masked
# address does not match.
_SENSITIVE_VALUES = re.compile(
    r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.[A-Za-z0-9_-]{43}"  # token of a tracking link
    r"|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"  # email address
)


_CORRELATION_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def _is_sensitive(key: str) -> bool:
    lowered = key.lower()
    return lowered in _SENSITIVE_KEYS or any(part in lowered for part in _SENSITIVE_PARTS)


def _redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "***" if _is_sensitive(str(key)) else _redact_value(val)
            for key, val in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, str):
        return _SENSITIVE_VALUES.sub("***", value)
    return value


def redact_sensitive(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> dict[str, Any]:
    return _redact_value(dict(event_dict))


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), format="%(message)s")
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            # After the exceptions are turned into text, which can carry contact data.
            redact_sensitive,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> Any:
    return structlog.get_logger(name or "admin_api")


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        received = request.headers.get("X-Correlation-ID", "")
        # It is stored and logged, so any other text is replaced.
        correlation_id = received if _CORRELATION_ID.fullmatch(received) else str(uuid.uuid4())
        request.state.correlation_id = correlation_id
        structlog.contextvars.bind_contextvars(correlation_id=correlation_id)
        started = time.perf_counter()
        logger = get_logger("admin_api.http")
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "http_request_failed",
                method=request.method,
                path=request.url.path,
                duration_seconds=round(time.perf_counter() - started, 4),
            )
            structlog.contextvars.clear_contextvars()
            raise
        duration = round(time.perf_counter() - started, 4)
        response.headers["X-Correlation-ID"] = correlation_id
        logger.info(
            "http_request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_seconds=duration,
        )
        structlog.contextvars.clear_contextvars()
        return response
