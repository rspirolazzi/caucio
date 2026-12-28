from __future__ import annotations

from typing import Any

from fastapi.routing import APIRoute
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from admin_api.core.logging import get_logger
from admin_api.services.activity import ActivityEntry, finish_activity, outcome_of

logger = get_logger(__name__)


def operation_name(route: APIRoute) -> str:
    """`create_tenant_endpoint` is `createTenant`, in the API document and in the activity."""
    first, *others = route.name.removesuffix("_endpoint").split("_")
    return first + "".join(word.capitalize() for word in others)


class OperatorResponseMiddleware:
    """Complete the activity that `authorize_operator` started, before the client knows the result."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith(("/admin/", "/auth/")):
            await self.app(scope, receive, send)
            return
        state = Request(scope).state

        async def send_completed(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
                status = int(message["status"])
                await self._finish(state, status, getattr(state, "error_code", None))
            await send(message)

        try:
            await self.app(scope, receive, send_completed)
        except Exception:
            await self._finish(state, 500, "INTERNAL_ERROR")
            raise

    async def _finish(self, state: Any, status: int, error_code: str | None) -> None:
        entry: ActivityEntry | None = getattr(state, "activity", None)
        if entry is None or entry.id is None:
            return
        state.activity = None
        try:
            await finish_activity(
                state.activity_sessions,
                entry,
                outcome=outcome_of(status),
                error_code=error_code if status >= 400 else None,
            )
        except Exception:  # noqa: BLE001
            # The action already happened. The entry stays without a result, which says so.
            logger.exception("operator_activity_not_completed", action=entry.action)
