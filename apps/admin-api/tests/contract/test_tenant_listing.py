from __future__ import annotations

import itertools
from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.db.base import Base, utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.tenant import Tenant, TenantChannel, TenantStatus
from admin_api.integrations.protocols import IntegrationError
from admin_api.services.provisioning.queries import load_tenant_detail
from admin_api.services.tenants.listing import list_tenants
from tests.helpers import ADMIN_HEADERS
from tests.platform_db import platform_url

STATUSES = {
    "configured": SourceConfigStatus.CONFIGURED,
    "pending": SourceConfigStatus.PENDING_CREDENTIALS,
    "disabled": SourceConfigStatus.DISABLED,
}


async def add_tenants(session, *tenants: dict) -> None:
    """From oldest to newest."""
    start = utcnow() - timedelta(days=1)
    for number, item in enumerate(tenants):
        tenant = Tenant(
            name=item["name"],
            slug=item.get("slug", f"tenant-{number}"),
            country_code=item.get("country", "AR"),
            plan_code=item.get("plan", "starter"),
            status=item.get("status", TenantStatus.ACTIVE),
            created_at=start + timedelta(minutes=0 if item.get("same_time") else number),
        )
        session.add(tenant)
        await session.flush()
        for channel, state in zip(Channel, item.get("channels", []), strict=False):
            session.add(TenantChannel(tenant_id=tenant.id, channel=channel))
            if state is None:
                continue
            key = f"{number}-{channel.value}"
            session.add(
                ChannelSourceConfig(
                    tenant_id=tenant.id, channel=channel, status=STATUSES[state],
                    convoy_project_id="p", source_id=key, endpoint_id=key, source_url="u",
                    public_url="u", route_name=key, subscription_id=key, n8n_workflow_id=key,
                    hmac_secret_ref="ref" if state != "pending" else None,
                    configured_at=utcnow(), verifier_profile_version="1",
                )
            )
    await session.commit()


async def listing(client, **query):
    response = await client.get("/admin/tenants", headers=ADMIN_HEADERS, params=query)
    assert response.status_code == 200, response.text
    return response.json()


async def names(client, **query) -> list[str]:
    return [item["name"] for item in (await listing(client, **query))["items"]]


async def test_what_each_tenant_shows(client, db_session) -> None:
    await add_tenants(
        db_session,
        {"name": "Vieja", "channels": []},
        {
            "name": "Pizzería Sur", "slug": "pizzeria-sur", "country": "CL", "plan": "pro",
            "channels": ["configured", "configured", "pending", "disabled", None],
        },
    )
    data = await listing(client)
    assert {key: data[key] for key in ("page", "page_size", "total")} == {
        "page": 1, "page_size": 25, "total": 2,
    }
    new, old = data["items"]
    assert new.pop("tenant_id") and new.pop("created_at")
    assert new == {
        "name": "Pizzería Sur", "slug": "pizzeria-sur", "country_code": "CL",
        "plan_code": "pro", "status": "active", "channels_active": 2, "channels_total": 5,
    }
    assert (old["name"], old["channels_active"], old["channels_total"]) == ("Vieja", 0, 0)


async def test_without_tenants(client) -> None:
    assert await listing(client) == {"items": [], "page": 1, "page_size": 25, "total": 0}


async def test_combined_filters(client, db_session) -> None:
    options = list(itertools.product(
        ("AR", "PE"), ("starter", "pro"), (TenantStatus.ACTIVE, TenantStatus.SUSPENDED)
    ))
    await add_tenants(db_session, *(
        {"name": f"{country} {plan} {status.value}", "country": country, "plan": plan,
         "status": status}
        for country, plan, status in options
    ))
    assert len(await names(client, country_code="PE")) == 4
    assert len(await names(client, country_code="PE", plan_code="pro")) == 2
    only = {"country_code": "PE", "plan_code": "pro", "status": "suspended"}
    assert await names(client, **only) == ["PE pro suspended"]
    assert await names(client, **only, search="pro sus") == ["PE pro suspended"]
    data = await listing(client, **only, search="AR")
    assert (data["items"], data["total"]) == ([], 0)
    assert await names(client, plan_code="other") == []


@pytest.mark.parametrize(
    ("search", "expected"),
    [
        ("pizzería", ["Pizzería Ñandú"]),
        ("pizzeria", ["Pizzería Ñandú"]),
        ("PIZZERIA nandu", ["Pizzería Ñandú"]),
        ("  Ñandú ", ["Pizzería Ñandú"]),
        # As characters, not as wildcards.
        ("100%", ["100% Fresco"]),
        ("%", ["100% Fresco"]),
        ("a_b", ["a_b"]),
        ("_", ["a_b"]),
        ("\\", []),
        ("axb", ["axb"]),
        ("otro", []),
        ("   ", ["axb", "a_b", "100 Fresco", "100% Fresco", "Pizzería Ñandú"]),
    ],
)
async def test_search(client, db_session, search, expected) -> None:
    await add_tenants(
        db_session,
        {"name": "Pizzería Ñandú", "slug": "pizzeria-nandu"},
        {"name": "100% Fresco", "slug": "100-fresco"},
        {"name": "100 Fresco", "slug": "100-fresco-2"},
        {"name": "a_b", "slug": "a-b"},
        {"name": "axb", "slug": "axb"},
    )
    assert await names(client, search=search) == expected


@pytest.mark.integration
async def test_the_same_in_postgresql(postgres_container) -> None:
    """Upper case with accents, enumerations and the last checks depend on the database."""
    engine = create_async_engine(platform_url(postgres_container))
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            await add_tenants(
                session,
                {"name": "Pizzería Ñandú", "slug": "pizzeria-nandu", "channels": ["configured", None]},
                {"name": "100% Fresco", "slug": "100-fresco", "status": TenantStatus.SUSPENDED},
                {"name": "100 Fresco", "slug": "100-fresco-2"},
            )
            for search, expected in (("PIZZERÍA ñandú", 1), ("nandu", 1), ("100%", 1), ("_", 0)):
                assert (await list_tenants(session, search=search)).total == expected, search
            [suspended] = (await list_tenants(session, status=TenantStatus.SUSPENDED)).items
            assert suspended.name == "100% Fresco"
            page = await list_tenants(session, page=3, page_size=1)
            assert [(i.channels_active, i.channels_total) for i in page.items] == [(1, 2)]
            assert (await load_tenant_detail(session, page.items[0].tenant_id)).health == []
    finally:
        await engine.dispose()


async def test_pages(client, db_session) -> None:
    # All of the same instant: even so, no page repeats or loses one.
    await add_tenants(db_session, *({"name": f"T{n}", "same_time": True} for n in range(5)))
    pages = [await listing(client, page=page, page_size=2) for page in (1, 2, 3, 4)]
    assert [len(page["items"]) for page in pages] == [2, 2, 1, 0]
    assert {page["total"] for page in pages} == {5}
    assert {item["name"] for page in pages for item in page["items"]} == {
        f"T{n}" for n in range(5)
    }


@pytest.mark.parametrize(
    "query",
    [
        {"page": 0}, {"page": 10**30}, {"page_size": 0}, {"page_size": 101}, {"country_code": "BR"},
        {"status": "other"}, {"search": "x" * 256}, {"plan_code": "x" * 65},
    ],
)
async def test_invalid_queries(client, query) -> None:
    response = await client.get("/admin/tenants", headers=ADMIN_HEADERS, params=query)
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")


async def test_plans(client, fake_stack) -> None:
    fake_stack.state.plans = {"pro": 5, "broken": None, "starter": 2}
    response = await client.get("/admin/plans", headers=ADMIN_HEADERS)
    assert response.json() == {
        "items": [
            {"code": "starter", "max_sources": 2},
            {"code": "pro", "max_sources": 5},
            # Never as unlimited.
            {"code": "broken", "max_sources": None},
        ]
    }


async def test_plans_without_keygate(client, fake_stack, monkeypatch) -> None:
    async def down():
        raise IntegrationError("KEYGATE_UNAVAILABLE", "internal address", transient=True)

    monkeypatch.setattr(fake_stack.keygate, "list_plans", down)
    response = await client.get("/admin/plans", headers=ADMIN_HEADERS)
    assert (response.status_code, response.json()["code"]) == (503, "LICENSE_SERVICE_UNAVAILABLE")
    assert "internal address" not in response.text
