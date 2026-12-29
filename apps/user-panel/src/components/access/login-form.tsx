import { useState } from "react";
import { Platform } from "react-native";
import { Button } from "@/components/button";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import type { Me } from "@/lib/me";
import { isTenant } from "@/lib/routes";
import { saveTenant, saveToken } from "@/lib/storage";

type LoginFormProps = {
  tenant?: string;
  email?: string;
  /** The session ended: the merchant is the one of the screen behind. */
  again?: boolean;
  onLogin: (tenant: string, me: Me) => void;
  onSuspended: () => void;
};

export function LoginForm({
  tenant: initialTenant = "",
  email: initialEmail = "",
  again = false,
  onLogin,
  onSuspended,
}: LoginFormProps) {
  const [typedTenant, setTypedTenant] = useState(initialTenant);
  const [email, setEmail] = useState(initialEmail);
  const [password, setPassword] = useState("");
  const [missing, setMissing] = useState<"tenant" | "email" | "password" | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (busy) return;
    const tenant = typedTenant.trim().toLowerCase();
    const wrong = !isTenant(tenant) ? "tenant" : !email.trim() ? "email" : password ? null : "password";
    setMissing(wrong);
    setError(null);
    if (wrong) return;
    setBusy(true);
    try {
      const { me, token } = await request(tenant, "post", "/session", {
        body: { email, password, client: Platform.OS === "web" ? "web" : "android" },
      });
      if (token) await saveToken(tenant, token);
      await saveTenant(tenant);
      setPassword("");
      setBusy(false);
      onLogin(tenant, me);
    } catch (failure) {
      setBusy(false);
      // The phone could also refuse to keep the session.
      const problem = failure instanceof ApiError ? failure : new ApiError(0, "DEVICE_STORAGE");
      if (problem.code === "TENANT_SUSPENDED") onSuspended();
      else setError(problem);
    }
  }

  return (
    <>
      {error && <ErrorNotice title={t("login.failed")} error={error} />}
      {!again && (
        <Field
          label={t("login.tenant")}
          hint={t("login.tenantHint")}
          error={missing === "tenant" ? t("login.tenantWrong") : undefined}
          value={typedTenant}
          onChangeText={setTypedTenant}
          onSubmitEditing={submit}
          autoComplete="organization"
          autoCapitalize="none"
          autoCorrect={false}
          maxLength={63}
        />
      )}
      <Field
        label={t("login.email")}
        error={missing === "email" ? t("login.emailMissing") : undefined}
        value={email}
        onChangeText={setEmail}
        onSubmitEditing={submit}
        autoComplete="username"
        inputMode="email"
        autoCapitalize="none"
        autoCorrect={false}
        maxLength={255}
      />
      <Field
        label={t("login.password")}
        error={missing === "password" ? t("login.passwordMissing") : undefined}
        value={password}
        onChangeText={setPassword}
        onSubmitEditing={submit}
        autoComplete="current-password"
        secureTextEntry
        maxLength={128}
      />
      <Button label={t("login.submit")} busy={busy} onPress={submit} />
    </>
  );
}
