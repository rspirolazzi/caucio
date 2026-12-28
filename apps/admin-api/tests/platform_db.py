"""Platform database created with the real migrations."""

from __future__ import annotations

import os
import subprocess
import sys

from tests.node_helpers import ROOT


def platform_url(database) -> str:
    host, port = database.get_container_host_ip(), database.get_exposed_port(5432)
    return (
        f"postgresql+asyncpg://{database.username}:{database.password}"
        f"@{host}:{port}/{database.dbname}"
    )


def alembic(database, *arguments: str) -> str:
    """In another process: the migrations start their own event loop."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=ROOT / "apps" / "admin-api",
        env={**os.environ, "DATABASE_URL": platform_url(database)},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return result.stdout
