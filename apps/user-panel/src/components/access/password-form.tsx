import { useState } from "react";
import { Button } from "@/components/button";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import { useMe } from "@/lib/me";

type Problem = { field: "current" | "next" | "repeated"; text: string };

type PasswordFormProps = {
  /** The one that somebody else generated, and that has to be replaced. */
  temporary?: boolean;
  onChanged: () => void;
};

export function PasswordForm({ temporary = false, onChanged }: PasswordFormProps) {
  const tenant = useTenant();
  const { email } = useMe();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeated, setRepeated] = useState("");
  const [problem, setProblem] = useState<Problem | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  function findProblem(): Problem | null {
    if (!current) return { field: "current", text: t("password.currentMissing") };
    if (next.length < 12 || next.length > 128) return { field: "next", text: t("password.length") };
    if (next === current) return { field: "next", text: t("password.same") };
    if (next.trim().toLowerCase() === email) return { field: "next", text: t("password.isEmail") };
    if (next !== repeated) return { field: "repeated", text: t("password.different") };
    return null;
  }

  async function submit() {
    if (busy) return;
    const found = findProblem();
    setProblem(found);
    setError(null);
    if (found) return;
    setBusy(true);
    try {
      await request(tenant, "put", "/me/password", {
        body: { current_password: current, new_password: next },
      });
      setCurrent("");
      setNext("");
      setRepeated("");
      onChanged();
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
    } finally {
      setBusy(false);
    }
  }

  const errorOf = (field: Problem["field"]) => (problem?.field === field ? problem.text : undefined);
  const shared = { secureTextEntry: true, onSubmitEditing: submit } as const;
  return (
    <>
      {error && <ErrorNotice title={t("password.failed")} error={error} />}
      <Field
        {...shared}
        label={t(temporary ? "password.temporary" : "password.current")}
        error={errorOf("current")}
        value={current}
        onChangeText={setCurrent}
        autoComplete="current-password"
        maxLength={128}
      />
      <Field
        {...shared}
        label={t("password.next")}
        hint={t("password.hint")}
        error={errorOf("next")}
        value={next}
        onChangeText={setNext}
        autoComplete="new-password"
      />
      <Field
        {...shared}
        label={t("password.repeat")}
        error={errorOf("repeated")}
        value={repeated}
        onChangeText={setRepeated}
        autoComplete="new-password"
      />
      <Button label={t("password.submit")} busy={busy} needsConnection onPress={submit} />
    </>
  );
}
