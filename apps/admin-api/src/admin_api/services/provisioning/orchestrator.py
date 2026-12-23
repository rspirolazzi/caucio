from __future__ import annotations

import time
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from admin_api.core.config import Settings
from admin_api.core.logging import get_logger
from admin_api.core.metrics import (
    PROVISIONING_ATTEMPTS,
    PROVISIONING_FAILURES,
    PROVISIONING_STEP_DURATION,
)
from admin_api.db.base import utcnow
from admin_api.domain.channels import Channel
from admin_api.domain.provisioning import (
    AttemptStatus,
    CleanupStatus,
    PanelUserRole,
    ProvisioningAttempt,
    ResourceType,
    StepStatus,
)
from admin_api.domain.tenant import Tenant, TenantStatus
from admin_api.integrations.protocols import (
    ContainerSpec,
    ExternalRef,
    IntegrationError,
    ProvisioningContext,
    SecretRef,
    UserSpec,
)
from admin_api.services.ingestion.channel_profiles import get_channel_profile
from admin_api.services.ingestion.source_config import ensure_source_config
from admin_api.services.provisioning.allocation import allocate_redis_index
from admin_api.services.provisioning.health import record_health_results
from admin_api.services.provisioning.state import (
    ensure_secret,
    get_resource,
    get_secret_reference,
    upsert_resource,
)
from admin_api.services.provisioning.steps import (
    build_step_plan,
    ensure_steps,
)

logger = get_logger(__name__)


class ProvisioningFailed(Exception):
    def __init__(self, attempt_id: uuid.UUID, code: str, message: str) -> None:
        super().__init__(message)
        self.attempt_id = attempt_id
        self.code = code
        self.message = message


def _context(tenant: Tenant, attempt: ProvisioningAttempt, settings: Settings) -> ProvisioningContext:
    raw_channels = attempt.request_snapshot.get("channels", [])
    channels: list[Channel] = []
    for value in raw_channels:
        try:
            channels.append(Channel(value))
        except ValueError:
            continue
    if not channels:
        channels = [row.channel for row in tenant.channels]
    raw_users = attempt.request_snapshot.get("initial_users", [])
    contact_email = ""
    if isinstance(raw_users, list):
        for raw_user in raw_users:
            if isinstance(raw_user, dict) and raw_user.get("email"):
                contact_email = str(raw_user["email"])
                break
    return ProvisioningContext(
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        slug=tenant.slug,
        tenant_name=tenant.name,
        country_code=tenant.country_code,
        plan_code=tenant.plan_code,
        channels=tuple(channels),
        platform_domain=settings.platform_domain,
        contact_email=contact_email,
    )


def _ref(resource: Any, resource_type: str) -> ExternalRef:
    if resource is None or not resource.external_id:
        raise IntegrationError(
            "PROVISIONING_STATE_MISSING",
            f"Required resource is missing: {resource_type}",
        )
    return ExternalRef(
        external_id=resource.external_id,
        metadata=dict(resource.resource_metadata or {}),
    )


def _secret_ref(row: Any) -> SecretRef:
    return SecretRef(
        name=row.secret_name,
        store_reference=row.store_reference,
        version=row.version,
    )


async def _secret_value(
    session: AsyncSession,
    *,
    attempt_id: uuid.UUID,
    secret_name: str,
    stack: Any,
) -> tuple[Any, str] | tuple[None, None]:
    row = await get_secret_reference(session, attempt_id=attempt_id, secret_name=secret_name)
    if row is None:
        return None, None
    return row, await stack.secret_store.read(row.store_reference)


async def _project_token(session: AsyncSession, tenant_id: uuid.UUID, stack: Any) -> str | None:
    from admin_api.domain.provisioning import SecretReference

    result = await session.execute(
        select(SecretReference)
        .where(
            SecretReference.tenant_id == tenant_id,
            SecretReference.secret_name == "convoy_project_api_key",
            SecretReference.status == "active",
        )
        .order_by(SecretReference.created_at.desc())
    )
    row = result.scalars().first()
    if row is None:
        return None
    try:
        return await stack.secret_store.read(row.store_reference)
    except IntegrationError:
        return None


def _container_labels(ctx: ProvisioningContext) -> dict[str, str]:
    router = f"tenant-{ctx.slug}"
    return {
        "traefik.enable": "true",
        f"traefik.http.routers.{router}.rule": f"Host(`{ctx.slug}.{ctx.platform_domain}`)",
        f"traefik.http.routers.{router}.entrypoints": "web",
        f"traefik.http.services.{router}.loadbalancer.server.port": "9000",
    }


async def _step_prepare_secrets(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
) -> None:
    for secret_name in (
        "tenant_db_password",
        "medusa_jwt_secret",
        "medusa_cookie_secret",
        "medusa_internal_token",
    ):
        await ensure_secret(
            session,
            tenant_id=tenant.id,
            attempt_id=attempt.id,
            secret_store=stack.secret_store,
            secret_name=secret_name,
        )
    for channel in ctx.channels:
        await ensure_secret(
            session,
            tenant_id=tenant.id,
            attempt_id=attempt.id,
            secret_store=stack.secret_store,
            secret_name=f"convoy_endpoint_secret:{channel.value}",
        )


async def _step_keygate_customer(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
) -> None:
    ref = await stack.keygate.ensure_customer(ctx)
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.KEYGATE_CUSTOMER,
        resource_key="customer",
        external_id=ref.external_id,
        metadata=ref.metadata,
    )


async def _step_keygate_license(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
) -> None:
    customer = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.KEYGATE_CUSTOMER,
            resource_key="customer",
        ),
        "keygate_customer",
    )
    result = await stack.keygate.ensure_license(customer, ctx)
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.KEYGATE_LICENSE,
        resource_key="license",
        external_id=result.ref.external_id,
        metadata=result.ref.metadata,
    )
    await ensure_secret(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        secret_store=stack.secret_store,
        secret_name="keygate_license_key",
        value=result.license_key,
    )


async def _step_convoy_project(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
) -> None:
    ref = await stack.convoy.ensure_project(ctx)
    project_api_key = ref.metadata.pop("project_api_key", None)
    if project_api_key:
        await ensure_secret(
            session,
            tenant_id=tenant.id,
            attempt_id=attempt.id,
            secret_store=stack.secret_store,
            secret_name="convoy_project_api_key",
            value=str(project_api_key),
        )
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.CONVOY_PROJECT,
        resource_key="project",
        external_id=ref.external_id,
        metadata=ref.metadata,
    )


async def _step_convoy_endpoint(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
    channel: Channel,
    settings: Settings,
) -> None:
    project = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.CONVOY_PROJECT,
            resource_key="project",
        ),
        "convoy_project",
    )
    workflow = await get_resource(
        session,
        attempt_id=attempt.id,
        resource_type=ResourceType.N8N_WORKFLOW,
        resource_key=f"workflow:{channel.value}",
    )
    if workflow is None:
        raise IntegrationError("PROVISIONING_STATE_MISSING", "n8n workflow is missing")
    webhook_path = (workflow.resource_metadata or {}).get(
        "webhook_path", f"webhooks/{ctx.slug}/{channel.value}"
    )
    webhook_url = f"{settings.n8n_webhook_base}/webhook/{webhook_path}"
    secret_row, endpoint_secret = await _secret_value(
        session,
        attempt_id=attempt.id,
        secret_name=f"convoy_endpoint_secret:{channel.value}",
        stack=stack,
    )
    if secret_row is None or not endpoint_secret:
        raise IntegrationError("PROVISIONING_STATE_MISSING", "Convoy endpoint secret is missing")
    project_token = await _project_token(session, tenant.id, stack)
    ref = await stack.convoy.ensure_endpoint(
        project,
        channel,
        ctx=ctx,
        webhook_url=webhook_url,
        endpoint_secret=endpoint_secret,
        project_token=project_token,
    )
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.CONVOY_ENDPOINT,
        resource_key=f"endpoint:{channel.value}",
        external_id=ref.external_id,
        metadata=ref.metadata,
    )


async def _step_convoy_source(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
    channel: Channel,
    settings: Settings,
) -> None:
    project = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.CONVOY_PROJECT,
            resource_key="project",
        ),
        "convoy_project",
    )
    endpoint = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.CONVOY_ENDPOINT,
            resource_key=f"endpoint:{channel.value}",
        ),
        "convoy_endpoint",
    )
    workflow = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.N8N_WORKFLOW,
            resource_key=f"workflow:{channel.value}",
        ),
        "n8n_workflow",
    )
    profile = get_channel_profile(channel)
    project_token = await _project_token(session, tenant.id, stack)
    source = await stack.convoy.ensure_source(
        project,
        channel,
        ctx=ctx,
        profile=profile,
        hmac_secret=None,
        project_token=project_token,
    )
    subscription = await stack.convoy.ensure_subscription(
        project,
        source,
        endpoint,
        channel,
        ctx=ctx,
        retry_policy=profile.retry_policy,
        project_token=project_token,
    )
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.CONVOY_SOURCE,
        resource_key=f"source:{channel.value}",
        external_id=source.external_id,
        metadata={"channel": channel.value, **source.metadata},
    )
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.CONVOY_SUBSCRIPTION,
        resource_key=f"subscription:{channel.value}",
        external_id=subscription.external_id,
        metadata={"channel": channel.value},
    )
    endpoint_secret_row = await get_secret_reference(
        session,
        attempt_id=attempt.id,
        secret_name=f"convoy_endpoint_secret:{channel.value}",
    )
    await ensure_source_config(
        session,
        tenant=tenant,
        channel=channel,
        convoy_project_id=project.external_id,
        source_ref=source,
        endpoint_ref=endpoint,
        subscription_ref=subscription,
        workflow_ref=workflow,
        endpoint_secret_ref=(
            endpoint_secret_row.store_reference if endpoint_secret_row else None
        ),
        settings=settings,
    )
    await session.commit()


async def _step_n8n_project(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
    settings: Settings,
) -> None:
    ref = await stack.n8n.ensure_project(ctx)
    token_row, token = await _secret_value(
        session,
        attempt_id=attempt.id,
        secret_name="medusa_internal_token",
        stack=stack,
    )
    if token_row is None or not token:
        raise IntegrationError("PROVISIONING_STATE_MISSING", "Medusa internal token is missing")
    credential = await stack.n8n.ensure_credential(
        ref,
        ctx,
        name=f"medusa-{ctx.slug}",
        header_name=settings.medusa_internal_token_header,
        token=token,
    )
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.N8N_PROJECT,
        resource_key="project",
        external_id=ref.external_id,
        metadata={"credential_id": credential.external_id},
    )


async def _step_n8n_workflow(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
    channel: Channel,
) -> None:
    project_row = await get_resource(
        session,
        attempt_id=attempt.id,
        resource_type=ResourceType.N8N_PROJECT,
        resource_key="project",
    )
    project = _ref(project_row, "n8n_project")
    if project_row is None:
        raise IntegrationError("PROVISIONING_STATE_MISSING", "n8n project is missing")
    credential_id = (project_row.resource_metadata or {}).get("credential_id")
    credential_ref = ExternalRef(str(credential_id)) if credential_id else None
    secret_row, endpoint_secret = await _secret_value(
        session,
        attempt_id=attempt.id,
        secret_name=f"convoy_endpoint_secret:{channel.value}",
        stack=stack,
    )
    if secret_row is None or not endpoint_secret:
        raise IntegrationError("PROVISIONING_STATE_MISSING", "Convoy endpoint secret is missing")
    ref = await stack.n8n.ensure_workflow(
        project,
        channel,
        ctx,
        credential_ref=credential_ref,
        parameters={"convoy_endpoint_secret": endpoint_secret},
    )
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.N8N_WORKFLOW,
        resource_key=f"workflow:{channel.value}",
        external_id=ref.external_id,
        metadata={"channel": channel.value, **ref.metadata},
    )


async def _step_tenant_database(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
    settings: Settings,
) -> None:
    secret_row = await get_secret_reference(
        session, attempt_id=attempt.id, secret_name="tenant_db_password"
    )
    if secret_row is None:
        raise IntegrationError("PROVISIONING_STATE_MISSING", "Database password secret is missing")
    base_name = f"medusa_{ctx.slug.replace('-', '_')}"
    role_name = base_name
    await stack.postgres_admin.ensure_role(role_name, secret_row.store_reference)
    await stack.postgres_admin.ensure_database(base_name, role_name)
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.TENANT_DB_ROLE,
        resource_key="app_role",
        external_id=role_name,
        metadata={"role_name": role_name},
    )
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.TENANT_DB,
        resource_key="database",
        external_id=base_name,
        metadata={"database_name": base_name, "role_name": role_name},
    )
    await allocate_redis_index(
        session, tenant_id=tenant.id, attempt_id=attempt.id, settings=settings
    )


async def _step_medusa_instance(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
    settings: Settings,
) -> None:
    db_resource = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.TENANT_DB,
            resource_key="database",
        ),
        "tenant_db",
    )
    role_resource = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.TENANT_DB_ROLE,
            resource_key="app_role",
        ),
        "tenant_db_role",
    )
    redis_resource = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.REDIS_INDEX,
            resource_key="redis_db_index",
        ),
        "redis_index",
    )
    db_password = await get_secret_reference(
        session, attempt_id=attempt.id, secret_name="tenant_db_password"
    )
    jwt_secret = await get_secret_reference(
        session, attempt_id=attempt.id, secret_name="medusa_jwt_secret"
    )
    cookie_secret = await get_secret_reference(
        session, attempt_id=attempt.id, secret_name="medusa_cookie_secret"
    )
    internal_token_row, internal_token = await _secret_value(
        session,
        attempt_id=attempt.id,
        secret_name="medusa_internal_token",
        stack=stack,
    )
    if (
        db_password is None
        or jwt_secret is None
        or cookie_secret is None
        or internal_token_row is None
        or not internal_token
    ):
        raise IntegrationError("PROVISIONING_STATE_MISSING", "Medusa secrets are missing")

    container_name = f"medusa-backend-{ctx.slug}"
    redis_url = settings.redis_tenant_url_template.format(
        db_index=int(redis_resource.external_id or "0")
    )
    spec = ContainerSpec(
        name=container_name,
        image=settings.medusa_image,
        environment={
            "NODE_ENV": "production",
            "DATABASE_HOST": settings.tenant_db_pgbouncer_host,
            "DATABASE_PORT": str(settings.tenant_db_pgbouncer_port),
            "DATABASE_NAME": db_resource.external_id or "",
            "DATABASE_USER": role_resource.external_id or "",
            "DATABASE_SSL": "false",
            "REDIS_URL": redis_url,
            "MEDUSA_BACKEND_URL": f"http://{container_name}:9000",
        },
        secret_environment={
            "DATABASE_PASSWORD": _secret_ref(db_password),
            "JWT_SECRET": _secret_ref(jwt_secret),
            "COOKIE_SECRET": _secret_ref(cookie_secret),
            "MEDUSA_INTERNAL_TOKEN": _secret_ref(internal_token_row),
        },
        labels=_container_labels(ctx),
        network=settings.platform_docker_network,
    )
    ref = await stack.medusa.ensure_instance(ctx, spec, internal_token=internal_token)
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.MEDUSA_INSTANCE,
        resource_key="instance",
        external_id=ref.external_id,
        metadata={"container_name": ref.external_id, "image": settings.medusa_image},
    )
    await upsert_resource(
        session,
        tenant_id=tenant.id,
        attempt_id=attempt.id,
        resource_type=ResourceType.PROXY_ROUTE,
        resource_key="medusa_admin",
        external_id=f"{ctx.slug}.{ctx.platform_domain}",
        metadata={"labels": spec.labels},
    )


async def _step_medusa_bootstrap(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
) -> None:
    instance = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.MEDUSA_INSTANCE,
            resource_key="instance",
        ),
        "medusa_instance",
    )
    await stack.medusa.run_bootstrap(instance)


async def _step_order_state_catalog(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
) -> None:
    raw_states = attempt.request_snapshot.get("order_states", [])
    if not raw_states:
        return
    instance = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.MEDUSA_INSTANCE,
            resource_key="instance",
        ),
        "medusa_instance",
    )
    _token_row, token = await _secret_value(
        session,
        attempt_id=attempt.id,
        secret_name="medusa_internal_token",
        stack=stack,
    )
    await stack.medusa.create_order_state_catalog(
        instance,
        {
            "client_request_id": f"provisioning-{attempt.id}",
            "base_version": 1,
            "states": raw_states,
            "notes": "Initial custom order states from tenant provisioning",
        },
        internal_token=token,
    )


async def _step_initial_users(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
) -> None:
    instance = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.MEDUSA_INSTANCE,
            resource_key="instance",
        ),
        "medusa_instance",
    )
    raw_users = attempt.request_snapshot.get("initial_users", [])
    users: list[UserSpec] = []
    for item in raw_users:
        try:
            users.append(
                UserSpec(email=str(item["email"]), role=PanelUserRole(item["role"]))
            )
        except (KeyError, ValueError) as exc:
            raise IntegrationError("INVALID_INITIAL_USER", "Initial user data is invalid") from exc
    results = await stack.medusa.ensure_initial_users(instance, ctx, users)
    for result in results:
        await upsert_resource(
            session,
            tenant_id=tenant.id,
            attempt_id=attempt.id,
            resource_type=ResourceType.PANEL_USER,
            resource_key=f"user:{result.email.lower()}",
            external_id=result.external_id,
            metadata={
                "email": result.email,
                "role": result.role.value,
                "must_change_password": True,
            },
        )
        await ensure_secret(
            session,
            tenant_id=tenant.id,
            attempt_id=attempt.id,
            secret_store=stack.secret_store,
            secret_name=f"initial_user_password:{result.external_id}",
            value=result.temporary_password,
        )


async def _step_health_check(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
) -> None:
    instance = _ref(
        await get_resource(
            session,
            attempt_id=attempt.id,
            resource_type=ResourceType.MEDUSA_INSTANCE,
            resource_key="instance",
        ),
        "medusa_instance",
    )
    results = await stack.health_probe.check_all(ctx, instance)
    await record_health_results(
        session, tenant_id=tenant.id, attempt_id=attempt.id, results=results
    )
    unhealthy = [result for result in results if not result.healthy]
    if unhealthy:
        raise IntegrationError(
            "HEALTH_CHECK_FAILED",
            "One or more tenant components are unhealthy: "
            + ", ".join(result.component for result in unhealthy),
        )


async def _step_activate_tenant(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
) -> None:
    tenant.status = TenantStatus.ACTIVE
    attempt.status = AttemptStatus.SUCCEEDED
    attempt.cleanup_status = CleanupStatus.NOT_REQUIRED
    attempt.finished_at = attempt.finished_at or utcnow()
    attempt.current_step = None
    PROVISIONING_ATTEMPTS.labels(status="succeeded").inc()


async def _dispatch_step(
    session: AsyncSession,
    *,
    tenant: Tenant,
    attempt: ProvisioningAttempt,
    stack: Any,
    ctx: ProvisioningContext,
    settings: Settings,
    step_key: str,
) -> None:
    if step_key == "prepare_secrets":
        await _step_prepare_secrets(
            session, tenant=tenant, attempt=attempt, stack=stack, ctx=ctx
        )
    elif step_key == "keygate_customer":
        await _step_keygate_customer(
            session, tenant=tenant, attempt=attempt, stack=stack, ctx=ctx
        )
    elif step_key == "keygate_license":
        await _step_keygate_license(
            session, tenant=tenant, attempt=attempt, stack=stack, ctx=ctx
        )
    elif step_key == "convoy_project":
        await _step_convoy_project(session, tenant=tenant, attempt=attempt, stack=stack, ctx=ctx)
    elif step_key.startswith("convoy_endpoint:"):
        channel = Channel(step_key.split(":", 1)[1])
        await _step_convoy_endpoint(
            session,
            tenant=tenant,
            attempt=attempt,
            stack=stack,
            ctx=ctx,
            channel=channel,
            settings=settings,
        )
    elif step_key.startswith("convoy_source:"):
        channel = Channel(step_key.split(":", 1)[1])
        await _step_convoy_source(
            session,
            tenant=tenant,
            attempt=attempt,
            stack=stack,
            ctx=ctx,
            channel=channel,
            settings=settings,
        )
    elif step_key == "n8n_project":
        await _step_n8n_project(
            session, tenant=tenant, attempt=attempt, stack=stack, ctx=ctx, settings=settings
        )
    elif step_key.startswith("n8n_workflow:"):
        channel = Channel(step_key.split(":", 1)[1])
        await _step_n8n_workflow(
            session,
            tenant=tenant,
            attempt=attempt,
            stack=stack,
            ctx=ctx,
            channel=channel,
        )
    elif step_key == "tenant_database":
        await _step_tenant_database(
            session,
            tenant=tenant,
            attempt=attempt,
            stack=stack,
            ctx=ctx,
            settings=settings,
        )
    elif step_key == "medusa_instance":
        await _step_medusa_instance(
            session,
            tenant=tenant,
            attempt=attempt,
            stack=stack,
            ctx=ctx,
            settings=settings,
        )
    elif step_key == "medusa_bootstrap":
        await _step_medusa_bootstrap(
            session, tenant=tenant, attempt=attempt, stack=stack
        )
    elif step_key == "order_state_catalog":
        await _step_order_state_catalog(
            session, tenant=tenant, attempt=attempt, stack=stack
        )
    elif step_key == "initial_users":
        await _step_initial_users(
            session, tenant=tenant, attempt=attempt, stack=stack, ctx=ctx
        )
    elif step_key == "health_check":
        await _step_health_check(
            session, tenant=tenant, attempt=attempt, stack=stack, ctx=ctx
        )
    elif step_key == "activate_tenant":
        await _step_activate_tenant(session, tenant=tenant, attempt=attempt)
    else:
        raise IntegrationError("UNKNOWN_STEP", f"Unknown provisioning step: {step_key}")


async def _load_attempt_and_tenant(
    session: AsyncSession, attempt_id: uuid.UUID
) -> tuple[ProvisioningAttempt, Tenant]:
    result = await session.execute(
        select(ProvisioningAttempt).where(ProvisioningAttempt.id == attempt_id)
    )
    attempt = result.scalars().first()
    if attempt is None:
        raise IntegrationError("ATTEMPT_NOT_FOUND", "Provisioning attempt not found")
    tenant_result = await session.execute(
        select(Tenant)
        .options(selectinload(Tenant.channels))
        .where(Tenant.id == attempt.tenant_id)
    )
    tenant = tenant_result.scalars().first()
    if tenant is None:
        raise IntegrationError("TENANT_NOT_FOUND", "Tenant not found")
    return attempt, tenant


async def run_provisioning_attempt(
    session: AsyncSession,
    *,
    attempt_id: uuid.UUID,
    stack: Any,
    settings: Settings,
) -> None:
    attempt, tenant = await _load_attempt_and_tenant(session, attempt_id)
    if attempt.status == AttemptStatus.SUCCEEDED:
        return
    if attempt.status == AttemptStatus.FAILED:
        return

    ctx = _context(tenant, attempt, settings)
    attempt.status = AttemptStatus.RUNNING
    attempt.started_at = attempt.started_at or utcnow()
    if attempt.current_step is None:
        await session.commit()

    channels = list(ctx.channels)
    steps = await ensure_steps(session, attempt.id, channels)
    await session.commit()
    step_map = {step.step_key: step for step in steps}
    plan = build_step_plan(channels)

    for spec in plan:
        step = step_map.get(spec.key)
        if step is None:
            continue
        if step.status == StepStatus.SUCCEEDED:
            continue
        step.status = StepStatus.RUNNING
        step.started_at = step.started_at or utcnow()
        step.attempts += 1
        attempt.current_step = spec.key
        await session.commit()
        logger.info(
            "provisioning_step_started",
            tenant_id=str(tenant.id),
            provisioning_id=str(attempt.id),
            step=spec.key,
        )
        started = time.monotonic()
        try:
            await _dispatch_step(
                session,
                tenant=tenant,
                attempt=attempt,
                stack=stack,
                ctx=ctx,
                settings=settings,
                step_key=spec.key,
            )
        except Exception as exc:  # noqa: BLE001 - every failure must trigger rollback state
            code = getattr(exc, "code", "PROVISIONING_ERROR")
            message = str(exc) or "Provisioning step failed"
            step.status = StepStatus.FAILED
            step.finished_at = utcnow()
            step.error_code = str(code)
            step.error_message = message
            attempt.status = AttemptStatus.FAILED
            attempt.cleanup_status = CleanupStatus.PENDING
            attempt.failed_step = spec.key
            attempt.error_code = str(code)
            attempt.error_message = message
            attempt.finished_at = utcnow()
            attempt.current_step = None
            tenant.status = TenantStatus.PROVISIONING_FAILED
            await session.commit()
            PROVISIONING_FAILURES.labels(step=spec.key).inc()
            PROVISIONING_ATTEMPTS.labels(status="failed").inc()
            logger.error(
                "provisioning_step_failed",
                tenant_id=str(tenant.id),
                provisioning_id=str(attempt.id),
                step=spec.key,
                error_code=str(code),
            )
            raise ProvisioningFailed(attempt.id, str(code), message) from exc
        step.status = StepStatus.SUCCEEDED
        step.finished_at = utcnow()
        step.error_code = None
        step.error_message = None
        await session.commit()
        PROVISIONING_STEP_DURATION.labels(step=spec.key).observe(time.monotonic() - started)
        logger.info(
            "provisioning_step_succeeded",
            tenant_id=str(tenant.id),
            provisioning_id=str(attempt.id),
            step=spec.key,
        )

    await session.commit()
    if tenant.status == TenantStatus.ACTIVE:
        return
    if attempt.status == AttemptStatus.RUNNING:
        attempt.status = AttemptStatus.SUCCEEDED
        attempt.cleanup_status = CleanupStatus.NOT_REQUIRED
        attempt.finished_at = utcnow()
        tenant.status = TenantStatus.ACTIVE
        await session.commit()
