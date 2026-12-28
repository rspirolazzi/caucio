"use client";

import { useState } from "react";
import { ActionForm } from "@/components/action-form";
import { Field } from "@/components/field";
import { Notice } from "@/components/notice";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import type { ApiError } from "@/lib/api/errors";
import type { components } from "@/lib/api/schema";
import { useTenant } from "./tenant-frame";

export type User = components["schemas"]["PanelUser"];
export type Issued = components["schemas"]["PanelUserWithPassword"];
type Role = User["role"];

const ROLES: Role[] = ["admin", "write", "read"];
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

type DialogProps = {
  /** Reads the users again. */
  refresh: () => Promise<unknown>;
  /** Closes the dialog and shows the password, which only exists in this answer. */
  onIssued: (issued: Issued) => void;
  onClose: () => void;
};
type UserDialogProps = DialogProps & {
  user: User;
  /** Without this user, nobody could manage the tenant. */
  onlyAdmin: boolean;
};

type RoleFieldProps = {
  label: string;
  value: Role | "";
  error?: string;
  onChange: (role: Role) => void;
};

function RoleField({ label, value, error, onChange }: RoleFieldProps) {
  return (
    <Field label={label} hint={t("users.roleHint")} error={error}>
      {(control) => (
        <select
          {...control}
          value={value}
          onChange={(event) => onChange(event.target.value as Role)}
        >
          {value === "" && <option value="">{t("users.chooseRole")}</option>}
          {ROLES.map((role) => (
            <option key={role} value={role}>
              {t(`userRole.${role}`)}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

export function CreateDialog({ refresh, onIssued, onClose }: DialogProps) {
  const { tenant } = useTenant();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role | "">("");
  const [checked, setChecked] = useState(false);
  // The API knows more about what is a valid email.
  const [rejected, setRejected] = useState(false);
  const wrongEmail = !EMAIL.test(email.trim());
  return (
    <ActionForm
      title={t("createUser.title", { tenant: tenant.name })}
      failed={t("createUser.failed")}
      submit={t("createUser.submit")}
      check={() => {
        setChecked(true);
        return !wrongEmail && role !== "";
      }}
      send={async () => {
        if (role === "") return;
        const issued = await request("post", "/admin/tenants/{tenant_id}/users", {
          path: { tenant_id: tenant.tenant_id },
          body: { email: email.trim(), role },
        });
        onIssued(issued);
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
      <p>{t("createUser.next")}</p>
    </ActionForm>
  );
}

function OnlyAdmin() {
  const { tenant } = useTenant();
  return <Notice tone="warning" title={t("users.onlyAdmin", { tenant: tenant.name })} />;
}

export function RoleDialog({ user, onlyAdmin, refresh, onClose }: UserDialogProps) {
  const { tenant } = useTenant();
  const [role, setRole] = useState<Role>(user.role);
  const [checked, setChecked] = useState(false);
  return (
    <ActionForm
      title={t("changeRole.title", { email: user.email })}
      failed={t("changeRole.failed")}
      submit={t("changeRole.submit")}
      check={() => {
        setChecked(true);
        return role !== user.role;
      }}
      send={async () => {
        await request("patch", "/admin/tenants/{tenant_id}/users/{user_id}", {
          path: { tenant_id: tenant.tenant_id, user_id: user.id },
          body: { role, expected_role: user.role },
        });
        await refresh();
      }}
      onFailed={refresh}
      onClose={onClose}
    >
      <p>{t("changeRole.current", { role: t(`userRole.${user.role}`) })}</p>
      <RoleField
        label={t("changeRole.new")}
        value={role}
        error={checked && role === user.role ? t("changeRole.same") : undefined}
        onChange={setRole}
      />
      {onlyAdmin && role !== "admin" && <OnlyAdmin />}
      <p>{t("changeRole.effect")}</p>
    </ActionForm>
  );
}

export function RevokeDialog({ user, onlyAdmin, refresh, onClose }: UserDialogProps) {
  const { tenant } = useTenant();
  return (
    <ActionForm
      title={t("revokeUser.title", { email: user.email, tenant: tenant.name })}
      failed={t("revokeUser.failed")}
      submit={t("revokeUser.submit")}
      danger
      check={() => true}
      send={async () => {
        await request("delete", "/admin/tenants/{tenant_id}/users/{user_id}", {
          path: { tenant_id: tenant.tenant_id, user_id: user.id },
        });
        await refresh();
      }}
      onFailed={refresh}
      onClose={onClose}
    >
      {onlyAdmin && <OnlyAdmin />}
      <ul>
        <li>{t("revokeUser.access")}</li>
        <li>{t("revokeUser.kept")}</li>
        <li>{t("revokeUser.again")}</li>
      </ul>
    </ActionForm>
  );
}

export function ResetDialog({ user, refresh, onIssued, onClose }: UserDialogProps) {
  const { tenant } = useTenant();
  return (
    <ActionForm
      title={t("resetPassword.title", { email: user.email })}
      failed={t("resetPassword.failed")}
      submit={t("resetPassword.submit")}
      check={() => true}
      send={async () => {
        const issued = await request(
          "post",
          "/admin/tenants/{tenant_id}/users/{user_id}/temporary-password",
          { path: { tenant_id: tenant.tenant_id, user_id: user.id } },
        );
        onIssued(issued);
      }}
      onFailed={refresh}
      onClose={onClose}
    >
      <p>{t("resetPassword.effect")}</p>
    </ActionForm>
  );
}
