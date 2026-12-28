"use client";

import { DateTime } from "@/components/date-time";
import { Loaded, Section } from "@/components/section";
import { Status } from "@/components/status";
import { Table } from "@/components/table";
import { t } from "@/i18n";
import type { components } from "@/lib/api/schema";
import { useResource } from "@/lib/api/use-resource";
import { AfterProvisioning, useTenant } from "./tenant-frame";

type User = components["schemas"]["PanelUser"];

function UserStatus({ user }: { user: User }) {
  if (user.status === "revoked") return <Status tone="neutral" label={t("userStatus.revoked")} />;
  if (user.status === "active") return <Status tone="ok" label={t("userStatus.active")} />;
  const expired = user.password_expires_at && new Date(user.password_expires_at) <= new Date();
  return expired ? (
    <Status tone="danger" label={t("userStatus.expired")} />
  ) : (
    <Status tone="warning" label={t("userStatus.pending")} />
  );
}

function UserList() {
  const { tenant } = useTenant();
  const resource = useResource("/admin/tenants/{tenant_id}/users", {
    path: { tenant_id: tenant.tenant_id },
  });
  return (
    <Loaded resource={resource} failed={t("users.failed")}>
      {({ items, limit }) => (
        <>
          <p>
            {t("users.count", {
              used: items.filter((user) => user.status !== "revoked").length,
              limit,
            })}
          </p>
          <Table
            caption={t("tenant.users")}
            columns={[
              { header: t("users.email"), cell: (row) => row.email },
              { header: t("users.role"), cell: (row) => t(`userRole.${row.role}`) },
              { header: t("tenants.status"), cell: (row) => <UserStatus user={row} /> },
              { header: t("users.created"), cell: (row) => <DateTime value={row.created_at} /> },
            ]}
            rows={items}
            rowKey={(row) => row.id}
            empty={t("users.none")}
          />
        </>
      )}
    </Loaded>
  );
}

export function TenantUsers() {
  return (
    <Section title={t("tenant.users")}>
      <AfterProvisioning>
        <UserList />
      </AfterProvisioning>
    </Section>
  );
}
