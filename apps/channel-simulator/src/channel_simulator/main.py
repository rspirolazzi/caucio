from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from channel_simulator import control, page, pedidosya, rappi
from channel_simulator.failures import fail_on_request
from channel_simulator.state import State


def create_app(state: State) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        pings = asyncio.create_task(rappi.ping_always(state)) if state.rappi_ping_seconds else None
        yield
        if pings:
            pings.cancel()

    app = FastAPI(
        title="Channel simulator",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.simulator = state
    for module in (rappi, pedidosya, control, page):
        app.include_router(module.router)
    app.middleware("http")(fail_on_request)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app(
    State(
        rappi_expiry_seconds=float(os.environ.get("RAPPI_EXPIRY_SECONDS", "240")),
        rappi_ping_seconds=float(os.environ.get("RAPPI_PING_SECONDS", "60")),
        deliver_to=os.environ.get("DELIVER_TO", ""),
    )
)
