"""Create or update the Novu workflows, inbox security and platform email.

Idempotent. Run it with the admin-api virtual environment:

    apps/admin-api/.venv/Scripts/python automation/novu/bootstrap.py \
        --env-file apps/admin-api/.env
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

WORKFLOWS_DIR = Path(__file__).with_name("workflows")
PLATFORM_EMAIL = "platform-email"


class BootstrapError(RuntimeError):
    pass


def _call(client: httpx.Client, method: str, path: str, **kwargs: Any) -> httpx.Response:
    response = client.request(method, path, **kwargs)
    if response.status_code >= 400 and response.status_code != 404:
        # The request body may contain credentials, so only the response is reported.
        raise BootstrapError(f"{method} {path} -> {response.status_code}: {response.text[:600]}")
    return response


def sync_workflow(client: httpx.Client, definition: dict[str, Any]) -> str:
    workflow_id = definition["workflowId"]
    current = _call(client, "GET", f"/v2/workflows/{workflow_id}")
    if current.status_code == 404:
        _call(client, "POST", "/v2/workflows", json={**definition, "__source": "editor"})
        return "created"
    data = current.json()["data"]
    # Keep the existing step so that updates do not replace its identity.
    steps = [
        {**step, "_id": existing["_id"], "stepId": existing["stepId"]}
        for step, existing in zip(definition["steps"], data["steps"], strict=True)
    ]
    body = {**definition, "steps": steps, "origin": data["origin"]}
    _call(client, "PUT", f"/v2/workflows/{workflow_id}", json=body)
    return "updated"


def secure_inbox(client: httpx.Client) -> str:
    """Require a valid HMAC to open an inbox session. Novu does not by default."""
    integrations = _call(client, "GET", "/v1/integrations").json()["data"]
    inboxes = [i for i in integrations if i["channel"] == "in_app" and i["active"]]
    if not inboxes:
        raise BootstrapError("There is no active in-app integration")
    for inbox in inboxes:
        credentials = {**(inbox.get("credentials") or {}), "hmac": True}
        body = {"credentials": credentials, "active": True, "check": False}
        _call(client, "PUT", f"/v1/integrations/{inbox['_id']}", json=body)
    return "hmac required"


def sync_platform_email(client: httpx.Client, env: dict[str, str | None]) -> str:
    host = env.get("PLATFORM_SMTP_HOST")
    if not host:
        return "skipped (PLATFORM_SMTP_HOST is empty)"
    body = {
        "name": "Platform email",
        "identifier": PLATFORM_EMAIL,
        "providerId": "nodemailer",
        "channel": "email",
        "active": True,
        "check": False,
        "credentials": {
            "host": host,
            "port": env.get("PLATFORM_SMTP_PORT") or "587",
            "secure": (env.get("PLATFORM_SMTP_SECURE") or "false").lower() == "true",
            "user": env.get("PLATFORM_SMTP_USERNAME") or "",
            "password": env.get("PLATFORM_SMTP_PASSWORD") or "",
            "from": env.get("PLATFORM_SMTP_FROM_EMAIL") or "",
            "senderName": env.get("PLATFORM_SMTP_FROM_NAME") or "",
        },
    }
    integrations = _call(client, "GET", "/v1/integrations").json()["data"]
    existing = next((i for i in integrations if i.get("identifier") == PLATFORM_EMAIL), None)
    if existing is None:
        _call(client, "POST", "/v1/integrations", json=body)
        return "created"
    _call(client, "PUT", f"/v1/integrations/{existing['_id']}", json=body)
    return "updated"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True, type=Path)
    args = parser.parse_args()
    env = dotenv_values(args.env_file)
    base_url, secret = env.get("NOVU_PUBLIC_API_URL"), env.get("NOVU_SECRET_KEY")
    if not base_url or not secret or secret == "CHANGE_ME":
        print("NOVU_PUBLIC_API_URL and NOVU_SECRET_KEY are required", file=sys.stderr)
        return 2
    with httpx.Client(
        base_url=base_url, headers={"Authorization": f"ApiKey {secret}"}, timeout=30.0
    ) as client:
        try:
            for path in sorted(WORKFLOWS_DIR.glob("*.json")):
                definition = json.loads(path.read_text(encoding="utf-8"))
                print(f"{definition['workflowId']}: {sync_workflow(client, definition)}")
            print(f"inbox: {secure_inbox(client)}")
            print(f"{PLATFORM_EMAIL}: {sync_platform_email(client, env)}")
        except (BootstrapError, httpx.HTTPError) as exc:
            print(f"Bootstrap failed: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
