from __future__ import annotations

import asyncio
import json
import uuid
from functools import cached_property
from pathlib import Path
from typing import Any

import docker

from admin_api.integrations.protocols import HealthResult, IntegrationError, SecretRef


class MemorySecretStore:
    def __init__(self) -> None:
        self.values: dict[str, tuple[str, int]] = {}

    async def put(self, name: str, value: str) -> SecretRef:
        version = self.values.get(name, ("", 0))[1] + 1
        self.values[name] = (value, version)
        return SecretRef(name=name, store_reference=name, version=version)

    async def read(self, store_reference: str) -> str:
        if store_reference not in self.values:
            raise IntegrationError("SECRET_NOT_FOUND", "Secret reference not found")
        return self.values[store_reference][0]

    async def delete(self, store_reference: str) -> None:
        self.values.pop(store_reference, None)

    async def health(self) -> HealthResult:
        return HealthResult("secrets", True)


class LocalFileSecretStore:
    def __init__(self, root: str) -> None:
        self.root = Path(root)

    def _path(self, store_reference: str) -> Path:
        return self.root / Path(store_reference).name

    async def put(self, name: str, value: str) -> SecretRef:
        self.root.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4().hex}-{name.replace(':', '_').replace('/', '_')}.json"
        target = self.root / filename
        target.write_text(json.dumps({"name": name, "value": value}), encoding="utf-8")
        return SecretRef(name=name, store_reference=filename, version=1)

    async def read(self, store_reference: str) -> str:
        target = self._path(store_reference)
        if not target.is_file():
            raise IntegrationError("SECRET_NOT_FOUND", "Secret reference not found")
        data: dict[str, Any] = json.loads(target.read_text(encoding="utf-8"))
        return str(data["value"])

    async def delete(self, store_reference: str) -> None:
        target = self._path(store_reference)
        if target.is_file():
            target.unlink()

    async def health(self) -> HealthResult:
        self.root.mkdir(parents=True, exist_ok=True)
        return HealthResult("secrets", True)


class DockerSecretStore:
    """Docker secrets with an in-process read cache.

    Docker's API does not return secret payloads. The worker keeps the values it
    created in this process and injects them through container environment variables.
    A production deployment can replace this adapter with a manager that supports reads.
    """

    def __init__(self) -> None:
        self._cache: dict[str, str] = {}

    @cached_property
    def _client(self) -> Any:
        return docker.from_env()

    async def put(self, name: str, value: str) -> SecretRef:
        def _create() -> tuple[str, int]:
            safe_name = name.replace(":", "-").replace("/", "-")
            try:
                secret = self._client.secrets.create(name=safe_name, data=value.encode("utf-8"))
                return secret.name, 1
            except docker.errors.APIError:
                versioned = f"{safe_name}-{uuid.uuid4().hex[:8]}"
                secret = self._client.secrets.create(
                    name=versioned, data=value.encode("utf-8")
                )
                return secret.name, 2

        try:
            store_reference, version = await asyncio.to_thread(_create)
        except Exception as exc:  # noqa: BLE001 - provider errors are normalized
            raise IntegrationError(
                "DOCKER_SECRET_ERROR", "Could not create the Docker secret", transient=True
            ) from exc
        self._cache[store_reference] = value
        return SecretRef(name=name, store_reference=store_reference, version=version)

    async def read(self, store_reference: str) -> str:
        if store_reference not in self._cache:
            raise IntegrationError(
                "SECRET_READ_UNAVAILABLE",
                "The Docker secret value is not available in this process",
            )
        return self._cache[store_reference]

    async def delete(self, store_reference: str) -> None:
        def _remove() -> None:
            try:
                self._client.secrets.get(store_reference).remove()
            except docker.errors.NotFound:
                return

        await asyncio.to_thread(_remove)
        self._cache.pop(store_reference, None)

    async def health(self) -> HealthResult:
        try:
            await asyncio.to_thread(self._client.ping)
        except Exception:  # noqa: BLE001
            return HealthResult("secrets", False, error_code="SECRET_STORE_UNAVAILABLE")
        return HealthResult("secrets", True)
