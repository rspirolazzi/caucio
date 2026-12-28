from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.domain.channels import Channel
from admin_api.domain.provisioning import ProvisioningStep, StepStatus


@dataclass(frozen=True)
class StepSpec:
    key: str
    order: int
    channel: Channel | None = None


def build_step_plan(channels: list[Channel]) -> list[StepSpec]:
    specs: list[tuple[str, Channel | None]] = [
        ("prepare_secrets", None),
        ("keygate_customer", None),
        ("keygate_license", None),
        ("convoy_project", None),
        ("n8n_credential", None),
    ]
    specs.extend((f"n8n_workflow:{channel.value}", channel) for channel in channels)
    specs.extend((f"convoy_endpoint:{channel.value}", channel) for channel in channels)
    specs.extend((f"convoy_source:{channel.value}", channel) for channel in channels)
    specs.extend(
        [
            ("tenant_database", None),
            ("medusa_instance", None),
            ("medusa_bootstrap", None),
            ("order_state_catalog", None),
            ("initial_users", None),
            ("notifications_setup", None),
            ("health_check", None),
            ("activate_tenant", None),
        ]
    )
    return [
        StepSpec(key=key, order=index, channel=channel)
        for index, (key, channel) in enumerate(specs, start=1)
    ]


async def ensure_steps(
    session: AsyncSession, attempt_id: uuid.UUID, channels: list[Channel]
) -> list[ProvisioningStep]:
    plan = build_step_plan(channels)
    existing_result = await session.execute(
        select(ProvisioningStep).where(ProvisioningStep.attempt_id == attempt_id)
    )
    existing = {step.step_key: step for step in existing_result.scalars().all()}
    steps: list[ProvisioningStep] = []
    for spec in plan:
        step = existing.get(spec.key)
        if step is None:
            step = ProvisioningStep(
                attempt_id=attempt_id,
                step_key=spec.key,
                step_order=spec.order,
                status=StepStatus.PENDING,
            )
            session.add(step)
        else:
            step.step_order = spec.order
        steps.append(step)
    await session.flush()
    return steps


def channel_from_step_key(step_key: str) -> Channel | None:
    for prefix in ("convoy_source:", "convoy_endpoint:", "n8n_workflow:"):
        if step_key.startswith(prefix):
            value = step_key[len(prefix) :]
            if value in Channel._value2member_map_:
                return Channel(value)
    return None
