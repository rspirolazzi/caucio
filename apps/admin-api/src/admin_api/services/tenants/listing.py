from __future__ import annotations

import unicodedata

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.domain.ingestion import ChannelSourceConfig, SourceConfigStatus
from admin_api.domain.tenant import Tenant, TenantChannel, TenantStatus
from admin_api.schemas.tenants import TenantListItem, TenantPage


def _slug_like(search: str) -> str:
    """As the search would look inside a slug, which has no accents. Other signs stay."""
    plain = unicodedata.normalize("NFKD", search).encode("ascii", "ignore").decode("ascii")
    return "-".join(plain.lower().split())


def _conditions(
    *, search: str | None, country_code: str | None, plan_code: str | None, status: TenantStatus | None
) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    term = (search or "").strip()
    if term:
        # `autoescape`: `%` and `_` are characters of the name, not wildcards.
        matches = [Tenant.name.icontains(term, autoescape=True)]
        if slug := _slug_like(term):
            matches.append(Tenant.slug.contains(slug, autoescape=True))
        conditions.append(or_(*matches))
    if country_code:
        conditions.append(Tenant.country_code == country_code)
    if plan_code:
        conditions.append(Tenant.plan_code == plan_code)
    if status:
        conditions.append(Tenant.status == status)
    return conditions


async def list_tenants(
    session: AsyncSession,
    *,
    search: str | None = None,
    country_code: str | None = None,
    plan_code: str | None = None,
    status: TenantStatus | None = None,
    page: int = 1,
    page_size: int = 25,
) -> TenantPage:
    """From newest to oldest, with the channels counted in the same query."""
    conditions = _conditions(
        search=search, country_code=country_code, plan_code=plan_code, status=status
    )
    total = await session.scalar(select(func.count(Tenant.id)).where(*conditions))
    channels_total = (
        select(func.count())
        .select_from(TenantChannel)
        .where(TenantChannel.tenant_id == Tenant.id)
        .scalar_subquery()
    )
    # A configured channel always has its secret.
    channels_active = (
        select(func.count(ChannelSourceConfig.id))
        .where(
            ChannelSourceConfig.tenant_id == Tenant.id,
            ChannelSourceConfig.status == SourceConfigStatus.CONFIGURED,
        )
        .scalar_subquery()
    )
    query = select(
        Tenant.id.label("tenant_id"),
        Tenant.name,
        Tenant.slug,
        Tenant.country_code,
        Tenant.plan_code,
        Tenant.status,
        Tenant.created_at,
        channels_active.label("channels_active"),
        channels_total.label("channels_total"),
    )
    rows = await session.execute(
        query.where(*conditions)
        # The id decides between two of the same instant: no page repeats or loses a tenant.
        .order_by(Tenant.created_at.desc(), Tenant.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    return TenantPage(
        items=[TenantListItem.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total or 0,
    )
