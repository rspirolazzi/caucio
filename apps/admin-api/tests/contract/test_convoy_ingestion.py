from __future__ import annotations

import json
import uuid

import httpx
import pytest
import respx

from admin_api.domain.channels import Channel
from admin_api.integrations.convoy import ConvoyAdapter
from admin_api.integrations.convoy_read import count_pending
from admin_api.integrations.protocols import ExternalRef, IntegrationError, ProvisioningContext
from admin_api.services.ingestion.channel_profiles import TEST_FORMAT, get_channel_profile


def context(channel: Channel = Channel.RAPPI) -> ProvisioningContext:
    return ProvisioningContext(
        tenant_id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        attempt_id=uuid.uuid4(),
        slug="cliente-demo",
        tenant_name="Cliente Demo",
        country_code="AR",
        plan_code="starter",
        channels=(channel,),
        platform_domain="localhost",
    )


@respx.mock
@pytest.mark.asyncio
async def test_convoy_creates_the_shared_incoming_project() -> None:
    respx.get("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    create = respx.post("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(
            201,
            json={
                "data": {
                    "project": {"uid": "project-1"},
                    "api_key": {"key": "project-api-key"},
                }
            },
        )
    )
    adapter = ConvoyAdapter(
        base_url="http://convoy.test",
        token="personal-token",
        organisation_id="org-1",
        retry_policy={"type": "exponential", "duration": 30, "retry_count": 5},
    )
    result = await adapter.ensure_project()
    assert result.external_id == "project-1"
    # This key opens the data of every tenant, so it never leaves the adapter.
    assert result.metadata == {}
    request = create.calls[0].request
    assert request.headers["Authorization"] == "Bearer personal-token"
    assert request.url.params["orgID"] == "org-1"
    body = json.loads(request.content)
    assert (body["name"], body["type"]) == ("platform-ingestion", "incoming")
    assert body["config"]["strategy"] == {
        "type": "exponential",
        "duration": 30,
        "retry_count": 5,
    }
    assert body["config"]["signature"] == {
        "header": "X-Convoy-Signature",
        "versions": [{"hash": "SHA256", "encoding": "hex"}],
    }
    assert body["config"]["replay_attacks_prevention_enabled"] is True
    assert body["config"]["add_event_id_trace_headers"] is True


@respx.mock
@pytest.mark.asyncio
async def test_convoy_source_has_hmac_idempotency_profile_and_url() -> None:
    respx.get("http://convoy.test/api/v1/projects/project-1/sources").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    create = respx.post("http://convoy.test/api/v1/projects/project-1/sources").mock(
        return_value=httpx.Response(
            201,
            json={
                "data": {
                    "source": {
                        "uid": "source-1",
                        "url": "http://convoy.test/ingest/source-1",
                    }
                }
            },
        )
    )
    profile = get_channel_profile(Channel.RAPPI, TEST_FORMAT)
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    result = await adapter.ensure_source(
        type("Ref", (), {"external_id": "project-1", "metadata": {}})(),  # type: ignore[arg-type]
        Channel.RAPPI,
        ctx=context(),
        profile=profile,
        hmac_secret="hmac-secret",
    )
    assert result.external_id == "source-1"
    assert result.metadata["url"] == "http://convoy.test/ingest/source-1"
    request = create.calls[0].request
    assert request.headers["Authorization"] == "Bearer personal-token"
    body = json.loads(request.content)
    assert body["type"] == "http"
    assert body["idempotency_keys"] == ["request.body.event_id"]
    assert body["verifier"]["hmac"]["header"] == "X-Test-Signature"
    assert body["verifier"]["hmac"]["hash"] == "SHA256"
    assert body["verifier"]["hmac"]["encoding"] == "hex"
    assert body["verifier"]["hmac"]["secret"] == "hmac-secret"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_endpoint_is_per_channel_with_owner_url_and_secret() -> None:
    respx.get("http://convoy.test/api/v1/projects/project-1/endpoints").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    create = respx.post("http://convoy.test/api/v1/projects/project-1/endpoints").mock(
        return_value=httpx.Response(
            201,
            json={"data": {"endpoint": {"uid": "endpoint-rappi"}}},
        )
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    result = await adapter.ensure_endpoint(
        type("Ref", (), {"external_id": "project-1", "metadata": {}})(),  # type: ignore[arg-type]
        Channel.RAPPI,
        ctx=context(),
        webhook_url="https://n8n.test/webhook/webhooks/cliente-demo/rappi",
        endpoint_secret="endpoint-secret",
    )
    assert result.external_id == "endpoint-rappi"
    body = json.loads(create.calls[0].request.content)
    assert body["name"] == "cliente-demo-rappi-endpoint"
    assert body["owner_id"] == "11111111-1111-1111-1111-111111111111"
    assert body["url"] == "https://n8n.test/webhook/webhooks/cliente-demo/rappi"
    assert body["secret"] == "endpoint-secret"
    assert create.calls[0].request.headers["Authorization"] == "Bearer personal-token"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_subscription_overrides_retry_policy() -> None:
    respx.get("http://convoy.test/api/v1/projects/project-1/subscriptions").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    create = respx.post("http://convoy.test/api/v1/projects/project-1/subscriptions").mock(
        return_value=httpx.Response(201, json={"data": {"subscription": {"uid": "sub-1"}}})
    )
    update = respx.put("http://convoy.test/api/v1/projects/project-1/subscriptions/sub-1").mock(
        return_value=httpx.Response(202, json={"data": {"uid": "sub-1"}})
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    retry = {"type": "exponential", "duration": 30, "retry_count": 5}
    result = await adapter.ensure_subscription(
        type("Ref", (), {"external_id": "project-1", "metadata": {}})(),  # type: ignore[arg-type]
        type("Ref", (), {"external_id": "source-1", "metadata": {}})(),  # type: ignore[arg-type]
        type("Ref", (), {"external_id": "endpoint-1", "metadata": {}})(),  # type: ignore[arg-type]
        Channel.RAPPI,
        ctx=context(),
        retry_policy=retry,
    )
    assert result.external_id == "sub-1"
    body = json.loads(create.calls[0].request.content)
    assert body["source_id"] == "source-1"
    assert body["endpoint_id"] == "endpoint-1"
    assert json.loads(update.calls[0].request.content)["retry_config"] == {
        "type": "exponential",
        "duration": "30s",
        "retry_count": 5,
    }
    assert create.calls[0].request.headers["Authorization"] == "Bearer personal-token"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_project_with_another_name_is_never_touched() -> None:
    """Convoy ignores the name in the query: it lists every project of the organisation."""
    respx.get("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(
            200, json={"data": [{"uid": "project-other", "name": "tenant-otro"}]}
        )
    )
    respx.post("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(201, json={"data": {"project": {"uid": "project-new"}}})
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    # An update of the other project would fail: respx has no route for it.
    assert (await adapter.ensure_project()).external_id == "project-new"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_project_limit_has_its_own_code() -> None:
    respx.get("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    respx.post("http://convoy.test/api/v1/projects").mock(
        return_value=httpx.Response(
            400, json={"message": "your instance has reached it's project limit"}
        )
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    with pytest.raises(IntegrationError) as error:
        await adapter.ensure_project()
    assert error.value.code == "CONVOY_PROJECT_LIMIT"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_source_is_found_by_name_in_a_later_page() -> None:
    sources = "http://convoy.test/api/v1/projects/project-1/sources"
    other = {"uid": "source-9", "name": "cliente-demo-pedidosya-source", "url": "http://other"}
    mine = {"uid": "source-1", "name": "cliente-demo-rappi-source", "url": "http://mine"}
    more = {"has_next_page": True, "next_page_cursor": "source-9"}
    respx.get(sources).mock(
        side_effect=[
            httpx.Response(200, json={"data": {"content": [other], "pagination": more}}),
            httpx.Response(200, json={"data": {"content": [mine], "pagination": {}}}),
        ]
    )
    update = respx.put(f"{sources}/source-1").mock(
        return_value=httpx.Response(202, json={"data": mine})
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    result = await adapter.ensure_source(
        ExternalRef("project-1"),
        Channel.RAPPI,
        ctx=context(),
        profile=get_channel_profile(Channel.RAPPI, TEST_FORMAT),
    )
    assert (result.external_id, result.metadata["url"]) == ("source-1", "http://mine")
    body = json.loads(update.calls[0].request.content)
    assert body["type"] == "http"
    assert "verifier" not in body


@respx.mock
@pytest.mark.asyncio
async def test_convoy_hmac_update_keeps_the_name_and_type() -> None:
    url = "http://convoy.test/api/v1/projects/project-1/sources/source-1"
    respx.get(url).mock(
        return_value=httpx.Response(200, json={"data": {"name": "mine", "type": "http"}})
    )
    update = respx.put(url).mock(return_value=httpx.Response(202, json={"data": {}}))
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    await adapter.update_source(
        ExternalRef("project-1"),
        "source-1",
        profile=get_channel_profile(Channel.RAPPI, TEST_FORMAT),
        hmac_secret="hmac-secret",
    )
    body = json.loads(update.calls[0].request.content)
    assert (body["name"], body["type"]) == ("mine", "http")
    assert body["verifier"]["hmac"]["secret"] == "hmac-secret"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_search_has_no_page_limit() -> None:
    """The project has the objects of every tenant: a limit would create duplicates."""
    sources = "http://convoy.test/api/v1/projects/project-1/sources"
    more = {"has_next_page": True, "next_page_cursor": "next"}
    other = {"uid": "other", "name": "other"}
    mine = {"uid": "source-1", "name": "cliente-demo-rappi-source"}
    pages = [{"content": [other], "pagination": more}] * 15 + [{"content": [mine]}]
    respx.get(sources).mock(
        side_effect=[httpx.Response(200, json={"data": page}) for page in pages]
    )
    respx.put(f"{sources}/source-1").mock(return_value=httpx.Response(202, json={"data": mine}))
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    result = await adapter.ensure_source(
        ExternalRef("project-1"),
        Channel.RAPPI,
        ctx=context(),
        profile=get_channel_profile(Channel.RAPPI, TEST_FORMAT),
    )
    assert result.external_id == "source-1"


@respx.mock
@pytest.mark.asyncio
async def test_convoy_deletes_only_the_objects_of_the_tenant() -> None:
    project = "http://convoy.test/api/v1/projects/project-1"
    deleted = []
    gone = {
        "subscriptions": httpx.Response(200, json={}),
        "sources": httpx.Response(404, json={"message": "source not found"}),
        "endpoints": httpx.Response(400, json={"message": "endpoint not found"}),
    }
    for kind, answer in gone.items():
        items = [
            {"uid": slug, "name": f"{slug}-rappi-{kind[:-1]}"}
            for slug in ("cliente-demo", "cliente-demo-2", "otro")
        ]
        respx.get(f"{project}/{kind}").mock(
            return_value=httpx.Response(200, json={"data": {"content": items}})
        )
        # respx has no route for the objects of the other tenants, so deleting them would fail.
        deleted.append(respx.delete(f"{project}/{kind}/cliente-demo").mock(return_value=answer))
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    await adapter.delete_tenant(ExternalRef("project-1"), "cliente-demo")
    assert [route.call_count for route in deleted] == [1, 1, 1]


@respx.mock
@pytest.mark.asyncio
async def test_convoy_reads_only_the_channel_of_the_tenant() -> None:
    project = "http://convoy.test/api/v1/projects/project-1"
    empty = httpx.Response(200, json={"data": {"content": []}})
    events = respx.get(f"{project}/events").mock(return_value=empty)
    deliveries = respx.get(f"{project}/eventdeliveries").mock(return_value=empty)
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    await adapter.list_events("project-1", source_id="source-1")
    await adapter.list_event_deliveries("project-1", endpoint_id="endpoint-1")
    assert events.calls[0].request.url.params["sourceId"] == "source-1"
    assert deliveries.calls[0].request.url.params["endpointId"] == "endpoint-1"


@respx.mock
async def test_the_pending_deliveries_are_of_any_date() -> None:
    """Without dates, Convoy leaves out what is older than seven days."""
    route = respx.get("http://convoy.test/api/v1/projects/p/eventdeliveries").respond(
        200, json={"data": {"content": [{"uid": "1", "status": "Scheduled"}]}}
    )
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    assert await count_pending(adapter, project_id="p", endpoint_id="e") == 1
    sent = route.calls.last.request.url.params
    assert sent["startDate"] == "1970-01-01T00:00:00" and "endDate" in sent


@respx.mock
async def test_convoy_deletes_a_single_channel() -> None:
    project = "http://convoy.test/api/v1/projects/project-1"
    order = []

    def answer(request: httpx.Request) -> httpx.Response:
        order.append(request.url.path.rsplit("/", 2)[1])
        return httpx.Response(400, json={"message": "endpoint not found"})

    for kind in ("subscriptions", "sources", "endpoints"):
        items = [
            {"uid": f"{slug}-{channel}", "name": f"{slug}-{channel}-{kind[:-1]}"}
            for slug in ("demo", "demo-2")
            for channel in ("rappi", "glovo")
        ]
        respx.get(f"{project}/{kind}").mock(
            return_value=httpx.Response(200, json={"data": {"content": items}})
        )
        # Without a route for the other channel, deleting it would fail.
        respx.delete(f"{project}/{kind}/demo-rappi").mock(side_effect=answer)
    adapter = ConvoyAdapter(base_url="http://convoy.test", token="personal-token")
    await adapter.delete_channel(ExternalRef("project-1"), "demo", Channel.RAPPI)
    assert order == ["subscriptions", "sources", "endpoints"]
