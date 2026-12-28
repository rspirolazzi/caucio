from __future__ import annotations

from sqlalchemy import select

from admin_api.domain.provisioning import SecretReference
from admin_api.scripts.delete_initial_passwords import delete_initial_passwords
from admin_api.services.provisioning.state import ensure_secret
from tests.helpers import active_tenant


async def test_only_the_initial_passwords_are_deleted(
    db_session, client, fake_stack, settings
) -> None:
    tenant = await active_tenant(db_session, client, fake_stack, settings)
    names = select(SecretReference.secret_name).order_by(SecretReference.secret_name)
    kept = (await db_session.scalars(names)).all()
    stored = set(fake_stack.state.secrets)
    attempt_id = await db_session.scalar(select(SecretReference.attempt_id).limit(1))
    for email in ("ana@example.com", "beto@example.com"):
        await ensure_secret(
            db_session,
            tenant_id=tenant.id,
            attempt_id=attempt_id,
            secret_store=fake_stack.secret_store,
            secret_name=f"initial_user_password:{email}",
        )
    await db_session.commit()
    assert len(set(fake_stack.state.secrets) - stored) == 2

    assert await delete_initial_passwords(db_session, fake_stack.secret_store) == 2
    assert (await db_session.scalars(names)).all() == kept
    assert set(fake_stack.state.secrets) == stored
    assert await delete_initial_passwords(db_session, fake_stack.secret_store) == 0
