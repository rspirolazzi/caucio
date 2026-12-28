"use client";

import { useState } from "react";
import { ActionForm } from "@/components/action-form";
import { Field } from "@/components/field";
import { Notice } from "@/components/notice";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import type { ApiError } from "@/lib/api/errors";
import type { components } from "@/lib/api/schema";

export type Operator = components["schemas"]["OperatorView"];
export type Issued = components["schemas"]["OperatorWithPassword"];
type Role = Operator["role"];

const ROLES: Role[] = ["admin", "read"];
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

type DialogProps = {
  /** Reads the operators again. */
  refresh: () => Promise<unknown>;
  /** Closes the dialog and shows the password, which only exists in this answer. */
  onIssued: (issued: Issued) => void;
  onClose: () => void;
};
type OperatorDialogProps = DialogProps & {
  operator: Operator;
  /** The account of the person who is using the panel. */
  own: boolean;
};

/** Sends what the person was seeing too, so that a change of someone else is not lost. */
async function update(
  { operator, own, refresh }: OperatorDialogProps,
  change: Partial<Pick<Operator, "role" | "status">>,
) {
  const { id, role, status } = operator;
  await request("patch", "/admin/operators/{operator_id}", {
    path: { operator_id: id },
    body: { role, status, expected_role: role, expected_status: status, ...change },
  });
  // The change closed this session too.
  if (own) window.location.replace("/login");
  else await refresh();
}

type RoleFieldProps = {
  label: string;
  value: Role | "";
  error?: string;
  onChange: (role: Role) => void;
};

function RoleField({ label, value, error, onChange }: RoleFieldProps) {
  return (
    <Field label={label} hint={t("operators.roleHint")} error={error}>
      {(control) => (
        <select
          {...control}
          value={value}
          onChange={(event) => onChange(event.target.value as Role)}
        >
          {value === "" && <option value="">{t("users.chooseRole")}</option>}
          {ROLES.map((role) => (
            <option key={role} value={role}>
              {t(`role.${role}`)}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

export function CreateDialog({ refresh, onIssued, onClose }: DialogProps) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role | "">("");
  const [checked, setChecked] = useState(false);
  // The API knows more about what is a valid email.
  const [rejected, setRejected] = useState(false);
  const wrongEmail = !EMAIL.test(email.trim());
  return (
    <ActionForm
      title={t("createOperator.title")}
      failed={t("createOperator.failed")}
      submit={t("createOperator.submit")}
      check={() => {
        setChecked(true);
        return !wrongEmail && role !== "";
      }}
      send={async () => {
        if (role === "") return;
        onIssued(
          await request("post", "/admin/operators", { body: { email: email.trim(), role } }),
        );
      }}
      onFailed={(error: ApiError) => {
        setRejected(error.fields.some(({ field }) => field === "email"));
        return refresh();
      }}
      onClose={onClose}
    >
      <Field
        label={t("users.email")}
        error={(checked && wrongEmail) || rejected ? t("newTenant.emailInvalid") : undefined}
      >
        {(control) => (
          <input
            {...control}
            type="email"
            autoComplete="off"
            maxLength={255}
            value={email}
            onChange={(event) => {
              setEmail(event.target.value);
              setRejected(false);
            }}
          />
        )}
      </Field>
      <RoleField
        label={t("users.role")}
        value={role}
        error={checked && !role ? t("users.roleMissing") : undefined}
        onChange={setRole}
      />
      <p>{t("createOperator.next")}</p>
    </ActionForm>
  );
}

function OwnAccount({ own }: { own: boolean }) {
  return own && <Notice tone="warning" title={t("operators.own")} />;
}

export function RoleDialog(props: OperatorDialogProps) {
  const { operator } = props;
  const [role, setRole] = useState<Role>(operator.role);
  const [checked, setChecked] = useState(false);
  return (
    <ActionForm
      title={t("changeRole.title", { email: operator.email })}
      failed={t("changeRole.failed")}
      submit={t("changeRole.submit")}
      check={() => {
        setChecked(true);
        return role !== operator.role;
      }}
      send={() => update(props, { role })}
      onFailed={props.refresh}
      onClose={props.onClose}
    >
      <OwnAccount own={props.own} />
      <p>{t("changeRole.current", { role: t(`role.${operator.role}`) })}</p>
      <RoleField
        label={t("changeRole.new")}
        value={role}
        error={checked && role === operator.role ? t("changeRole.same") : undefined}
        onChange={setRole}
      />
      <p>{t("operators.roleEffect")}</p>
    </ActionForm>
  );
}

export function DisableDialog(props: OperatorDialogProps) {
  return (
    <ActionForm
      title={t("disableOperator.title", { email: props.operator.email })}
      failed={t("disableOperator.failed")}
      submit={t("disableOperator.submit")}
      danger
      check={() => true}
      send={() => update(props, { status: "disabled" })}
      onFailed={props.refresh}
      onClose={props.onClose}
    >
      <OwnAccount own={props.own} />
      <ul>
        <li>{t("disableOperator.access")}</li>
        <li>{t("disableOperator.kept")}</li>
        <li>{t("disableOperator.again")}</li>
      </ul>
    </ActionForm>
  );
}

export function EnableDialog(props: OperatorDialogProps) {
  const { email, role } = props.operator;
  return (
    <ActionForm
      title={t("enableOperator.title", { email })}
      failed={t("enableOperator.failed")}
      submit={t("enableOperator.submit")}
      check={() => true}
      send={() => update(props, { status: "active" })}
      onFailed={props.refresh}
      onClose={props.onClose}
    >
      <p>{t("enableOperator.role", { role: t(`role.${role}`) })}</p>
      <p>{t("enableOperator.access")}</p>
    </ActionForm>
  );
}

export function ResetDialog({ operator, refresh, onIssued, onClose }: OperatorDialogProps) {
  return (
    <ActionForm
      title={t("resetOperator.title", { email: operator.email })}
      failed={t("resetOperator.failed")}
      submit={t("resetOperator.submit")}
      danger
      check={() => true}
      send={async () => {
        onIssued(
          await request("post", "/admin/operators/{operator_id}/reset-access", {
            path: { operator_id: operator.id },
          }),
        );
      }}
      onFailed={refresh}
      onClose={onClose}
    >
      <ul>
        <li>{t("resetOperator.sessions")}</li>
        <li>{t("resetOperator.again")}</li>
      </ul>
    </ActionForm>
  );
}
