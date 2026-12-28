from __future__ import annotations

import httpx
import pytest
import respx

from admin_api.domain.channels import Channel
from admin_api.integrations.convoy import MAX_PAGES, ConvoyAdapter
from admin_api.services.ingestion.source_config import get_source_config
from tests.helpers import ADMIN_HEADERS, active_tenant, intake_tenant, run_attempt


async def _provisioned(db_session, settings, stack):
    result = await intake_tenant(db_session, channels=["rappi"])
    await run_attempt(
        db_session,
        attempt_id=result.attempt.id,
        stack=stack,
        settings=settings,
    )
    config = await get_source_config(db_session, result.tenant.id, Channel.RAPPI)
    assert config is not None
    project = stack.state.convoy
    project["events"] = [
        {
            "id": "evt-1",
            "source_id": config.source_id,
            "created_at": "2026-01-01T10:00:00Z",
        },
        {
            "id": "evt-2",
            "source_id": config.source_id,
            "created_at": "2026-01-01T11:00:00Z",
        },
    ]
    project["event_deliveries"] = [
        {
            "id": "del-1",
            "endpoint_id": config.endpoint_id,
            "event_id": "evt-1",
            "status": "success",
            "num_trials": 1,
            "created_at": "2026-01-01T10:00:01Z",
            "updated_at": "2026-01-01T10:00:02Z",
        },
        {
            "id": "del-2",
            "endpoint_id": config.endpoint_id,
            "event_id": "evt-2",
            "status": "failed",
            "num_trials": 3,
            "last_error": "Medusa returned 500",
            "created_at": "2026-01-01T11:00:01Z",
            "updated_at": "2026-01-01T11:00:05Z",
        },
    ]
    return result, config


@pytest.mark.asyncio
async def test_webhook_metrics_are_aggregated_from_convoy(
    db_session, settings, fake_stack, client
) -> None:
    result, _ = await _provisioned(db_session, settings, fake_stack)
    response = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-metrics",
        headers={"Authorization": "Bearer test-token"},
        params={"channel": "rappi", "from": "2026-01-01T00:00:00Z", "to": "2026-01-02T00:00:00Z"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["tenant_id"] == str(result.tenant.id)
    assert data["from"].startswith("2026-01-01T00:00:00")
    assert data["items"] == [
        {
            "channel": "rappi",
            "received": 2,
            "delivered": 1,
            "failed": 1,
            "discarded": 0,
            "retried": 1,
            "last_error": "Medusa returned 500",
            "truncated": False,
        }
    ]


@pytest.mark.asyncio
async def test_webhook_deliveries_filter_by_status_and_event(
    db_session, settings, fake_stack, client
) -> None:
    result, _ = await _provisioned(db_session, settings, fake_stack)
    headers = {"Authorization": "Bearer test-token"}
    response = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-deliveries",
        headers=headers,
        params={"channel": "rappi", "status": "failed"},
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["delivery_id"] == "del-2"
    assert items[0]["attempts"] == 3
    assert items[0]["last_error"] == "Medusa returned 500"
    assert items[0]["status"] == "failed"
    assert items[0]["channel"] == "rappi"

    by_event = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-deliveries",
        headers=headers,
        params={"channel": "rappi", "event_id": "evt-1"},
    )
    assert [item["event_id"] for item in by_event.json()["items"]] == ["evt-1"]

    limited = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-deliveries",
        headers=headers,
        params={"channel": "rappi", "limit": 1},
    )
    assert len(limited.json()["items"]) == 1
    assert limited.json()["next_cursor"] == "1"
    next_page = await client.get(
        f"/admin/tenants/{result.tenant.id}/webhook-deliveries",
        headers=headers,
        params={"channel": "rappi", "limit": 1, "cursor": "1"},
    )
    assert len(next_page.json()["items"]) == 1
    assert next_page.json()["items"][0]["delivery_id"] != limited.json()["items"][0]["delivery_id"]


@pytest.mark.asyncio
async def test_tenants_of_the_shared_project_never_see_each_other(
    db_session, settings, fake_stack, client
) -> None:
    busy, config = await _provisioned(db_session, settings, fake_stack)
    quiet = await intake_tenant(db_session, name="Otra Tienda", channels=["rappi"])
    await run_attempt(
        db_session, attempt_id=quiet.attempt.id, stack=fake_stack, settings=settings
    )
    other = await get_source_config(db_session, quiet.tenant.id, Channel.RAPPI)
    assert other.convoy_project_id == config.convoy_project_id
    assert other.source_id != config.source_id
    headers = {"Authorization": "Bearer test-token"}
    period = {"from": "2026-01-01T00:00:00Z", "to": "2026-01-02T00:00:00Z"}
    for tenant, received in ((busy.tenant, 2), (quiet.tenant, 0)):
        url = f"/admin/tenants/{tenant.id}"
        metrics = await client.get(f"{url}/webhook-metrics", headers=headers, params=period)
        assert metrics.json()["items"][0]["received"] == received
        assert metrics.json()["items"][0]["failed"] == received // 2
        deliveries = await client.get(f"{url}/webhook-deliveries", headers=headers)
        assert len(deliveries.json()["items"]) == received


# --- With the answers of Convoy

CONVOY = "http://convoy.test/api/v1/projects/convoy-project-shared"
DAY = {"from": "2026-01-10T00:00:00Z", "to": "2026-01-11T00:00:00Z"}
IN_CONVOY = {"startDate": "2026-01-10T00:00:00", "endDate": "2026-01-11T00:05:00"}
BUYER = {"name": "Ana Compradora", "email": "ana@example.com", "phone": "+5491100000000"}


@pytest.fixture
async def convoy(db_session, client, fake_stack, settings, monkeypatch):
    """`convoy(resource, items)` answers what the platform asks to Convoy."""
    tenant = await active_tenant(
        db_session, client, fake_stack, settings, channels=["rappi", "glovo"]
    )
    monkeypatch.setattr(
        fake_stack, "convoy", ConvoyAdapter(base_url="http://convoy.test", token="t")
    )
    configs = {
        channel: await get_source_config(db_session, tenant.id, channel)
        for channel in (Channel.RAPPI, Channel.GLOVO)
    }
    with respx.mock:

        def answer(resource: str, items: list[dict], *, more: bool = False) -> respx.Route:
            content = {"content": items}
            if more:
                content["pagination"] = {"has_next_page": True, "next_page_cursor": "next"}
            return respx.get(f"{CONVOY}/{resource}").respond(200, json={"data": content})

        async def read(path: str, **params):
            return await client.get(
                f"/admin/tenants/{tenant.id}/{path}",
                headers=ADMIN_HEADERS,
                params={
                    name: value
                    for name, value in {"channel": "rappi", **DAY, **params}.items()
                    if value is not None
                },
            )

        answer.read, answer.configs = read, configs
        yield answer


def _event(config, uid: str, at: str = "2026-01-10T10:00:00Z", **changes) -> dict:
    return {
        "uid": uid, "source_id": config.source_id, "created_at": at,
        "data": {"customer": BUYER}, "raw": str(BUYER), **changes,
    }


def _delivery(config, event_id: str, status: str, at: str = "2026-01-10T10:00:00Z") -> dict:
    return {
        "uid": f"del-{event_id}", "event_id": event_id, "endpoint_id": config.endpoint_id,
        "status": status, "event_metadata": {"uid": event_id, "created_at": at},
        "source_metadata": {"uid": config.source_id},
        "metadata": {"num_trials": 2, "data": {"customer": BUYER}, "raw": str(BUYER)},
        "headers": {"X-Buyer": [BUYER["email"]]}, "description": f"error {event_id}",
        "created_at": at, "updated_at": "2026-01-11T00:03:00Z",
    }


async def test_each_result_has_its_count(convoy) -> None:
    config = convoy.configs[Channel.RAPPI]
    results = {
        "a": "Success", "b": "Failure", "c": "Discarded", "d": "Discarded", "e": "Retry",
        "f": "Scheduled",
    }
    events = convoy("events", [
        *(_event(config, uid) for uid in results),
        # The same order again: Convoy does not deliver it.
        _event(config, "repeated", is_duplicate_event=True),
        _event(config, "before", "2026-01-09T23:59:59Z"),
    ])
    deliveries = convoy("eventdeliveries", [
        *(_delivery(config, uid, status) for uid, status in results.items()),
        _delivery(config, "before", "Success"),
    ])
    response = await convoy.read("webhook-metrics")
    assert response.status_code == 200, response.text
    assert response.json()["items"] == [{
        "channel": "rappi", "received": 6, "delivered": 1, "failed": 1, "discarded": 2,
        "retried": 6, "last_error": "error b", "truncated": False,
    }]
    # Without dates, Convoy would only answer the last seven days.
    for route in (events, deliveries):
        sent = route.calls.last.request.url.params
        assert {name: sent[name] for name in IN_CONVOY} == IN_CONVOY
    assert BUYER["email"] not in response.text


@pytest.mark.parametrize("resource", ["events", "eventdeliveries"])
async def test_it_says_when_it_could_not_count_everything(convoy, resource) -> None:
    config = convoy.configs[Channel.RAPPI]
    convoy("events", [_event(config, "a")], more=resource == "events")
    route = convoy(
        "eventdeliveries", [_delivery(config, "a", "Success")], more=resource != "events"
    )
    [item] = (await convoy.read("webhook-metrics")).json()["items"]
    assert (item["received"], item["truncated"]) == (1, True)
    assert route.call_count == (1 if resource == "events" else MAX_PAGES)
    listed = (await convoy.read("webhook-deliveries")).json()
    assert listed["truncated"] is (resource != "events")


@pytest.mark.parametrize(
    ("status", "asked"),
    [
        ("received", ["Scheduled", "Processing", "Retry"]), ("delivered", ["Success"]),
        ("failed", ["Failure"]), ("discarded", ["Discarded"]),
    ],
)
async def test_the_deliveries_with_a_result(convoy, status, asked) -> None:
    config = convoy.configs[Channel.RAPPI]
    every = ("Scheduled", "Processing", "Retry", "Success", "Failure", "Discarded")
    route = convoy("eventdeliveries", [_delivery(config, value, value) for value in every])
    response = await convoy.read("webhook-deliveries", status=status, event_id=asked[0])
    [item] = response.json()["items"]
    assert (item["event_id"], item["status"]) == (asked[0], status)
    sent = route.calls.last.request.url.params
    assert (sent.get_list("status"), sent["eventId"]) == (asked, asked[0])
    assert {name: sent[name] for name in IN_CONVOY} == IN_CONVOY
    assert set(item) == {
        "event_id", "channel", "delivery_id", "status", "attempts", "last_error",
        "received_at", "delivered_at",
    }
    for value in BUYER.values():
        assert value not in response.text


async def test_the_newest_first_of_every_channel(convoy) -> None:
    rappi, glovo = convoy.configs[Channel.RAPPI], convoy.configs[Channel.GLOVO]
    items = {
        rappi.endpoint_id: [
            _delivery(rappi, "r2", "Success", "2026-01-10T12:00:00Z"),
            _delivery(rappi, "r1", "Success", "2026-01-10T10:00:00Z"),
            _delivery(rappi, "old", "Success", "2026-01-09T10:00:00Z"),
        ],
        glovo.endpoint_id: [_delivery(glovo, "g1", "Failure", "2026-01-10T11:00:00Z")],
    }
    respx.get(f"{CONVOY}/eventdeliveries").mock(side_effect=lambda request: httpx.Response(
        200, json={"data": {"content": items[request.url.params["endpointId"]]}}
    ))
    pages = []
    for cursor in (None, "2"):
        page = await convoy.read("webhook-deliveries", channel=None, limit=2, cursor=cursor)
        pages.append(page.json())
    assert [[item["event_id"] for item in page["items"]] for page in pages] == [
        ["r2", "g1"], ["r1"],
    ]
    assert [page["next_cursor"] for page in pages] == ["2", None]


async def test_what_cannot_be_read_is_not_a_zero(convoy) -> None:
    respx.get(url__startswith=CONVOY).mock(side_effect=httpx.ConnectError("down"))
    for path in ("webhook-metrics", "webhook-deliveries"):
        response = await convoy.read(path)
        assert (response.status_code, response.json()["code"]) == (503, "CONVOY_UNAVAILABLE")
        backwards = await convoy.read(path, **{"from": DAY["to"], "to": DAY["from"]})
        assert (backwards.status_code, backwards.json()["code"]) == (422, "VALIDATION_ERROR")
