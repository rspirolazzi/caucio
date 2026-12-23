from __future__ import annotations

import hashlib
import json
from pathlib import Path

from admin_api.domain.channels import Channel
from admin_api.integrations.http_base import HttpAdapter
from admin_api.integrations.protocols import (
    ExternalRef,
    HealthResult,
    IntegrationError,
    ProvisioningContext,
)
from admin_api.services.ingestion.channel_profiles import get_channel_profile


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

    async def capabilities(self) -> bool:
        response = await self._request("GET", "/api/v1/projects", params={"limit": 1})
        if response.status_code == 200:
            return True
        if response.status_code in {401, 403, 404}:
            return False
        self._require_success(response)
        return False

    async def ensure_project(self, ctx: ProvisioningContext) -> ExternalRef:
        if not await self.capabilities():
            raise IntegrationError(
                "N8N_PROJECTS_UNAVAILABLE", "The installed n8n edition does not expose projects"
            )
        name = f"tenant-{ctx.slug}"
        response = await self._request("GET", "/api/v1/projects", params={"name": name})
        item: dict | None = None
        if response.status_code == 200:
            items = self._items(response.json())
            item = items[0] if items else None
        elif response.status_code != 404:
            self._require_success(response)
        if item is None:
            created = await self._request(
                "POST", "/api/v1/projects", json={"name": name}
            )
            data = self._require_success(created)
            if not isinstance(data, dict):
                raise IntegrationError("N8N_PROJECT_FAILED", "Invalid n8n project response")
            item = data
        project_id = item.get("id") or item.get("projectId")
        if not project_id:
            raise IntegrationError("N8N_PROJECT_FAILED", "n8n did not return a project id")
        return ExternalRef(str(project_id))

    async def ensure_credential(
        self,
        project_ref: ExternalRef,
        ctx: ProvisioningContext,
        *,
        name: str,
        header_name: str,
        token: str,
    ) -> ExternalRef:
        response = await self._request(
            "GET",
            "/api/v1/credentials",
            params={"projectId": project_ref.external_id, "name": name},
        )
        if response.status_code == 200:
            for item in self._items(response.json()):
                credential_id = item.get("id")
                if credential_id:
                    updated = await self._request(
                        "PATCH",
                        f"/api/v1/credentials/{credential_id}",
                        json={
                            "name": name,
                            "type": "httpHeaderAuth",
                            "data": {"name": header_name, "value": token},
                            "projectId": project_ref.external_id,
                        },
                    )
                    if updated.status_code not in {404, 405}:
                        self._require_success(updated, ok=(200, 201, 204))
                    return ExternalRef(str(credential_id), {"name": name})
        elif response.status_code != 404:
            self._require_success(response)
        created = await self._request(
            "POST",
            "/api/v1/credentials",
            json={
                "name": name,
                "type": "httpHeaderAuth",
                "data": {"name": header_name, "value": token},
                "projectId": project_ref.external_id,
            },
        )
        data = self._require_success(created)
        if not isinstance(data, dict) or not data.get("id"):
            raise IntegrationError("N8N_CREDENTIAL_FAILED", "n8n did not return a credential id")
        return ExternalRef(str(data["id"]), {"name": name})

    def _template(self, channel: Channel) -> tuple[str, str]:
        path = self.template_dir / f"{channel.value}.json"
        if not path.is_file():
            raise IntegrationError(
                "N8N_TEMPLATE_NOT_FOUND",
                f"No workflow template is registered for {channel.value}",
            )
        content = path.read_text(encoding="utf-8")
        version = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
        try:
            json.loads(content)
        except json.JSONDecodeError as exc:
            raise IntegrationError(
                "N8N_TEMPLATE_INVALID", f"Template for {channel.value} is not valid JSON"
            ) from exc
        return content, version

    @staticmethod
    def _replace_placeholders(content: str, parameters: dict[str, str]) -> str:
        for key, value in parameters.items():
            escaped = json.dumps(value)[1:-1]
            content = content.replace(f"__{key.upper()}__", escaped)
        return content

    async def ensure_workflow(
        self,
        project_ref: ExternalRef,
        channel: Channel,
        ctx: ProvisioningContext,
        *,
        credential_ref: ExternalRef | None = None,
        parameters: dict[str, str] | None = None,
    ) -> ExternalRef:
        content, version = self._template(channel)
        values: dict[str, str] = {
            "tenant_slug": ctx.slug,
            "channel": channel.value,
            "webhook_path": f"webhooks/{ctx.slug}/{channel.value}",
            "medusa_base_url": f"http://medusa-backend-{ctx.slug}:9000",
            "medusa_credential_id": (
                credential_ref.external_id if credential_ref is not None else ""
            ),
        }
        profile = get_channel_profile(channel)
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
        name = f"{ctx.slug}-{channel.value}-workflow"
        response = await self._request(
            "GET",
            "/api/v1/workflows",
            params={"projectId": project_ref.external_id, "name": name},
        )
        item: dict | None = None
        if response.status_code == 200:
            items = self._items(response.json())
            item = items[0] if items else None
        elif response.status_code != 404:
            self._require_success(response)
        payload = {
            **template,
            "name": name,
            "active": False,
            "projectId": project_ref.external_id,
        }
        if item is None:
            created = await self._request("POST", "/api/v1/workflows", json=payload)
            data = self._require_success(created)
            if not isinstance(data, dict):
                raise IntegrationError("N8N_WORKFLOW_FAILED", "Invalid n8n workflow response")
            item = data
        else:
            workflow_id = item.get("id")
            if workflow_id:
                updated = await self._request(
                    "PATCH",
                    f"/api/v1/workflows/{workflow_id}",
                    json=payload,
                )
                if updated.status_code not in {404, 405}:
                    data = self._require_success(updated)
                    if isinstance(data, dict):
                        item = {**item, **data}
        workflow_id = item.get("id")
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

    async def activate_workflow(self, workflow_ref: ExternalRef) -> None:
        response = await self._request(
            "POST", f"/api/v1/workflows/{workflow_ref.external_id}/activate"
        )
        if response.status_code in {404, 405}:
            # Some n8n editions activate through the workflow update API.
            updated = await self._request(
                "PATCH",
                f"/api/v1/workflows/{workflow_ref.external_id}",
                json={"active": True},
            )
            self._require_success(updated, ok=(200, 201))
            return
        self._require_success(response, ok=(200, 201, 204))

    async def delete_project(self, project_ref: ExternalRef) -> None:
        response = await self._request(
            "DELETE", f"/api/v1/projects/{project_ref.external_id}"
        )
        if response.status_code == 404:
            return
        self._require_success(response, ok=(200, 201, 204))

    async def health(self) -> HealthResult:
        return await self._health("/healthz")
