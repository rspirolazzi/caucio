"use client";

import { useState } from "react";
import { Button } from "@/components/button";
import type { Tone } from "@/components/icon";
import { ErrorNotice, Notice } from "@/components/notice";
import { Loaded, Section } from "@/components/section";
import { Status } from "@/components/status";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import type { components } from "@/lib/api/schema";
import { useResource } from "@/lib/api/use-resource";
import { labelOf } from "@/lib/labels";
import { failureText, isCleaning, isRunning, stepName } from "@/lib/provisioning";
import { AdminOnly } from "@/lib/session";
import { isProvisioned } from "@/lib/tenants";
import { useTenant } from "./tenant-frame";

type AttemptDetail = components["schemas"]["ProvisioningAttemptDetail"];

const STEP_TONES: Record<string, Tone> = {
  running: "progress",
  succeeded: "ok",
  failed: "danger",
  rollback_failed: "danger",
};

function Steps({ attempt }: { attempt: AttemptDetail }) {
  const steps = attempt.steps ?? [];
  if (steps.length === 0) return null;
  return (
    <ol className="steps">
      {steps.map((step) => (
        <li key={step.step_key}>
          <span>{stepName(step.step_key)}</span>
          <Status
            tone={STEP_TONES[step.status] ?? "neutral"}
            label={labelOf("stepStatus", step.status)}
          />
        </li>
      ))}
    </ol>
  );
}

function progressText(attempt: AttemptDetail): string {
  const steps = attempt.steps ?? [];
  if (attempt.status === "succeeded") return t("provisioning.done");
  if (!isRunning(attempt)) return "";
  const current = steps.find((step) => step.status === "running");
  if (!current) return t(steps.length ? "provisioning.running" : "provisioning.queued");
  return t("provisioning.step", {
    number: steps.indexOf(current) + 1,
    total: steps.length,
    step: stepName(current.step_key),
  });
}

type RecoveryProps = { attempt: AttemptDetail; onRetried: (attempt?: AttemptDetail) => void };

/** The cleanup goes first: the next attempt creates the same things again. */
function Recovery({ attempt, onRetried }: RecoveryProps) {
  const { tenant } = useTenant();
  // One for each failed attempt: repeating the request does not start two.
  const [key] = useState(() => crypto.randomUUID());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const cleanupFailed = attempt.cleanup.retryable;

  async function retry() {
    setBusy(true);
    setError(null);
    const path = { tenant_id: tenant.tenant_id };
    try {
      if (cleanupFailed) {
        onRetried(
          await request(
            "post",
            "/admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}/cleanup-retries",
            { path: { ...path, attempt_id: attempt.attempt_id } },
          ),
        );
      } else {
        await request("post", "/admin/tenants/{tenant_id}/provisioning-attempts", {
          path,
          headers: { "Idempotency-Key": key },
        });
        onRetried();
      }
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
      // Another operator may have retried it.
      if (failure.status === 409) onRetried();
    } finally {
      setBusy(false);
    }
  }

  if (isCleaning(attempt)) {
    return (
      <p role="status">
        <Status tone="progress" label={t("provisioning.cleaning")} />
      </p>
    );
  }
  return (
    <>
      {error && (
        <ErrorNotice
          title={t(cleanupFailed ? "provisioning.cleanupNotRetried" : "provisioning.notRetried")}
          error={error}
        />
      )}
      <p>{t(cleanupFailed ? "provisioning.cleanupFailed" : "provisioning.canRetry")}</p>
      <AdminOnly>
        <Button busy={busy} onClick={retry}>
          {t(cleanupFailed ? "provisioning.retryCleanup" : "provisioning.retry")}
        </Button>
      </AdminOnly>
    </>
  );
}

function Attempt({ id }: { id: string }) {
  const { tenant, mutate } = useTenant();
  const resource = useResource(
    "/admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}",
    { path: { tenant_id: tenant.tenant_id, attempt_id: id } },
    { inProgress: (attempt) => isRunning(attempt) || isCleaning(attempt) },
  );
  return (
    <Loaded resource={resource} failed={t("provisioning.unreadable")}>
      {(attempt) => (
        <>
          <p role="status">{progressText(attempt)}</p>
          {attempt.status === "failed" && (
            <>
              <Notice
                tone="danger"
                title={t("provisioning.failedAt", { step: stepName(attempt.failed_step ?? "") })}
              >
                <p className="notice__text">{failureText(attempt.error_code ?? "")}</p>
                {attempt.error_code && (
                  <p className="notice__reference">
                    {t("provisioning.code")} <code>{attempt.error_code}</code>
                  </p>
                )}
              </Notice>
              <Recovery
                attempt={attempt}
                onRetried={(changed) => {
                  void mutate();
                  // Without data it only asks again. An `undefined` would delete what is shown.
                  void (changed
                    ? resource.mutate(changed, { revalidate: false })
                    : resource.mutate());
                }}
              />
            </>
          )}
          <Steps attempt={attempt} />
        </>
      )}
    </Loaded>
  );
}

export function Provisioning() {
  const { tenant } = useTenant();
  // It stays after it ends, for whoever was following it.
  const [shown] = useState(() => !isProvisioned(tenant.status));
  const attempt = tenant.current_attempt;
  if (!shown || !attempt) return null;
  return (
    <Section title={t("provisioning.title")}>
      <Attempt key={attempt.attempt_id} id={attempt.attempt_id} />
    </Section>
  );
}
