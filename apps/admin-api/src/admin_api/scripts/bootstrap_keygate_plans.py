"""Create the plans that are missing in Keygate, with their channel limit.

Repeat it as needed: it never changes an existing plan or limit. Inside the API container:

    python -m admin_api.scripts.bootstrap_keygate_plans
"""

from __future__ import annotations

import asyncio
import sys

from admin_api.core.config import get_settings
from admin_api.integrations.factory import build_keygate_adapter
from admin_api.integrations.keygate import KeygateAdapter
from admin_api.integrations.protocols import IntegrationError

# Initial values only. From then on, the limit is the one in Keygate.
PLANS = {"starter": ("Starter", 2), "pro": ("Pro", 5)}


async def bootstrap(keygate: KeygateAdapter) -> bool:
    """False if a plan exists but cannot be used. Correcting it is up to the operator."""
    usable = True
    for code, (name, max_sources) in PLANS.items():
        created = await keygate.ensure_plan(code, name=name, max_sources=max_sources)
        try:
            limit = (await keygate.get_plan(code)).max_sources
        except IntegrationError as exc:
            if exc.code != "KEYGATE_PLAN_NOT_FOUND":
                raise
            print(f"plan-{code}: inactive in Keygate")
            usable = False
            continue
        if limit is None:
            print(f"plan-{code}: max_sources is not a valid number")
            usable = False
        else:
            print(f"plan-{code}: {'created' if created else 'unchanged'}, max_sources {limit}")
    return usable


def main() -> int:
    try:
        return 0 if asyncio.run(bootstrap(build_keygate_adapter(get_settings()))) else 1
    except IntegrationError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
