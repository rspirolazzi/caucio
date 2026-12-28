"use client";

import { DateTime } from "@/components/date-time";
import { Details, Loaded, Section } from "@/components/section";
import { Table } from "@/components/table";
import { t } from "@/i18n";
import { useResource } from "@/lib/api/use-resource";
import { AfterProvisioning, useTenant } from "./tenant-frame";

function StateCatalog() {
  const { tenant } = useTenant();
  const resource = useResource("/admin/tenants/{tenant_id}/order-states", {
    path: { tenant_id: tenant.tenant_id },
  });
  return (
    <Loaded resource={resource} failed={t("states.failed")}>
      {({ states, transitions, version, source, created_at }) => {
        const names = new Map(states.map((state) => [state.code, state.label]));
        const next = (code: string) =>
          transitions
            .filter((transition) => transition.from === code)
            .map((transition) => names.get(transition.to) ?? transition.to)
            .join(", ");
        return (
          <>
            <Details
              items={[
                [t("states.version"), version],
                [t("states.source"), t(`states.source.${source}`)],
                [t("states.since"), <DateTime key="since" value={created_at} />],
              ]}
            />
            <Table
              caption={t("tenant.orderStates")}
              columns={[
                { header: t("states.state"), cell: (row) => row.label },
                { header: t("states.code"), cell: (row) => <code>{row.code}</code> },
                { header: t("states.kind"), cell: (row) => t(`states.kind.${row.kind}`) },
                {
                  header: t("states.next"),
                  cell: (row) => next(row.code) || t("states.final"),
                },
              ]}
              rows={[...states].sort((one, other) => one.position - other.position)}
              rowKey={(row) => row.code}
              empty={t("states.none")}
            />
          </>
        );
      }}
    </Loaded>
  );
}

export function TenantOrderStates() {
  return (
    <Section title={t("tenant.orderStates")}>
      <AfterProvisioning>
        <StateCatalog />
      </AfterProvisioning>
    </Section>
  );
}
