from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
import pytest
import respx

from admin_api.domain.channels import Channel
from admin_api.integrations.convoy import ConvoyAdapter
from admin_api.integrations.keygate import KeygateAdapter
from admin_api.integrations.medusa import MedusaAdapter
from admin_api.integrations.n8n import N8nAdapter
from admin_api.integrations.protocols import IntegrationError, ProvisioningContext
from admin_api.services.ingestion.channel_profiles import TEST_FORMAT, get_channel_profile

PROFILE = get_channel_profile(Channel.RAPPI, TEST_FORMAT)


def context(*, channels: list[Channel] | None = None) -> ProvisioningContext:
    return ProvisioningContext(
        tenant_id=uuid.uuid4(),
        attempt_id=uuid.uuid4(),
        slug="cliente-demo",
        tenant_name="Cliente Demo",
        country_code="AR",
        plan_code="starter",
        channels=tuple(channels or [Channel.RAPPI]),
        platform_domain="localhost",
    )


@respx.mock
@pytest.mark.asyncio
async def test_keygate_adapter_creates_license_for_tenant() -> None:
    ctx = context()
    respx.get("http://keygate.test/api/v1/admin/licenses").mock(
        return_value=httpx.Response(
            200, json={"success": True, "data": {"licenses": []}}
        )
    )
    respx.get("http://keygate.test/api/v1/admin/plans").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "plans": [
                        {"id": "plan-9", "slug": "plan-pro"},
                        {"id": "plan-1", "slug": "plan-starter"},
                    ]
                },
            },
        )
    )
    create = respx.post("http://keygate.test/api/v1/admin/licenses").mock(
        return_value=httpx.Response(
            201,
            json={
                "success": True,
                "data": {"id": "license-1", "license_key": "key-1"},
            },
        )
    )
    adapter = KeygateAdapter(
        base_url="http://keygate.test",
        token="token",
        product_id="product-1",
        license_email="operator@platform.test",
    )
    customer = await adapter.ensure_customer(ctx)
    license_result = await adapter.ensure_license(customer, ctx)
    assert customer.external_id == str(ctx.tenant_id)
    assert license_result.ref.external_id == "license-1"
    assert license_result.license_key == "key-1"
    sent = json.loads(create.calls.last.request.content)
    assert sent["plan_id"] == "plan-1"
    assert sent["email"] == "operator@platform.test"


@respx.mock
@pytest.mark.asyncio
async def test_keygate_adapter_rejects_a_plan_that_does_not_exist() -> None:
    respx.get("http://keygate.test/api/v1/admin/licenses").mock(
        return_value=httpx.Response(200, json={"success": True, "data": {"licenses": []}})
    )
    respx.get("http://keygate.test/api/v1/admin/plans").mock(
        return_value=httpx.Response(200, json={"success": True, "data": {"plans": []}})
    )
    adapter = KeygateAdapter(
        base_url="http://keygate.test",
        token="token",
        product_id="product-1",
        license_email="operator@platform.test",
    )
    ctx = context()
    with pytest.raises(IntegrationError) as error:
        await adapter.ensure_license(await adapter.ensure_customer(ctx), ctx)
    assert error.value.code == "KEYGATE_PLAN_NOT_FOUND"


@respx.mock
@pytest.mark.asyncio
async def test_keygate_adapter_reuses_existing_license_key() -> None:
    ctx = context()
    respx.get("http://keygate.test/api/v1/admin/licenses").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": {"licenses": [{"id": "license-1", "status": "active"}]},
            },
        )
    )
    respx.get("http://keygate.test/api/v1/admin/licenses/license-1/key").mock(
        return_value=httpx.Response(
            200, json={"success": True, "data": {"license_key": "key-1"}}
        )
    )
    adapter = KeygateAdapter(
        base_url="http://keygate.test",
        token="token",
        product_id="product-1",
        license_email="operator@platform.test",
    )
    customer = await adapter.ensure_customer(ctx)
    license_result = await adapter.ensure_license(customer, ctx)
    assert license_result.ref.external_id == "license-1"
    assert license_result.license_key == "key-1"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_adapter_reuses_project() -> None:
    respx.get("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": [
                    {"uid": "project-9", "name": "tenant-otro"},
                    {"uid": "project-1", "name": "platform-ingestion"},
                ]
            },
        )
    )
    respx.put("http://convoy.test/api/v1/projects/project-1").mock(
        return_value=httpx.Response(202, json={"data": {"uid": "project-1"}})
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="token")
    result = await adapter.ensure_project()
    assert result.external_id == "project-1"


def n8n_adapter() -> N8nAdapter:
    root = Path(__file__).resolve().parents[4]
    return N8nAdapter(
        base_url="http://n8n.test",
        token="key",
        template_dir=str(root / "automation" / "n8n" / "templates"),
    )


@respx.mock
@pytest.mark.asyncio
async def test_n8n_adapter_clones_workflow_template() -> None:
    workflows = "http://n8n.test/api/v1/workflows"
    # The filter by name of n8n returns partial matches: this one is of another tenant.
    other = {"id": "workflow-9", "name": f"{context().slug}-rappi-workflow-2"}
    respx.get(workflows).mock(return_value=httpx.Response(200, json={"data": [other]}))
    create = respx.post(workflows).mock(return_value=httpx.Response(200, json={"id": "workflow-1"}))
    activate = respx.post(f"{workflows}/workflow-1/activate").mock(
        return_value=httpx.Response(200, json={"id": "workflow-1", "active": True})
    )
    workflow = await n8n_adapter().ensure_workflow(Channel.RAPPI, context(), profile=PROFILE)
    assert workflow.external_id == "workflow-1"
    assert workflow.metadata["template_version"]
    assert activate.called
    # n8n answers 400 to any other field.
    body = json.loads(create.calls[0].request.content)
    assert set(body) == {"name", "nodes", "connections", "settings"}


@respx.mock
@pytest.mark.asyncio
async def test_n8n_adapter_updates_its_own_workflow_and_credential() -> None:
    api, slug = "http://n8n.test/api/v1", context().slug
    respx.get(f"{api}/workflows").mock(
        side_effect=[
            httpx.Response(200, json={"data": [{"id": "9", "name": "x"}], "nextCursor": "n"}),
            httpx.Response(200, json={"data": [{"id": "1", "name": f"{slug}-rappi-workflow"}]}),
        ]
    )
    update = respx.put(f"{api}/workflows/1").mock(return_value=httpx.Response(200, json={"id": "1"}))
    respx.post(f"{api}/workflows/1/activate").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{api}/credentials").mock(
        return_value=httpx.Response(
            200, json={"data": [{"id": "8", "name": "medusa-otro"}, {"id": "2", "name": f"medusa-{slug}"}]}
        )
    )
    patch = respx.patch(f"{api}/credentials/2").mock(
        return_value=httpx.Response(200, json={"id": "2"})
    )
    adapter = n8n_adapter()
    workflow = await adapter.ensure_workflow(Channel.RAPPI, context(), profile=PROFILE)
    assert workflow.external_id == "1"
    credential = await adapter.ensure_credential(context(), header_name="X-Token", token="t")
    assert credential.external_id == "2"
    assert update.called and patch.called


@respx.mock
@pytest.mark.asyncio
async def test_n8n_adapter_deletes_only_the_objects_of_the_tenant(monkeypatch) -> None:
    monkeypatch.setattr("admin_api.integrations.n8n.DELETE_WAIT_SECONDS", 0)
    api = "http://n8n.test/api/v1"
    respx.get(f"{api}/workflows").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"id": "1", "name": "a-rappi-workflow"}, {"id": "9", "name": "a-b-rappi-workflow"}]},
        )
    )
    respx.get(f"{api}/credentials").mock(
        return_value=httpx.Response(
            200, json={"data": [{"id": "2", "name": "medusa-a"}, {"id": "8", "name": "medusa-a-b"}]}
        )
    )
    # respx has no route for the objects of the other tenant, so deleting them would fail.
    stop = respx.post(f"{api}/workflows/1/deactivate").mock(return_value=httpx.Response(200))
    workflow = respx.delete(f"{api}/workflows/1").mock(
        side_effect=[httpx.Response(409), httpx.Response(200, json={})]
    )
    credential = respx.delete(f"{api}/credentials/2").mock(return_value=httpx.Response(404))
    await n8n_adapter().delete_tenant("a")
    assert (stop.call_count, workflow.call_count, credential.call_count) == (1, 2, 1)


@respx.mock
@pytest.mark.asyncio
async def test_medusa_adapter_health_uses_tenant_endpoint(settings) -> None:
    respx.get("http://medusa-1:9000/health").mock(
        return_value=httpx.Response(200, json={"status": "ok"})
    )
    fake_docker = object()
    adapter = MedusaAdapter(settings, fake_docker)  # type: ignore[arg-type]
    result = await adapter.health(
        type("Ref", (), {"external_id": "medusa-1", "metadata": {}})()
    )
    assert result.healthy is True
    assert result.component == "medusa"


@respx.mock
async def test_n8n_adapter_deletes_a_single_channel() -> None:
    workflows = "http://n8n.test/api/v1/workflows"
    found = {"data": [{"id": str(i), "name": f"a-{name}-workflow"} for i, name in enumerate(("glovo", "rappi"))]}
    respx.get(workflows).mock(return_value=httpx.Response(200, json=found))
    respx.post(f"{workflows}/1/deactivate").mock(return_value=httpx.Response(200))
    deleted = respx.delete(f"{workflows}/1").mock(return_value=httpx.Response(200, json={}))
    await n8n_adapter().delete_channel("a", Channel.RAPPI)
    assert deleted.call_count == 1
    # Without a workflow there is nothing to do.
    await n8n_adapter().delete_channel("a", Channel.CABIFY)
