"""SC-002: with 500 tenants, a page or a search takes less than 2 seconds in 95 % of the cases."""

from __future__ import annotations

import random
import statistics
import time
import uuid
from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.tenant import Tenant, TenantChannel, TenantStatus
from admin_api.services.tenants.listing import list_tenants
from tests.platform_db import alembic, platform_url

TENANTS = 500
LIMIT_SECONDS = 2.0
CHANNELS = [Channel.RAPPI, Channel.GLOVO, Channel.PEDIDOSYA]


def tenant_rows(index: int) -> list:
    tenant_id = uuid.uuid4()
    rows = [
        Tenant(
            id=tenant_id,
            name=f"Panadería Ñandú {index}",
            slug=f"panaderia-nandu-{index}",
            country_code=["AR", "CL", "PE", "BO"][index % 4],
            plan_code="pro" if index % 2 else "starter",
            status=TenantStatus.SUSPENDED if index % 10 == 0 else TenantStatus.ACTIVE,
            created_at=utcnow() - timedelta(minutes=index),
        )
    ]
    for channel in CHANNELS:
        rows.append(TenantChannel(tenant_id=tenant_id, channel=channel))
        rows.append(
            ChannelSourceConfig(
                tenant_id=tenant_id,
                channel=channel,
                status=SourceConfigStatus.CONFIGURED,
                convoy_project_id="project",
                source_id=str(uuid.uuid4()),
                source_url="http://convoy.example.com/source",
                public_url="http://webhooks.example.com/source",
                route_name="route",
                endpoint_id=str(uuid.uuid4()),
                subscription_id="subscription",
                n8n_workflow_id="workflow",
                hmac_secret_ref="reference",
                configured_at=utcnow(),
                verifier_profile_version="1",
            )
        )
    return rows


@pytest.mark.integration
async def test_every_page_and_search_is_fast(postgres_container) -> None:
    alembic(postgres_container, "upgrade", "head")
    engine = create_async_engine(platform_url(postgres_container))
    try:
        async with AsyncSession(engine) as session:
            rows = [tenant_rows(index) for index in range(TENANTS)]
            session.add_all([tenant for tenant, *_ in rows])
            await session.flush()
            session.add_all([item for _, *items in rows for item in items])
            await session.commit()

            queries = [{"page": page} for page in range(1, TENANTS // 25 + 1)]
            queries += [
                {"search": "ñandú"}, {"search": "nandu 49"}, {"search": "nothing like this"},
                {"country_code": "CL"}, {"plan_code": "pro"}, {"status": TenantStatus.SUSPENDED},
                {"search": "panadería", "country_code": "AR", "plan_code": "starter"},
                {"page_size": 100, "page": 5},
            ]
            queries *= 4
            random.Random(1).shuffle(queries)
            durations = []
            for query in queries:
                started = time.perf_counter()
                result = await list_tenants(session, **query)
                durations.append(time.perf_counter() - started)
                if set(query) == {"page"}:
                    assert (result.total, len(result.items)) == (TENANTS, 25)
                    assert all(item.channels_active == 3 for item in result.items)
    finally:
        await engine.dispose()
    # Without ANALYZE and right after the load: the worst plan that PostgreSQL can choose.
    p95 = statistics.quantiles(durations, n=20)[-1]
    print(f"{len(durations)} queries, p95 {p95:.3f} s, slowest {max(durations):.3f} s")
    assert p95 < LIMIT_SECONDS
