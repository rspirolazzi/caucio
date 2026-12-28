"use client";

import { useId, useState } from "react";
import { Button } from "@/components/button";
import { DateTime } from "@/components/date-time";
import { PasswordDialog } from "@/components/password-dialog";
import { Loaded, Section } from "@/components/section";
import { Status } from "@/components/status";
import { type Column, Table } from "@/components/table";
import { t } from "@/i18n";
import { useResource } from "@/lib/api/use-resource";
import { blocked } from "@/lib/blocked";
import { AdminOnly, useOperator } from "@/lib/session";
import { AfterProvisioning, useTenant } from "./tenant-frame";
import {
  CreateDialog,
  type Issued,
  ResetDialog,
  RevokeDialog,
  RoleDialog,
  type User,
} from "./user-dialogs";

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

const DIALOGS = { role: RoleDialog, reset: ResetDialog, revoke: RevokeDialog };
type Open = { kind: "create" } | { kind: keyof typeof DIALOGS; id: string };

const isCurrent = (user: User) => user.status !== "revoked";

type RowActionsProps = { user: User; blockedBy?: string; onOpen: (open: Open) => void };

function RowActions({ user, blockedBy, onOpen }: RowActionsProps) {
  // Creating it again recovers it, and that chooses its role too.
  if (!isCurrent(user)) return "—";
  const action = (kind: keyof typeof DIALOGS) => ({
    "aria-label": t(`users.${kind}Of`, { email: user.email }),
    ...blocked(blockedBy, () => onOpen({ kind, id: user.id })),
  });
  return (
    <div className="actions">
      <Button variant="secondary" {...action("role")}>
        {t("users.changeRole")}
      </Button>
      <Button variant="secondary" {...action("reset")}>
        {t("users.reset")}
      </Button>
      <Button variant="danger" {...action("revoke")}>
        {t("users.revoke")}
      </Button>
    </div>
  );
}

function UserList({ onIssued }: { onIssued: (issued: Issued) => void }) {
  const { tenant, mutate: refreshTenant } = useTenant();
  const { role } = useOperator();
  const resource = useResource("/admin/tenants/{tenant_id}/users", {
    path: { tenant_id: tenant.tenant_id },
  });
  const [open, setOpen] = useState<Open | null>(null);
  const tenantReasonId = useId();
  const limitReasonId = useId();
  const refresh = () => Promise.all([resource.mutate(), refreshTenant()]);

  let reason: string | undefined;
  if (tenant.status === "suspended") reason = t("users.suspended");
  else if (tenant.status !== "active") reason = t("users.wait");
  const blockedBy = reason && tenantReasonId;
  if (open && reason) setOpen(null);
  const dialogProps = {
    refresh,
    onIssued: (issued: Issued) => {
      setOpen(null);
      onIssued(issued);
      void refresh();
    },
    onClose: () => setOpen(null),
  };

  return (
    <Loaded resource={resource} failed={t("users.failed")}>
      {({ items, limit }) => {
        const current = items.filter(isCurrent);
        const full = current.length >= limit;
        const user = open && "id" in open && items.find((item) => item.id === open.id);
        const Shown = user && DIALOGS[open.kind as keyof typeof DIALOGS];
        const columns: Column<User>[] = [
          { header: t("users.email"), cell: (row) => row.email },
          { header: t("users.role"), cell: (row) => t(`userRole.${row.role}`) },
          { header: t("tenants.status"), cell: (row) => <UserStatus user={row} /> },
          { header: t("users.created"), cell: (row) => <DateTime value={row.created_at} /> },
        ];
        if (role === "admin") {
          columns.push({
            header: t("users.actions"),
            cell: (row) => <RowActions user={row} blockedBy={blockedBy} onOpen={setOpen} />,
          });
        }
        return (
          <>
            <p>{t("users.count", { used: current.length, limit })}</p>
            <AdminOnly>
              {reason && <p id={tenantReasonId}>{reason}</p>}
              {!reason && full && <p id={limitReasonId}>{t("users.full")}</p>}
              <div className="actions">
                <Button
                  {...blocked(blockedBy ?? (full ? limitReasonId : undefined), () =>
                    setOpen({ kind: "create" }),
                  )}
                >
                  {t("createUser.open")}
                </Button>
              </div>
            </AdminOnly>
            <Table
              caption={t("tenant.users")}
              columns={columns}
              rows={items}
              rowKey={(row) => row.id}
              empty={t("users.none")}
            />
            {open?.kind === "create" && <CreateDialog {...dialogProps} />}
            {user && Shown && (
              <Shown
                user={user}
                onlyAdmin={
                  user.role === "admin" &&
                  !current.some((item) => item.role === "admin" && item.id !== user.id)
                }
                {...dialogProps}
              />
            )}
          </>
        );
      }}
    </Loaded>
  );
}

export function TenantUsers() {
  // Out of the list, so that nothing that happens to the list can take it away.
  const [issued, setIssued] = useState<Issued | null>(null);
  return (
    <Section title={t("tenant.users")}>
      <AfterProvisioning>
        <UserList onIssued={setIssued} />
      </AfterProvisioning>
      {issued && (
        <PasswordDialog
          email={issued.user.email}
          password={issued.temporary_password}
          expiresAt={issued.expires_at}
          onClose={() => setIssued(null)}
        />
      )}
    </Section>
  );
}
