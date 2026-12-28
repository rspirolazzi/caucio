"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/button";
import { DateTime } from "@/components/date-time";
import type { Tone } from "@/components/icon";
import { ErrorNotice, Notice } from "@/components/notice";
import { Loaded, Section } from "@/components/section";
import { Status } from "@/components/status";
import { Table } from "@/components/table";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useResource } from "@/lib/api/use-resource";
import { labelOf } from "@/lib/labels";
import { type AuditEntry, auditDetails, type LicenseOperation, licenseStepName } from "@/lib/licensing";
import { failureText } from "@/lib/provisioning";
import { AdminOnly } from "@/lib/session";
import { LicenseState, useLicense } from "./license";
import { LicenseActions } from "./license-actions";
import { useTenant } from "./tenant-frame";

const HISTORY_SIZE = 20;

const STEP_TONES: Record<LicenseOperation["steps"][number]["status"], Tone> = {
  pending: "neutral",
  succeeded: "ok",
  failed: "danger",
};

const OUTCOME_TONES: Record<AuditEntry["outcome"], Tone> = {
  requested: "neutral",
  succeeded: "ok",
  incomplete: "warning",
  rejected: "neutral",
  failed: "danger",
};

function Retry({ operation, refresh }: OperationProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  async function retry() {
    setBusy(true);
    setError(null);
    try {
      await request(
        "post",
        "/admin/tenants/{tenant_id}/license-operations/{operation_id}/retry",
        { path: { tenant_id: operation.tenant_id, operation_id: operation.operation_id } },
      );
      await refresh();
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
      // It may have been accepted, or another operator may have retried it.
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <AdminOnly>
      {error && <ErrorNotice title={t("operation.notRetried")} error={error} />}
      <Button busy={busy} onClick={retry}>
        {t("operation.retry")}
      </Button>
    </AdminOnly>
  );
}

type OperationProps = { operation: LicenseOperation; refresh: () => Promise<unknown> };

function Operation({ operation, refresh }: OperationProps) {
  const { action, status, steps } = operation;
  const done = steps.filter((step) => step.status === "succeeded").length;
  return (
    <>
      <p role="status">
        {status === "succeeded" && t(`operation.done.${action}`)}
        {status === "queued" && t("operation.queued")}
        {status === "running" && t("operation.running", { done, total: steps.length })}
      </p>
      {status === "incomplete" && (
        <>
          <Notice tone="warning" title={t(`license.incomplete.${action}`)}>
            <p>{t(`operation.incomplete.${action}`)}</p>
          </Notice>
          <Retry operation={operation} refresh={refresh} />
        </>
      )}
      <ol className="steps">
        {steps.map((step) => (
          <li key={step.step_key}>
            <span>
              {licenseStepName(action, step.step_key)}
              {step.status === "failed" && (
                <span className="steps__reason">
                  {failureText(step.error_code ?? "")}
                  {step.error_code && (
                    <>
                      {" "}
                      {t("provisioning.code")} <code>{step.error_code}</code>
                    </>
                  )}
                </span>
              )}
            </span>
            <Status tone={STEP_TONES[step.status]} label={t(`stepStatus.${step.status}`)} />
          </li>
        ))}
      </ol>
    </>
  );
}

function Details({ entry }: { entry: AuditEntry }) {
  const details = auditDetails(entry);
  if (details.length === 0) return "—";
  return (
    <ul className="plain-list">
      {details.map((text) => (
        <li key={text}>{text}</li>
      ))}
    </ul>
  );
}

export function TenantLicense() {
  const { tenant, mutate: refreshTenant } = useTenant();
  const path = { tenant_id: tenant.tenant_id };
  const license = useLicense();

  // It stays after it ends, for whoever was following it.
  const [followed, setFollowed] = useState<string | null>(null);
  const current = license.data?.current_operation?.operation_id;
  if (current && current !== followed) setFollowed(current);
  const operation = useResource(
    "/admin/tenants/{tenant_id}/license-operations/{operation_id}",
    followed ? { path: { ...path, operation_id: followed } } : null,
    // Also while it is incomplete: another operator may retry it.
    { inProgress: ({ status }) => status !== "succeeded" },
  );

  // The last one is the page that is shown. The first page has none.
  const [cursors, setCursors] = useState<string[]>([]);
  const history = useResource("/admin/tenants/{tenant_id}/license-audit", {
    path,
    query: { limit: HISTORY_SIZE, cursor: cursors.at(-1) },
  });
  const older = history.data?.next_cursor;

  const refresh = () =>
    Promise.all([refreshTenant(), license.mutate(), operation.mutate(), history.mutate()]);

  // Each part is read on its own. When one shows a change, the others are behind.
  const moment = license.data
    ? [tenant.status, license.data.tenant_status, operation.data?.status].join()
    : null;
  const behind = license.data !== undefined && license.data.tenant_status !== tenant.status;
  const seen = useRef<string | null>(null);
  useEffect(() => {
    if (moment === null) return;
    if (seen.current === null ? behind : seen.current !== moment) void refresh();
    seen.current = moment;
  }, [moment]);

  return (
    <>
      {followed && (
        <Section title={t("operation.title")}>
          <Loaded resource={operation} failed={t("operation.unreadable")}>
            {(data) => <Operation operation={data} refresh={refresh} />}
          </Loaded>
        </Section>
      )}
      <Section title={t("license.title")}>
        <Loaded resource={license} failed={t("license.failed")}>
          {(data) => (
            <>
              <LicenseState license={data} resource={license} />
              <LicenseActions license={data} refresh={refresh} follow={setFollowed} />
            </>
          )}
        </Loaded>
      </Section>
      <Section title={t("audit.title")}>
        <Loaded resource={history} failed={t("audit.failed")}>
          {({ items }) => (
            <Table
              caption={t("audit.title")}
              columns={[
                { header: t("audit.when"), cell: (row) => <DateTime value={row.occurred_at} /> },
                { header: t("audit.action"), cell: (row) => labelOf("auditAction", row.action) },
                {
                  header: t("attempts.result"),
                  cell: (row) => (
                    <Status
                      tone={OUTCOME_TONES[row.outcome]}
                      label={labelOf("auditOutcome", row.outcome)}
                    />
                  ),
                },
                { header: t("audit.actor"), cell: (row) => row.actor },
                { header: t("suspend.reason"), cell: (row) => row.reason || "—" },
                { header: t("audit.details"), cell: (row) => <Details entry={row} /> },
              ]}
              rows={items}
              rowKey={(row) => row.id}
              empty={t("audit.none")}
            />
          )}
        </Loaded>
        {(cursors.length > 0 || older) && (
          <nav className="pages" aria-label={t("audit.pages")}>
            {/* Always both, so that the focus stays where it was. */}
            <Button
              variant="secondary"
              aria-disabled={cursors.length === 0 || undefined}
              onClick={() => setCursors(cursors.slice(0, -1))}
            >
              {t("audit.newer")}
            </Button>
            <Button
              variant="secondary"
              aria-disabled={!older || undefined}
              onClick={() => older && setCursors([...cursors, older])}
            >
              {t("audit.older")}
            </Button>
          </nav>
        )}
      </Section>
    </>
  );
}
