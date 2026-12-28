"""Delete the passwords of the first users that older versions kept in the secret store.

Nobody uses them: an administrator generates a new one from the panel. It can be repeated.
Inside the API container:

    python -m admin_api.scripts.delete_initial_passwords
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.core.config import get_settings
from admin_api.db.session import new_engine_and_sessionmaker
from admin_api.domain.provisioning import SecretReference
from admin_api.integrations.factory import build_integration_stack

PREFIX = "initial_user_password:"


async def delete_initial_passwords(session: AsyncSession, secret_store: Any) -> int:
    rows = await session.scalars(
        select(SecretReference).where(
            SecretReference.secret_name.startswith(PREFIX, autoescape=True)
        )
    )
    references = rows.all()
    for reference in references:
        await secret_store.delete(reference.store_reference)
        await session.delete(reference)
        # One by one: if the store fails, what was already deleted stays without a reference.
        await session.commit()
    return len(references)


async def _run() -> int:
    settings = get_settings()
    engine, sessionmaker = new_engine_and_sessionmaker(settings)
    try:
        async with sessionmaker() as session:
            return await delete_initial_passwords(
                session, build_integration_stack(settings).secret_store
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    print(f"Deleted: {asyncio.run(_run())}")
