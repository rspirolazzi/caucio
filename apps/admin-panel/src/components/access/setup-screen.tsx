"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ErrorNotice, Notice } from "@/components/notice";
import { t } from "@/i18n";
import { onSessionLost } from "@/lib/api/client";
import { useResource } from "@/lib/api/use-resource";
import { PasswordStep } from "./password-step";
import { RecoveryCodes } from "./recovery-codes";
import { SecondFactorStep } from "./second-factor-step";

export function SetupScreen() {
  const router = useRouter();
  const { data: session, error, mutate } = useResource("/auth/session", {});
  // Only in the memory of this screen.
  const [codes, setCodes] = useState<string[] | null>(null);
  const finished = session?.stage === "active" && codes === null;

  // The setup lasts fifteen minutes. The next login continues at the step that was left.
  useEffect(
    () => onSessionLost(() => codes === null && router.replace("/login")),
    [router, codes],
  );
  useEffect(() => {
    if (finished) router.replace("/");
  }, [router, finished]);

  if (codes) return <RecoveryCodes codes={codes} onLeave={() => router.replace("/")} />;
  if (session?.stage === "setup") {
    return (
      <>
        <h1>{t("setup.title")}</h1>
        {session.pending.includes("password") ? (
          <PasswordStep onChanged={(changed) => mutate(changed, { revalidate: false })} />
        ) : (
          <SecondFactorStep
            onConfirmed={(result) => {
              setCodes(result.recovery_codes);
              void mutate(result.session, { revalidate: false });
            }}
          />
        )}
      </>
    );
  }
  if (error && error.status !== 401) {
    return (
      <ErrorNotice title={t("session.loadFailed")} error={error} onRetry={() => void mutate()} />
    );
  }
  return <Notice tone="progress" title={t("session.loading")} />;
}
