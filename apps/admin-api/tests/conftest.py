from __future__ import annotations

import os
import uuid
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
os.environ.setdefault("ADMIN_PANEL_BASE_URL", "https://panel.example.com")
os.environ.setdefault(
    "OPERATOR_MFA_ENCRYPTION_KEY", "dGVzdC1vbmx5LWtleS10ZXN0LW9ubHkta2V5LXRlc3Q="
)
os.environ.setdefault("INTEGRATIONS_MODE", "fake")
os.environ.setdefault("SECRET_STORE", "memory")
os.environ.setdefault("N8N_TEMPLATE_DIR", str(ROOT / "automation" / "n8n" / "templates"))
os.environ.setdefault("PLATFORM_DOMAIN", "localhost")
os.environ.setdefault("MEDUSA_IMAGE", "medusa-tenant:local")
os.environ.setdefault("TENANTS_ADMIN_DATABASE_URL", "")

from admin_api.api.deps import get_session, get_session_factory, get_stack  # noqa: E402
from admin_api.api.v1 import (  # noqa: E402
    admin_channels,
    admin_licenses,
    admin_tenants,
    admin_webhooks,
)
from admin_api.core.config import get_settings  # noqa: E402
from admin_api.core.security import OperatorPrincipal  # noqa: E402
from admin_api.db import models  # noqa: E402,F401
from admin_api.db.base import Base  # noqa: E402
from admin_api.domain.operators import OperatorRole  # noqa: E402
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


class TemporaryDatabase:
    """Database of a single test, with the interface of a testcontainers PostgreSQL."""

    def __init__(self, url: str) -> None:
        import psycopg

        self._url = url
        info = psycopg.conninfo.conninfo_to_dict(url)
        self.username = str(info["user"])
        self.password = str(info["password"])
        self._host, self._port = str(info["host"]), int(info["port"])
        self.dbname = f"test_{uuid.uuid4().hex[:12]}"

    def _admin(self, statement: str) -> None:
        import psycopg

        with psycopg.connect(self._url, autocommit=True) as connection:
            connection.execute(statement)

    def start(self) -> None:
        self._admin(f'CREATE DATABASE "{self.dbname}"')

    def stop(self) -> None:
        self._admin(f'DROP DATABASE IF EXISTS "{self.dbname}" WITH (FORCE)')

    def get_container_host_ip(self) -> str:
        return self._host

    def get_exposed_port(self, _port: int) -> int:
        return self._port


@pytest.fixture(scope="session")
def postgres_server_url():
    """TEST_POSTGRES_URL is for machines where the Docker SDK cannot reach the daemon.

    Start that server with infra/compose/docker-compose.test.yml.
    """
    external_url = os.environ.get("TEST_POSTGRES_URL")
    if external_url:
        yield external_url
        return
    if not _docker_available():
        pytest.skip("Docker daemon is not available for testcontainers")
    from testcontainers.postgres import PostgresContainer

    container = PostgresContainer("postgres:16-alpine", driver=None)
    container.start()
    yield container.get_connection_url()
    container.stop()


@pytest.fixture
def postgres_container(postgres_server_url: str):
    database = TemporaryDatabase(postgres_server_url)
    database.start()
    yield database
    database.stop()


@pytest_asyncio.fixture
async def redis_client():
    """An empty database of a real Redis. TEST_REDIS_URL is like TEST_POSTGRES_URL.

    It is erased, so the address must be of a server only for tests.
    """
    url = os.environ.get("TEST_REDIS_URL")
    if not url:
        pytest.skip("TEST_REDIS_URL is required")
    from redis.asyncio import Redis

    async with Redis.from_url(url) as client:
        await client.flushdb()
        yield client
        await client.flushdb()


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
        subject="test-operator", role=OperatorRole.ADMIN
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
    monkeypatch.setattr(
        admin_licenses,
        "enqueue_license_operation",
        lambda operation_id: calls.append(("license", str(operation_id))),
    )
    monkeypatch.setattr(
        admin_channels,
        "enqueue_channel_change",
        lambda change_id: calls.append(("channel", str(change_id))),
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
    app.dependency_overrides[get_session_factory] = lambda: session_factory
    app.dependency_overrides[get_stack] = lambda: fake_stack
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client
    app.dependency_overrides.clear()
