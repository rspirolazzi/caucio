from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[3]
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("AUTH_MODE", "dev")
os.environ.setdefault("DEV_BEARER_TOKEN", "test-token")
os.environ.setdefault("INTEGRATIONS_MODE", "fake")
os.environ.setdefault("SECRET_STORE", "memory")
os.environ.setdefault("N8N_TEMPLATE_DIR", str(ROOT / "automation" / "n8n" / "templates"))
os.environ.setdefault("PLATFORM_DOMAIN", "localhost")
os.environ.setdefault("MEDUSA_IMAGE", "medusa-tenant:local")
os.environ.setdefault("TENANTS_ADMIN_DATABASE_URL", "")

from admin_api.api.deps import get_session, get_stack  # noqa: E402
from admin_api.api.v1 import admin_tenants, admin_webhooks  # noqa: E402
from admin_api.core.config import get_settings  # noqa: E402
from admin_api.core.security import OperatorPrincipal  # noqa: E402
from admin_api.db import models  # noqa: E402,F401
from admin_api.db.base import Base  # noqa: E402
from admin_api.integrations.factory import clear_cached_fake_stack  # noqa: E402
from admin_api.integrations.fakes import FakeStack, build_fake_stack  # noqa: E402
from admin_api.main import app  # noqa: E402

ADMIN_HEADERS = {"Authorization": "Bearer test-token"}


def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.fixture(scope="session")
def postgres_container():
    if not _docker_available():
        pytest.skip("Docker daemon is not available for testcontainers")
    from testcontainers.postgres import PostgresContainer

    container = PostgresContainer("postgres:16-alpine")
    container.start()
    yield container
    container.stop()


@pytest.fixture(scope="session")
def redis_container():
    if not _docker_available():
        pytest.skip("Docker daemon is not available for testcontainers")
    from testcontainers.redis import RedisContainer

    container = RedisContainer("redis:7-alpine")
    container.start()
    yield container
    container.stop()


@pytest.fixture
def operator() -> OperatorPrincipal:
    return OperatorPrincipal(
        subject="test-operator", roles=frozenset({"platform_admin"})
    )


@pytest.fixture(autouse=True)
def _isolate_fake_stack():
    clear_cached_fake_stack()
    yield
    clear_cached_fake_stack()


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    test_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(test_engine.sync_engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with test_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield test_engine
    await test_engine.dispose()


@pytest.fixture
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest.fixture
def fake_stack() -> FakeStack:
    return build_fake_stack()


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def enqueue_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        admin_tenants,
        "enqueue_provisioning_task",
        lambda attempt_id: calls.append(("provisioning", str(attempt_id))),
    )
    monkeypatch.setattr(
        admin_tenants,
        "enqueue_cleanup_task",
        lambda attempt_id: calls.append(("cleanup", str(attempt_id))),
    )
    monkeypatch.setattr(
        admin_webhooks,
        "enqueue_sync_ingress_routes",
        lambda tenant_id: calls.append(("routes", str(tenant_id))),
    )
    return calls


@pytest_asyncio.fixture
async def client(
    session_factory: async_sessionmaker[AsyncSession],
    enqueue_calls,
    fake_stack,
) -> AsyncIterator[AsyncClient]:

    async def override_get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_stack] = lambda: fake_stack
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client
    app.dependency_overrides.clear()
