from __future__ import annotations

import asyncio
import time

import docker

from admin_api.integrations.protocols import (
    ContainerSpec,
    ExternalRef,
    HealthResult,
    IntegrationError,
    SecretStore,
)


class DockerRuntime:
    def __init__(self, secret_store: SecretStore) -> None:
        self._client = docker.from_env()
        self._secret_store = secret_store

    async def ensure_container(self, spec: ContainerSpec) -> ExternalRef:
        secret_values: dict[str, str] = {}
        for env_name, secret_ref in spec.secret_environment.items():
            try:
                secret_values[env_name] = await self._secret_store.read(secret_ref.store_reference)
            except IntegrationError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise IntegrationError(
                    "SECRET_STORE_UNAVAILABLE",
                    f"Could not resolve secret for {env_name}",
                    transient=True,
                ) from exc

        environment = {**spec.environment, **secret_values}

        def _run() -> str:
            try:
                self._client.networks.get(spec.network)
            except docker.errors.NotFound:
                self._client.networks.create(spec.network, driver="bridge")
            try:
                container = self._client.containers.get(spec.name)
                if container.status != "running":
                    container.start()
                return container.name
            except docker.errors.NotFound:
                pass
            container = self._client.containers.run(
                spec.image,
                name=spec.name,
                detach=True,
                environment=environment,
                labels=spec.labels,
                mem_limit=spec.memory_limit,
                nano_cpus=int(spec.cpu_limit * 1_000_000_000),
                network=spec.network,
                command=list(spec.command) if spec.command else None,
            )
            return container.name

        try:
            name = await asyncio.to_thread(_run)
        except docker.errors.APIError as exc:
            raise IntegrationError(
                "DOCKER_RUNTIME_ERROR", "Docker could not create the tenant container"
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise IntegrationError(
                "DOCKER_RUNTIME_ERROR", "Docker runtime is unavailable", transient=True
            ) from exc
        return ExternalRef(name, {"network": spec.network, "labels": spec.labels})

    async def remove_container(self, name: str) -> None:
        def _remove() -> None:
            try:
                self._client.containers.get(name).remove(force=True)
            except docker.errors.NotFound:
                return

        try:
            await asyncio.to_thread(_remove)
        except docker.errors.APIError as exc:
            raise IntegrationError(
                "DOCKER_RUNTIME_ERROR", "Docker could not remove the tenant container"
            ) from exc

    async def get_container_status(self, name: str) -> str:
        def _status() -> str:
            try:
                return self._client.containers.get(name).status
            except docker.errors.NotFound:
                return "missing"

        try:
            return await asyncio.to_thread(_status)
        except Exception as exc:  # noqa: BLE001
            raise IntegrationError(
                "DOCKER_RUNTIME_ERROR", "Docker runtime is unavailable", transient=True
            ) from exc

    async def wait_healthy(self, name: str, timeout: float) -> HealthResult:
        started = time.monotonic()
        while time.monotonic() - started < timeout:
            status = await self.get_container_status(name)
            if status == "running":
                return HealthResult("docker", True, latency_ms=0)
            if status in {"exited", "dead"}:
                return HealthResult("docker", False, error_code="CONTAINER_EXITED")
            await asyncio.sleep(1.0)
        return HealthResult("docker", False, error_code="CONTAINER_HEALTH_TIMEOUT")
