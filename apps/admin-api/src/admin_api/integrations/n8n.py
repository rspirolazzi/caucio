from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

from admin_api.domain.channels import Channel
from admin_api.integrations.http_base import HttpAdapter
from admin_api.integrations.protocols import (
    ExternalRef,
    HealthResult,
    IntegrationError,
    ProvisioningContext,
)
from admin_api.services.ingestion.channel_profiles import ChannelSourceProfile

PAGE_SIZE = 100
DELETE_ATTEMPTS = 20
DELETE_WAIT_SECONDS = 1.0
TRANSLATOR = "__TRANSLATOR__"


def workflow_name(slug: str, channel: Channel) -> str:
    return f"{slug}-{channel.value}-workflow"


def credential_name(slug: str) -> str:
    return f"medusa-{slug}"


class N8nAdapter(HttpAdapter):
    def __init__(self, *, base_url: str, token: str | None, template_dir: str) -> None:
        super().__init__(
            base_url=base_url,
            scope="n8n",
            token=token,
            token_header="X-N8N-API-KEY",
            token_prefix="",
        )
        self.template_dir = Path(template_dir)

    async def _find(self, path: str, name: str) -> dict[str, Any] | None:
        """The filter by name of n8n also returns partial matches, so it is compared here."""
        query: dict[str, Any] = {"limit": PAGE_SIZE}
        while True:
            payload = self._require_success(await self._request("GET", path, params=query))
            for item in self._items(payload):
                if item.get("name") == name:
                    return item
            cursor = payload.get("nextCursor") if isinstance(payload, dict) else None
            if not cursor:
                return None
            query["cursor"] = cursor

    async def ensure_credential(
        self, ctx: ProvisioningContext, *, header_name: str, token: str
    ) -> ExternalRef:
        name = credential_name(ctx.slug)
        body = {
            "name": name,
            "type": "httpHeaderAuth",
            "data": {"name": header_name, "value": token},
        }
        found = await self._find("/api/v1/credentials", name)
        if found:
            response = await self._request("PATCH", f"/api/v1/credentials/{found['id']}", json=body)
        else:
            response = await self._request("POST", "/api/v1/credentials", json=body)
        data = self._require_success(response)
        if not isinstance(data, dict) or not data.get("id"):
            raise IntegrationError("N8N_CREDENTIAL_FAILED", "n8n did not return a credential id")
        return ExternalRef(str(data["id"]), {"name": name})

    @staticmethod
    def _read(path: Path) -> str:
        if not path.is_file():
            raise IntegrationError(
                "N8N_TEMPLATE_NOT_FOUND", f"The workflow template {path.name} does not exist"
            )
        return path.read_text(encoding="utf-8")

    def _template(self, profile: ChannelSourceProfile) -> tuple[str, str, str]:
        """The template, the translator that goes in it, and the version of both."""
        name = profile.n8n_template
        content = self._read(self.template_dir / name)
        translator = ""
        if TRANSLATOR in content:
            # In its own file, so that it can be tested without n8n.
            folder = self.template_dir.parent / "channels" / profile.channel.value
            translator = self._read(folder / "normalize.js")
        version = hashlib.sha256((content + translator).encode("utf-8")).hexdigest()[:12]
        try:
            json.loads(content)
        except json.JSONDecodeError as exc:
            raise IntegrationError(
                "N8N_TEMPLATE_INVALID", f"The workflow template {name} is not valid JSON"
            ) from exc
        return content, translator, version

    @staticmethod
    def _replace_placeholders(content: str, parameters: dict[str, str]) -> str:
        for key, value in parameters.items():
            escaped = json.dumps(value)[1:-1]
            content = content.replace(f"__{key.upper()}__", escaped)
        return content

    async def ensure_workflow(
        self,
        channel: Channel,
        ctx: ProvisioningContext,
        *,
        profile: ChannelSourceProfile,
        credential_ref: ExternalRef | None = None,
        parameters: dict[str, str] | None = None,
    ) -> ExternalRef:
        content, translator, version = self._template(profile)
        values: dict[str, str] = {
            "translator": translator,
            "tenant_slug": ctx.slug,
            "channel": channel.value,
            "webhook_path": f"webhooks/{ctx.slug}/{channel.value}",
            "medusa_base_url": f"http://medusa-backend-{ctx.slug}:9000",
            "medusa_credential_id": (
                credential_ref.external_id if credential_ref is not None else ""
            ),
        }
        values["status_map"] = json.dumps(profile.status_map)
        values["mapping_version"] = profile.mapping_version
        if parameters:
            values.update(parameters)
        content = self._replace_placeholders(content, values)
        try:
            template = json.loads(content)
        except json.JSONDecodeError as exc:
            raise IntegrationError(
                "N8N_TEMPLATE_INVALID", f"Template for {channel.value} is not valid JSON"
            ) from exc
        name = workflow_name(ctx.slug, channel)
        # n8n rejects any other field, for example `active`.
        payload = {key: template[key] for key in ("nodes", "connections", "settings")}
        payload["name"] = name
        found = await self._find("/api/v1/workflows", name)
        if found:
            response = await self._request("PUT", f"/api/v1/workflows/{found['id']}", json=payload)
        else:
            response = await self._request("POST", "/api/v1/workflows", json=payload)
        data = self._require_success(response)
        workflow_id = data.get("id") if isinstance(data, dict) else None
        if not workflow_id:
            raise IntegrationError("N8N_WORKFLOW_FAILED", "n8n did not return a workflow id")
        ref = ExternalRef(
            str(workflow_id),
            {
                "channel": channel.value,
                "template_version": version,
                "webhook_path": values["webhook_path"],
                "mapping_version": values["mapping_version"],
            },
        )
        await self.activate_workflow(ref)
        return ref

    async def _switch_workflow(self, workflow_ref: ExternalRef, action: str) -> None:
        response = await self._request(
            "POST", f"/api/v1/workflows/{workflow_ref.external_id}/{action}"
        )
        self._require_success(response, ok=(200, 201, 204))

    async def activate_workflow(self, workflow_ref: ExternalRef) -> None:
        await self._switch_workflow(workflow_ref, "activate")

    async def deactivate_workflow(self, workflow_ref: ExternalRef) -> None:
        """Its webhook answers with an error from then on, and keeps its address."""
        await self._switch_workflow(workflow_ref, "deactivate")

    async def delete_tenant(self, slug: str) -> None:
        """Delete what this tenant has in the shared instance, also what was never recorded."""
        for channel in Channel:
            await self.delete_channel(slug, channel)
        found = await self._find("/api/v1/credentials", credential_name(slug))
        if found:
            await self._delete(f"/api/v1/credentials/{found['id']}")

    async def delete_channel(self, slug: str, channel: Channel) -> None:
        found = await self._find("/api/v1/workflows", workflow_name(slug, channel))
        if found:
            path = f"/api/v1/workflows/{found['id']}"
            # n8n does not delete an active workflow.
            await self._request("POST", f"{path}/deactivate")
            await self._delete(path)

    async def _delete(self, path: str) -> None:
        for _ in range(DELETE_ATTEMPTS):
            response = await self._request("DELETE", path)
            # 409 while n8n finishes the deactivation.
            if response.status_code != 409:
                break
            await asyncio.sleep(DELETE_WAIT_SECONDS)
        if response.status_code != 404:
            self._require_success(response, ok=(200, 201, 204))

    async def health(self) -> HealthResult:
        return await self._health("/healthz")
