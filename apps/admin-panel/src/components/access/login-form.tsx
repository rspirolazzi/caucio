"use client";

import { type FormEvent, useRef, useState } from "react";
import { Button } from "@/components/button";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import type { Session } from "@/lib/session";

type LoginFormProps = {
  email?: string;
  onLogin: (session: Session) => void;
};

export function LoginForm({ email = "", onLogin }: LoginFormProps) {
  const form = useRef<HTMLFormElement>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const code = String(values.get("code")).trim();
    setBusy(true);
    setError(null);
    try {
      onLogin(
        await request("post", "/auth/login", {
          body: {
            email: String(values.get("email")),
            password: String(values.get("password")),
            ...(code && { code }),
          },
        }),
      );
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
      setBusy(false);
      // A code works once, so the same one is of no use.
      const input = form.current?.elements.namedItem("code");
      if (input instanceof HTMLInputElement) input.value = "";
    }
  }

  return (
    <form ref={form} onSubmit={submit}>
      {error && <ErrorNotice title={t("login.failed")} error={error} />}
      <Field label={t("login.email")}>
        {(control) => (
          <input
            {...control}
            name="email"
            type="email"
            autoComplete="username"
            defaultValue={email}
            maxLength={255}
            required
          />
        )}
      </Field>
      <Field label={t("login.password")}>
        {(control) => (
          <input
            {...control}
            name="password"
            type="password"
            autoComplete="current-password"
            maxLength={128}
            required
          />
        )}
      </Field>
      <Field label={t("login.code")} hint={t("login.codeHint")}>
        {(control) => (
          <input
            {...control}
            name="code"
            autoComplete="one-time-code"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={32}
          />
        )}
      </Field>
      <Button type="submit" busy={busy}>
        {t("login.submit")}
      </Button>
    </form>
  );
}
