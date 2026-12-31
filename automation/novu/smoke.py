"""Check the Novu behaviours that the notifications design relies on.

Run it before the first deployment and after every Novu upgrade. It needs a
Mailpit container on the platform network:

    docker run -d --rm --name novu-smoke-mailpit --network platform \
        -p 127.0.0.1:8025:8025 axllent/mailpit

    apps/admin-api/.venv/Scripts/python automation/novu/smoke.py \
        --env-file apps/admin-api/.env

All resources use the "smoke-" prefix and are deleted at the end. The connection
of the inbox is checked by inbox-smoke.mjs.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

MAIL_HOST = "novu-smoke-mailpit"
TENANT_A, TENANT_B = "smoke-tenant-a", "smoke-tenant-b"


class Smoke:
    def __init__(self, api: httpx.Client, mail: httpx.Client, application: str) -> None:
        self.api, self.mail, self.application = api, mail, application
        self.run = uuid.uuid4().hex[:8]
        self.integrations: list[str] = []
        self.subscribers: list[str] = []
        self.failed = 0

    def check(self, name: str, ok: bool, detail: object = "") -> None:
        self.failed += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" | {detail}" if detail != "" else ""))

    def integration(self, identifier: str, provider: str, channel: str, creds: dict) -> str:
        response = self.api.post(
            "/v1/integrations",
            json={
                "name": identifier,
                "identifier": identifier,
                "providerId": provider,
                "channel": channel,
                "active": True,
                "check": False,
                "credentials": creds,
            },
        )
        response.raise_for_status()
        data = response.json()["data"]
        self.integrations.append(data["_id"])
        return str(data["_id"])

    def smtp(self, sender: str, port: str = "1025") -> dict[str, Any]:
        return {"host": MAIL_HOST, "port": port, "secure": False, "from": sender, "senderName": sender}

    def trigger(
        self,
        workflow: str,
        subscriber: str,
        *,
        transaction: str | None = None,
        idempotency: str | None = None,
        overrides: dict | None = None,
        context: dict | None = None,
        body: str = "smoke",
        content: dict | None = None,
    ) -> tuple[str, httpx.Response]:
        transaction = transaction or f"smoke-{uuid.uuid4().hex}"
        if subscriber not in self.subscribers:
            self.subscribers.append(subscriber)
        payload: dict[str, Any] = {
            "name": workflow,
            # Novu accepts the trigger but silently drops the run if the email is invalid.
            "to": {"subscriberId": subscriber, "email": f"{subscriber.replace(':', '-')}@example.test", "phone": "+10000000000"},
            "payload": content or {"subject": transaction, "body": body, "action_url": "http://localhost/x"},
            "transactionId": transaction,
        }
        if overrides:
            payload["overrides"] = overrides
        if context:
            payload["context"] = context
        headers = {"Idempotency-Key": idempotency} if idempotency else {}
        return transaction, self.api.post("/v1/events/trigger", json=payload, headers=headers)

    def messages(self, transaction: str) -> list[dict]:
        response = self.api.get("/v1/messages", params={"transactionId": transaction})
        response.raise_for_status()
        return list(response.json()["data"])

    def activity(self, transaction: str) -> list[dict]:
        response = self.api.get("/v1/notifications", params={"transactionId": transaction})
        response.raise_for_status()
        return list(response.json()["data"])

    def mails(self, subject: str) -> list[dict]:
        response = self.mail.get("/api/v1/search", params={"query": f'subject:"{subject}"'})
        response.raise_for_status()
        return list(response.json()["messages"])

    @staticmethod
    def wait(probe: Callable[[], Any], seconds: float = 12.0) -> Any:
        deadline = time.monotonic() + seconds
        while True:
            result = probe()
            if result or time.monotonic() > deadline:
                return result
            time.sleep(0.5)

    def details(self, transaction: str) -> list[str]:
        return [
            f"{d.get('status')}: {d.get('detail')} {str(d.get('raw') or '')[:220]}"
            for run in self.activity(transaction)
            for job in run.get("jobs", [])
            for d in job.get("executionDetails", [])
        ]

    def terminal(self, transaction: str) -> list[str]:
        def probe() -> list[str]:
            return [d for d in self.details(transaction) if d.startswith("Failed")]

        return self.wait(probe)

    def execute(self) -> None:
        r = self.run
        ids = {k: f"smoke-{k}-{r}" for k in ("primary", "a", "b", "down", "off", "sms", "telegram")}
        primary = self.integration(ids["primary"], "nodemailer", "email", self.smtp("primary@example.test"))
        self.integration(ids["a"], "nodemailer", "email", self.smtp("a@example.test"))
        self.integration(ids["b"], "nodemailer", "email", self.smtp("b@example.test"))
        self.integration(ids["down"], "nodemailer", "email", self.smtp("down@example.test", "1"))
        made_primary = self.api.post(f"/v1/integrations/{primary}/set-primary", json={})
        self.check("primary integration is set", made_primary.status_code < 300, made_primary.status_code)

        off = self.integration(ids["off"], "nodemailer", "email", self.smtp("off@example.test"))
        disabled = self.api.put(f"/v1/integrations/{off}", json={"active": False, "check": False})
        listed = {i["_id"]: i for i in self.api.get("/v1/integrations").json()["data"]}
        state = (listed[primary]["primary"], listed[off]["active"])
        self.check("primary is primary and the other is inactive", state == (True, False), (disabled.status_code, state))

        def via(identifier: str) -> dict:
            return {"email": {"integrationIdentifier": identifier}}

        # Contexts and explicit integration
        for tenant, key in ((TENANT_A, "a"), (TENANT_B, "b")):
            tx, response = self.trigger(
                "deliver-email", f"{tenant}:c:{r}", overrides=via(ids[key]),
                context={"tenant": tenant}, body='<a href="http://localhost/x?a=1&b=2">link</a> ñ',
            )
            self.check(f"trigger with context {tenant}", response.status_code < 300, response.text[:200])
            mails = self.wait(lambda tx=tx: self.mails(tx))
            senders = [m["From"]["Address"] for m in mails]
            self.check(f"{tenant} uses only its own integration", senders == [f"{key}@example.test"], senders)
            found = self.wait(lambda tx=tx: [m for m in self.messages(tx) if m.get("status")])
            self.check("messages by transactionId", len(found) == 1, [(m["status"], m.get("providerId")) for m in found])
            if mails:
                html = self.mail.get(f"/api/v1/message/{mails[0]['ID']}").json()["HTML"]
                self.check("html body is preserved", 'href="http://localhost/x?a=1' in html and "ñ" in html)

        # A missing or inactive integration must never fall back to the primary one
        for label, identifier in (("missing", f"smoke-missing-{r}"), ("inactive", ids["off"])):
            tx, response = self.trigger("deliver-email", f"{TENANT_A}:c:{r}", overrides=via(identifier))
            errors = self.terminal(tx)
            time.sleep(2)
            leaked = [m["From"]["Address"] for m in self.mails(tx)]
            self.check(f"{label} integration does not send", not leaked, leaked)
            self.check(f"{label} integration is reported", bool(errors), errors or self.details(tx))

        sms = self.integration(ids["sms"], "generic-sms", "sms", {
            "baseUrl": f"http://{MAIL_HOST}:8025/smoke-sms", "apiKeyRequestHeader": "x-key", "apiKey": "unused",
            "from": "smoke", "idPath": "id", "datePath": "date"})
        self.api.post(f"/v1/integrations/{sms}/set-primary", json={})
        tx, _ = self.trigger("deliver-sms", f"{TENANT_A}:c:{r}", overrides={"sms": {"integrationIdentifier": f"smoke-missing-{r}"}})
        errors = self.terminal(tx)
        used = [m.get("providerId") for m in self.messages(tx)]
        self.check("missing SMS integration does not use the primary", bool(errors) and "generic-sms" not in used, (errors, used))

        # Provider down
        tx, _ = self.trigger("deliver-email", f"{TENANT_A}:c:{r}", overrides=via(ids["down"]))
        errors = self.terminal(tx)
        self.check("provider failure is reported", bool(errors), errors)
        found = self.messages(tx)
        self.check("provider failure in messages", any(m.get("status") == "error" for m in found),
                   [(m.get("status"), m.get("errorId"), (m.get("errorText") or "")[:120]) for m in found])

        # Idempotency
        key = f"smoke-{r}:1"
        tx, first = self.trigger("deliver-email", f"{TENANT_A}:c:{r}", transaction=key, idempotency=key, overrides=via(ids["a"]))
        _, second = self.trigger("deliver-email", f"{TENANT_A}:c:{r}", transaction=key, idempotency=key, overrides=via(ids["a"]))
        self.wait(lambda: self.mails(tx))
        time.sleep(2)
        self.check("repeated attempt sends once", len(self.mails(tx)) == 1, (first.status_code, second.status_code, len(self.mails(tx))))

        tx = f"smoke-tx-{r}"
        codes = [self.trigger("deliver-email", f"{TENANT_A}:c:{r}", transaction=tx, overrides=via(ids["a"]))[1].status_code for _ in range(2)]
        self.wait(lambda: self.mails(tx))
        time.sleep(2)
        print("[INFO] same transactionId, no Idempotency-Key:", codes, "mails", len(self.mails(tx)))
        txs = [f"smoke-key-{r}-{n}" for n in (1, 2)]
        codes = [self.trigger("deliver-email", f"{TENANT_A}:c:{r}", transaction=t, idempotency=f"smoke-key-{r}", overrides=via(ids["a"]))[1].status_code for t in txs]
        self.wait(lambda: self.mails(txs[0]))
        time.sleep(2)
        print("[INFO] same Idempotency-Key, different body:", codes, "mails", [len(self.mails(t)) for t in txs])

        # In-app message and presence field
        order = f"{TENANT_A}:o:{r}"
        tx, _ = self.trigger("deliver-in-app", order, context={"tenant": TENANT_A})
        found = self.wait(lambda: self.messages(tx))
        self.check("in-app message is stored", len(found) == 1, [m.get("status") for m in found])
        tx, _ = self.trigger("deliver-in-app", order, content={"body": "smoke"})
        found = self.wait(lambda: self.messages(tx))
        self.check("in-app message without subject or link", len(found) == 1, self.details(tx))
        subscriber = self.api.get(f"/v2/subscribers/{order}").json().get("data", {})
        self.check("subscriber id with ':' is accepted", subscriber.get("subscriberId") == order)
        print("[INFO] isOnline before connecting:", subscriber.get("isOnline"))

        # Telegram without a real bot: the endpoint is stored and the provider error is visible
        self.integration(ids["telegram"], "telegram", "chat", {"apiToken": "1:invalid", "token": "1:invalid"})
        endpoint = self.api.post(
            "/v1/channel-endpoints",
            json={"subscriberId": f"{TENANT_A}:c:{r}", "integrationIdentifier": ids["telegram"],
                  "type": "telegram_chat", "endpoint": {"chatId": "1"}},
        )
        self.check("telegram chat can be registered by API", endpoint.status_code < 300, endpoint.text[:300])

        self.inbox(order)

    def session(self, identifier: str, **body: Any) -> httpx.Response:
        """As a browser: without the key of the environment."""
        with httpx.Client(base_url=self.api.base_url, timeout=20.0) as browser:
            return browser.post(
                "/v1/inbox/session", json={"applicationIdentifier": identifier, **body}
            )

    def inbox(self, order: str) -> None:
        """Only a signed token opens an inbox, and it opens that one."""
        def token(subscriber: str, seconds: int = 900) -> str:
            response = self.api.post(
                f"/v2/subscribers/{subscriber}/tokens",
                json={"context": {"tenant": TENANT_A}, "expiresIn": seconds},
            )
            self.check("subscriber token is issued", response.status_code == 201, response.status_code)
            return str(response.json().get("data", {}).get("token", ""))

        def bodies(subscriber: str) -> list[str] | int:
            opened = self.session(self.application, subscriberToken=token(subscriber))
            if opened.status_code != 201:
                return opened.status_code
            headers = {"Authorization": f"Bearer {opened.json()['data']['token']}"}
            with httpx.Client(base_url=self.api.base_url, headers=headers, timeout=20.0) as browser:
                return [n["body"] for n in browser.get("/v1/inbox/notifications").json()["data"]]

        other = f"{TENANT_A}:o:{self.run}-other"
        self.subscribers.append(other)
        self.check("the token opens the inbox of its order", bodies(order) == ["smoke"], bodies(order))
        self.check("another order does not see it", bodies(other) == [], bodies(other))
        good = token(order)
        head, payload, signature = good.split(".")
        short = token(order, 1)
        time.sleep(2)
        attempts = {
            "a plain subscriber id": {"subscriberId": order},
            "a wrong hash": {"subscriberId": order, "subscriberHash": "0" * 64},
            "an altered token": {"subscriberToken": f"{head}.{payload}.{signature[::-1]}"},
            "an expired token": {"subscriberToken": short},
        }
        for name, body in attempts.items():
            status = self.session(self.application, **body).status_code
            self.check(f"{name} is refused", status in (400, 401, 403), status)

    def cleanup(self) -> None:
        for item in self.integrations:
            self.api.delete(f"/v1/integrations/{item}")
        for item in self.subscribers:
            self.api.delete(f"/v2/subscribers/{item}")
        for item in (TENANT_A, TENANT_B):
            self.api.delete(f"/v2/contexts/tenant/{item}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True, type=Path)
    parser.add_argument("--mailpit-url", default="http://localhost:8025")
    args = parser.parse_args()
    env = dotenv_values(args.env_file)
    headers = {"Authorization": f"ApiKey {env['NOVU_SECRET_KEY']}"}
    with (
        httpx.Client(base_url=str(env["NOVU_PUBLIC_API_URL"]), headers=headers, timeout=20.0) as api,
        httpx.Client(base_url=args.mailpit_url, timeout=10.0) as mail,
    ):
        smoke = Smoke(api, mail, str(env["NOVU_APPLICATION_IDENTIFIER"]))
        try:
            smoke.execute()
        except httpx.HTTPStatusError as exc:
            smoke.check("unexpected API error", False, (str(exc), json.dumps(exc.response.text[:400])))
        finally:
            smoke.cleanup()
    print("Failed checks:", smoke.failed)
    return 1 if smoke.failed else 0


if __name__ == "__main__":
    sys.exit(main())
