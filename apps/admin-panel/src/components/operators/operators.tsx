"use client";

import { useId, useState } from "react";
import { Button } from "@/components/button";
import { DateTime } from "@/components/date-time";
import { PasswordDialog } from "@/components/password-dialog";
import { Loaded } from "@/components/section";
import { Status } from "@/components/status";
import { type Column, Table } from "@/components/table";
import { t } from "@/i18n";
import { useResource } from "@/lib/api/use-resource";
import { blocked } from "@/lib/blocked";
import { AdminOnly, useOperator } from "@/lib/session";
import {
  CreateDialog,
  DisableDialog,
  EnableDialog,
  type Issued,
  type Operator,
  ResetDialog,
  RoleDialog,
} from "./operator-dialogs";

function OperatorStatus({ operator }: { operator: Operator }) {
  if (operator.status === "disabled") {
    return <Status tone="neutral" label={t("operatorStatus.disabled")} />;
  }
  if (operator.locked) return <Status tone="danger" label={t("operatorStatus.locked")} />;
  if (operator.setup_pending) {
    return <Status tone="warning" label={t("operatorStatus.pending")} />;
  }
  return <Status tone="ok" label={t("operatorStatus.active")} />;
}

const DIALOGS = {
  role: RoleDialog,
  reset: ResetDialog,
  disable: DisableDialog,
  enable: EnableDialog,
};
type Kind = keyof typeof DIALOGS;
type Open = { kind: "create" } | { kind: Kind; id: string };

type RowActionsProps = {
  operator: Operator;
  /** Why each action cannot be used, by the id of the text that says it. */
  blockedBy: Partial<Record<Kind, string>>;
  onOpen: (open: Open) => void;
};

function RowActions({ operator, blockedBy, onOpen }: RowActionsProps) {
  const action = (kind: Kind) => ({
    "aria-label": t(`operators.${kind}Of`, { email: operator.email }),
    ...blocked(blockedBy[kind], () => onOpen({ kind, id: operator.id })),
  });
  if (operator.status === "disabled") {
    return (
      <Button variant="secondary" {...action("enable")}>
        {t("operators.enable")}
      </Button>
    );
  }
  return (
    <div className="actions">
      <Button variant="secondary" {...action("role")}>
        {t("users.changeRole")}
      </Button>
      <Button variant="secondary" {...action("reset")}>
        {t("operators.reset")}
      </Button>
      <Button variant="danger" {...action("disable")}>
        {t("operators.disable")}
      </Button>
    </div>
  );
}

function OperatorList({ onIssued }: { onIssued: (issued: Issued) => void }) {
  const me = useOperator();
  const resource = useResource("/admin/operators", {});
  const [open, setOpen] = useState<Open | null>(null);
  const lastAdminId = useId();
  const ownResetId = useId();
  const refresh = () => resource.mutate();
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
    <Loaded resource={resource} failed={t("operators.failed")}>
      {({ items }) => {
        const admins = items.filter((item) => item.role === "admin" && item.status === "active");
        const lastAdmin = admins.length === 1 ? admins[0] : undefined;
        const operator = open && "id" in open && items.find((item) => item.id === open.id);
        const Shown = operator && DIALOGS[open.kind as Kind];
        const blockedBy = (row: Operator): RowActionsProps["blockedBy"] => {
          if (row.id === lastAdmin?.id) {
            return { role: lastAdminId, reset: lastAdminId, disable: lastAdminId };
          }
          return row.id === me.id ? { reset: ownResetId } : {};
        };
        const columns: Column<Operator>[] = [
          {
            header: t("users.email"),
            cell: (row) =>
              row.id === me.id ? t("operators.you", { email: row.email }) : row.email,
          },
          { header: t("users.role"), cell: (row) => t(`role.${row.role}`) },
          { header: t("tenants.status"), cell: (row) => <OperatorStatus operator={row} /> },
          {
            header: t("operators.lastLogin"),
            cell: (row) =>
              row.last_login_at ? <DateTime value={row.last_login_at} /> : t("operators.never"),
          },
          { header: t("users.created"), cell: (row) => <DateTime value={row.created_at} dayOnly /> },
        ];
        if (me.role === "admin") {
          columns.push({
            header: t("users.actions"),
            cell: (row) => (
              <RowActions operator={row} blockedBy={blockedBy(row)} onOpen={setOpen} />
            ),
          });
        }
        return (
          <>
            <AdminOnly>
              {lastAdmin ? (
                <p id={lastAdminId}>{t("operators.lastAdmin", { email: lastAdmin.email })}</p>
              ) : (
                <p id={ownResetId}>{t("operators.ownReset")}</p>
              )}
              <div className="actions">
                <Button onClick={() => setOpen({ kind: "create" })}>
                  {t("createOperator.open")}
                </Button>
              </div>
            </AdminOnly>
            <Table
              caption={t("operators.title")}
              columns={columns}
              rows={items}
              rowKey={(row) => row.id}
              empty=""
            />
            {open?.kind === "create" && <CreateDialog {...dialogProps} />}
            {operator && Shown && (
              <Shown operator={operator} own={operator.id === me.id} {...dialogProps} />
            )}
          </>
        );
      }}
    </Loaded>
  );
}

export function Operators() {
  // Out of the list, so that nothing that happens to the list can take it away.
  const [issued, setIssued] = useState<Issued | null>(null);
  return (
    <>
      <h1>{t("operators.title")}</h1>
      <p>{t("operators.text")}</p>
      <OperatorList onIssued={setIssued} />
      {issued && (
        <PasswordDialog
          email={issued.operator.email}
          password={issued.temporary_password}
          expiresAt={issued.expires_at}
          onClose={() => setIssued(null)}
        />
      )}
    </>
  );
}
