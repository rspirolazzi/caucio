import { useState } from "react";
import { DecisionDialog } from "@/components/decision-dialog";
import { Field } from "@/components/field";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { useTenant } from "@/lib/api/provider";
import { useMe } from "@/lib/me";
import type { Issued, Role, User } from "@/lib/team";
import { RoleChoice } from "./role-choice";

type DialogProps<Result> = {
  onDone: (result: Result) => void;
  onClose: () => void;
  onRefresh: () => void;
};

/** `user` is somebody who was removed and comes back. */
export function AddDialog({ user, onDone, ...rest }: DialogProps<Issued> & { user?: User }) {
  const tenant = useTenant();
  const [email, setEmail] = useState(user?.email ?? "");
  const [role, setRole] = useState<Role>(user?.role ?? "write");
  const [missing, setMissing] = useState(false);

  function submit() {
    const wrong = !/^[^\s@]+@[^\s@]+$/.test(email.trim());
    setMissing(wrong);
    if (wrong) return false;
    const body = { email: email.trim(), role };
    return request(tenant, "post", "/users", { body }).then(onDone);
  }

  return (
    <DecisionDialog
      uncertain={t("users.uncertain")}
      {...rest}
      title={user ? t("users.returnTitle", { email: user.email }) : t("users.addTitle")}
      action={t("users.add")}
      failure={t("users.addFailed")}
      onSubmit={submit}
    >
      {!user && (
        <Field
          label={t("login.email")}
          error={missing ? t("users.emailWrong") : undefined}
          value={email}
          onChangeText={setEmail}
          inputMode="email"
          autoCapitalize="none"
          autoCorrect={false}
          autoComplete="off"
          maxLength={255}
        />
      )}
      <RoleChoice value={role} onChange={setRole} />
      <Text>{t("users.addNext")}</Text>
    </DecisionDialog>
  );
}

type OneUser<Result> = DialogProps<Result> & { user: User };

export function RoleDialog({ user, onDone, ...rest }: OneUser<User>) {
  const tenant = useTenant();
  const self = useMe().id === user.id;
  const [role, setRole] = useState<Role>(user.role);
  // The list refreshes behind, and the decision was about what the person saw.
  const [expected] = useState(user.role);

  return (
    <DecisionDialog
      uncertain={t("users.uncertain")}
      {...rest}
      title={t("users.roleTitle", { email: user.email })}
      action={t("users.roleSave")}
      failure={t("users.roleFailed")}
      onSubmit={() =>
        request(tenant, "patch", "/users/{user_id}", {
          path: { user_id: user.id },
          body: { role, expected_role: expected },
        }).then(onDone)
      }
    >
      <RoleChoice value={role} onChange={setRole} />
      {self && role !== "admin" && <Text variant="strong">{t("users.roleSelf")}</Text>}
    </DecisionDialog>
  );
}

export function RevokeDialog({ user, onDone, ...rest }: OneUser<void>) {
  const tenant = useTenant();
  const self = useMe().id === user.id;
  return (
    <DecisionDialog
      uncertain={t("users.uncertain")}
      {...rest}
      danger
      title={t("users.revokeTitle", { email: user.email })}
      action={t("users.revoke")}
      failure={t("users.revokeFailed")}
      onSubmit={() =>
        request(tenant, "delete", "/users/{user_id}", { path: { user_id: user.id } }).then(() => onDone())
      }
    >
      <Text>{t(self ? "users.revokeSelf" : "users.revokeText")}</Text>
      <Text>{t("users.revokeKept")}</Text>
    </DecisionDialog>
  );
}

export function ResetDialog({ user, onDone, ...rest }: OneUser<Issued>) {
  const tenant = useTenant();
  return (
    <DecisionDialog
      uncertain={t("users.uncertain")}
      {...rest}
      title={t("users.resetTitle", { email: user.email })}
      action={t("users.reset")}
      failure={t("users.resetFailed")}
      onSubmit={() =>
        request(tenant, "post", "/users/{user_id}/temporary-password", {
          path: { user_id: user.id },
        }).then(onDone)
      }
    >
      <Text>{t("users.resetText")}</Text>
    </DecisionDialog>
  );
}
