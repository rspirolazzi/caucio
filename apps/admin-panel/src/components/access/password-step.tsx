"use client";

import { type FormEvent, useState } from "react";
import { Button } from "@/components/button";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import type { Session } from "@/lib/session";

type Problem = { field: "new" | "repeat"; text: string };

function problemOf(password: string, repeated: string): Problem | null {
  // Characters as the API counts them, not UTF-16 units.
  const length = [...password].length;
  if (length < 12 || length > 128) return { field: "new", text: t("setup.password.length") };
  if (password !== repeated) return { field: "repeat", text: t("setup.password.different") };
  return null;
}

export function PasswordStep({ onChanged }: { onChanged: (session: Session) => void }) {
  const [problem, setProblem] = useState<Problem | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const password = String(values.get("new"));
    const found = problemOf(password, String(values.get("repeat")));
    setProblem(found);
    setError(null);
    if (found) {
      const input = form.elements.namedItem(found.field);
      if (input instanceof HTMLElement) input.focus();
      return;
    }
    setBusy(true);
    try {
      onChanged(await request("post", "/auth/setup/password", { body: { new_password: password } }));
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate>
      <h2>{t("setup.password.title")}</h2>
      {error && <ErrorNotice title={t("setup.password.failed")} error={error} />}
      <Field
        label={t("setup.password.new")}
        hint={t("setup.password.hint")}
        error={problem?.field === "new" ? problem.text : undefined}
      >
        {(control) => (
          <input {...control} name="new" type="password" autoComplete="new-password" />
        )}
      </Field>
      <Field
        label={t("setup.password.repeat")}
        error={problem?.field === "repeat" ? problem.text : undefined}
      >
        {(control) => (
          <input {...control} name="repeat" type="password" autoComplete="new-password" />
        )}
      </Field>
      <Button type="submit" busy={busy}>
        {t("setup.password.submit")}
      </Button>
    </form>
  );
}
