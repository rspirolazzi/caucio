"use client";

import { useState } from "react";
import { Button } from "@/components/button";
import { DateTime } from "@/components/date-time";
import { ErrorNotice } from "@/components/notice";
import { Section } from "@/components/section";
import { Status } from "@/components/status";
import { Table } from "@/components/table";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { labelOf } from "@/lib/labels";
import { isProvisioned } from "@/lib/tenants";
import { useTenant } from "./tenant-frame";

export function Health() {
  const { tenant, mutate } = useTenant();
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [checked, setChecked] = useState(false);

  async function check() {
    setChecking(true);
    setChecked(false);
    try {
      const { items } = await request("post", "/admin/tenants/{tenant_id}/health-checks", {
        path: { tenant_id: tenant.tenant_id },
      });
      await mutate((current) => current && { ...current, health: items }, { revalidate: false });
      setError(null);
      setChecked(true);
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setError(problem);
    } finally {
      setChecking(false);
    }
  }

  const failing = tenant.health.filter((item) => item.status !== "healthy");
  const names = failing.map((item) => labelOf("component", item.component)).join(", ");
  return (
    <Section
      title={t("health.title")}
      action={
        isProvisioned(tenant.status) && (
          <Button variant="secondary" busy={checking} onClick={check}>
            {t("health.check")}
          </Button>
        )
      }
    >
      {error && <ErrorNotice title={t("health.failed")} error={error} />}
      <p role="status">
        {checked && (names ? t("health.resultFailing", { names }) : t("health.resultOk"))}
      </p>
      <Table
        caption={t("health.title")}
        columns={[
          { header: t("health.component"), cell: (row) => labelOf("component", row.component) },
          {
            header: t("tenants.status"),
            cell: (row) =>
              row.status === "healthy" ? (
                <Status tone="ok" label={t("health.healthy")} />
              ) : (
                <Status tone="danger" label={t("health.unhealthy")} />
              ),
          },
          { header: t("health.checkedAt"), cell: (row) => <DateTime value={row.checked_at} /> },
          {
            header: t("health.latency"),
            cell: (row) => (row.latency_ms == null ? "—" : `${row.latency_ms} ms`),
          },
        ]}
        rows={tenant.health}
        rowKey={(row) => row.component}
        empty={t("health.never")}
      />
    </Section>
  );
}
