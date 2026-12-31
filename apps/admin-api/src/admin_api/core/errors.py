from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from admin_api.core.logging import get_logger

logger = get_logger(__name__)


class ErrorCode:
    VALIDATION_ERROR = "VALIDATION_ERROR"
    TENANT_NOT_FOUND = "TENANT_NOT_FOUND"
    ATTEMPT_NOT_FOUND = "ATTEMPT_NOT_FOUND"
    TENANT_SLUG_CONFLICT = "TENANT_SLUG_CONFLICT"
    IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
    PROVISIONING_ALREADY_IN_PROGRESS = "PROVISIONING_ALREADY_IN_PROGRESS"
    TENANT_NOT_FAILED = "TENANT_NOT_FAILED"
    CLEANUP_REQUIRED = "CLEANUP_REQUIRED"
    CLEANUP_IN_PROGRESS = "CLEANUP_IN_PROGRESS"
    CLEANUP_NOT_REQUIRED = "CLEANUP_NOT_REQUIRED"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    INVALID_REQUEST = "INVALID_REQUEST"
    SOURCE_CONFIG_NOT_FOUND = "SOURCE_CONFIG_NOT_FOUND"
    CHANNEL_NOT_SELECTED = "CHANNEL_NOT_SELECTED"
    SOURCE_CONFIG_CONFLICT = "SOURCE_CONFIG_CONFLICT"
    CONVOY_UNAVAILABLE = "CONVOY_UNAVAILABLE"
    TRAEFIK_ROUTE_FAILED = "TRAEFIK_ROUTE_FAILED"
    CHANNEL_HMAC_NOT_CONFIGURED = "CHANNEL_HMAC_NOT_CONFIGURED"
    STATE_NOT_FOUND = "STATE_NOT_FOUND"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    INVALID_STATE_CATALOG = "INVALID_STATE_CATALOG"
    STATE_REPLACEMENT_NOT_ALLOWED = "STATE_REPLACEMENT_NOT_ALLOWED"
    STATE_KEY_CONFLICT = "STATE_KEY_CONFLICT"
    STATE_CATALOG_VERSION_CONFLICT = "STATE_CATALOG_VERSION_CONFLICT"
    TENANT_SUSPENDED = "TENANT_SUSPENDED"
    INVALID_RECIPIENT = "INVALID_RECIPIENT"
    DELIVERY_NOT_FOUND = "DELIVERY_NOT_FOUND"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    PROVIDER_REJECTED = "PROVIDER_REJECTED"
    INVALID_TENANT_STATUS = "INVALID_TENANT_STATUS"
    LICENSE_OPERATION_IN_PROGRESS = "LICENSE_OPERATION_IN_PROGRESS"
    LICENSE_OPERATION_INCOMPLETE = "LICENSE_OPERATION_INCOMPLETE"
    LICENSE_OPERATION_NOT_RETRYABLE = "LICENSE_OPERATION_NOT_RETRYABLE"
    LICENSE_OPERATION_NOT_FOUND = "LICENSE_OPERATION_NOT_FOUND"
    LICENSE_REVOKED = "LICENSE_REVOKED"
    LICENSE_MISSING = "LICENSE_MISSING"
    PLAN_SOURCE_LIMIT_EXCEEDED = "PLAN_SOURCE_LIMIT_EXCEEDED"
    PLAN_NOT_FOUND = "PLAN_NOT_FOUND"
    PLAN_LIMIT_MISSING = "PLAN_LIMIT_MISSING"
    LICENSE_SERVICE_UNAVAILABLE = "LICENSE_SERVICE_UNAVAILABLE"
    NOT_FOUND = "NOT_FOUND"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    SETUP_REQUIRED = "SETUP_REQUIRED"
    SETUP_NOT_PENDING = "SETUP_NOT_PENDING"
    INVALID_ORIGIN = "INVALID_ORIGIN"
    WEAK_PASSWORD = "WEAK_PASSWORD"
    INVALID_CODE = "INVALID_CODE"
    PASSWORD_CHANGE_REQUIRED = "PASSWORD_CHANGE_REQUIRED"
    LAST_ADMIN = "LAST_ADMIN"
    OPERATOR_ALREADY_EXISTS = "OPERATOR_ALREADY_EXISTS"
    OPERATOR_NOT_FOUND = "OPERATOR_NOT_FOUND"
    STALE_DATA = "STALE_DATA"
    TENANT_INSTANCE_OUTDATED = "TENANT_INSTANCE_OUTDATED"
    TENANT_INSTANCE_UNAVAILABLE = "TENANT_INSTANCE_UNAVAILABLE"
    USER_ALREADY_EXISTS = "USER_ALREADY_EXISTS"
    MAX_USERS_REACHED = "MAX_USERS_REACHED"
    PANEL_USER_NOT_FOUND = "PANEL_USER_NOT_FOUND"
    CHANNEL_ALREADY_ADDED = "CHANNEL_ALREADY_ADDED"
    LAST_CHANNEL = "LAST_CHANNEL"
    CHANNEL_CHANGE_UNFINISHED = "CHANNEL_CHANGE_UNFINISHED"
    CHANNEL_CHANGE_NOT_RETRYABLE = "CHANNEL_CHANGE_NOT_RETRYABLE"
    CHANNEL_CHANGE_NOT_FOUND = "CHANNEL_CHANGE_NOT_FOUND"
    TENANT_NOT_ACTIVE = "TENANT_NOT_ACTIVE"
    CHANNEL_UNAVAILABLE = "CHANNEL_UNAVAILABLE"
    CHANNEL_CREDENTIALS_REJECTED = "CHANNEL_CREDENTIALS_REJECTED"
    CHANNEL_STORE_NOT_FOUND = "CHANNEL_STORE_NOT_FOUND"
    CHANNEL_STORE_IN_USE = "CHANNEL_STORE_IN_USE"
    CHANNEL_CONNECTED = "CHANNEL_CONNECTED"
    CHANNEL_NOT_CONNECTED = "CHANNEL_NOT_CONNECTED"
    CHANNEL_ORDERS_OPEN = "CHANNEL_ORDERS_OPEN"


class AppError(Exception):
    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        detail: str,
        title: str | None = None,
        errors: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.headers = headers
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.title = title or _default_title(status_code)
        self.errors = errors or []


class UnauthorizedError(AppError):
    def __init__(
        self, detail: str = "Authentication is required", *, code: str = ErrorCode.UNAUTHORIZED
    ) -> None:
        super().__init__(
            status_code=401,
            code=code,
            detail=detail,
            title="Unauthorized",
        )


class ForbiddenError(AppError):
    def __init__(
        self,
        detail: str = "The operator lacks the required permission",
        *,
        code: str = ErrorCode.FORBIDDEN,
    ) -> None:
        super().__init__(
            status_code=403,
            code=code,
            detail=detail,
            title="Forbidden",
        )


class NotFoundError(AppError):
    def __init__(self, *, code: str = ErrorCode.TENANT_NOT_FOUND, detail: str) -> None:
        super().__init__(status_code=404, code=code, detail=detail, title="Not Found")


class ConflictError(AppError):
    def __init__(
        self, *, code: str, detail: str, errors: list[dict[str, Any]] | None = None
    ) -> None:
        super().__init__(
            status_code=409, code=code, detail=detail, title="Conflict", errors=errors
        )


class ValidationAppError(AppError):
    def __init__(
        self,
        detail: str = "The request is invalid",
        errors: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(
            status_code=422,
            code=ErrorCode.VALIDATION_ERROR,
            detail=detail,
            title="Validation Error",
            errors=errors,
        )


class ServiceUnavailableError(AppError):
    def __init__(self, detail: str = "A required service is unavailable") -> None:
        super().__init__(
            status_code=503,
            code=ErrorCode.SERVICE_UNAVAILABLE,
            detail=detail,
            title="Service Unavailable",
        )


def _default_title(status_code: int) -> str:
    return {
        400: "Bad Request",
        401: "Unauthorized",
        403: "Forbidden",
        404: "Not Found",
        409: "Conflict",
        422: "Validation Error",
        500: "Internal Server Error",
        503: "Service Unavailable",
    }.get(status_code, "Error")


def problem_payload(
    *,
    status_code: int,
    title: str,
    detail: str,
    code: str,
    errors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "about:blank",
        "title": title,
        "status": status_code,
        "detail": detail,
        "code": code,
    }
    if errors:
        payload["errors"] = errors
    return payload


def _json_problem(
    request: Request,
    *,
    status_code: int,
    title: str,
    detail: str,
    code: str,
    errors: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    # For the activity of the operators, which keeps the code and never the text.
    request.state.error_code = code
    if request.url.path.startswith("/internal/"):
        return JSONResponse(
            status_code=status_code, content={"code": code, "message": detail}, headers=headers
        )
    return JSONResponse(
        status_code=status_code,
        content=problem_payload(
            status_code=status_code,
            title=title,
            detail=detail,
            code=code,
            errors=errors,
        ),
        headers=headers,
        media_type="application/problem+json",
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return _json_problem(
            request,
            status_code=exc.status_code,
            title=exc.title,
            detail=exc.detail,
            code=exc.code,
            errors=exc.errors,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors: list[dict[str, Any]] = []
        for item in exc.errors():
            loc = [str(part) for part in item.get("loc", ()) if part not in ("body", "query", "path")]
            errors.append(
                {
                    "field": ".".join(loc) or "body",
                    "code": str(item.get("type", "invalid")),
                    "message": str(item.get("msg", "Invalid value")),
                }
            )
        return _json_problem(
            request,
            status_code=422,
            title="Validation Error",
            detail="The request did not pass validation",
            code=ErrorCode.VALIDATION_ERROR,
            errors=errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        code = {
            401: ErrorCode.UNAUTHORIZED,
            403: ErrorCode.FORBIDDEN,
            404: ErrorCode.NOT_FOUND,
        }.get(exc.status_code, f"HTTP_{exc.status_code}")
        return _json_problem(
            request,
            status_code=exc.status_code,
            title=_default_title(exc.status_code),
            detail=detail,
            code=code,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_api_error", error=str(exc))
        return _json_problem(
            request,
            status_code=500,
            title="Internal Server Error",
            detail="An unexpected error occurred",
            code=ErrorCode.INTERNAL_ERROR,
        )
