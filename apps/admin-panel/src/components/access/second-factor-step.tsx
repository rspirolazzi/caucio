"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { Button } from "@/components/button";
import { CopyText } from "@/components/copy-text";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { QrCode } from "@/components/qr-code";
import { t } from "@/i18n";
import { type Result, request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";

type SecondFactorStepProps = {
  onConfirmed: (result: Result<"post", "/auth/setup/mfa/confirm">) => void;
};

export function SecondFactorStep({ onConfirmed }: SecondFactorStepProps) {
  const [factor, setFactor] = useState<Result<"post", "/auth/setup/mfa"> | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);

  // The button that had the focus is gone, in the previous step too.
  useEffect(() => title.current?.focus(), []);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
    }
    setBusy(false);
  }

  const show = () => run(async () => setFactor(await request("post", "/auth/setup/mfa", {})));

  function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const code = String(new FormData(event.currentTarget).get("code")).replace(/\s/g, "");
    void run(async () =>
      onConfirmed(await request("post", "/auth/setup/mfa/confirm", { body: { code } })),
    );
  }

  return (
    <>
      <h2 ref={title} tabIndex={-1}>
        {t("setup.mfa.title")}
      </h2>
      {error && (
        <ErrorNotice
          title={t(factor ? "setup.mfa.failed" : "setup.mfa.showFailed")}
          error={error}
        />
      )}
      {factor ? (
        <form onSubmit={confirm}>
          <p>{t("setup.mfa.scan")}</p>
          <QrCode value={factor.otpauth_uri} label={t("setup.mfa.qr")} />
          <p>{t("setup.mfa.manual")}</p>
          <div className="stack">
            <CopyText label={t("setup.mfa.secret")} value={factor.secret} />
          </div>
          <Field label={t("setup.mfa.code")}>
            {(control) => (
              <input
                {...control}
                name="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="\s*[0-9]{3}\s*[0-9]{3}\s*"
                required
              />
            )}
          </Field>
          <Button type="submit" busy={busy}>
            {t("setup.mfa.submit")}
          </Button>
        </form>
      ) : (
        <>
          <p>{t("setup.mfa.text")}</p>
          <Button busy={busy} onClick={show}>
            {t("setup.mfa.show")}
          </Button>
        </>
      )}
    </>
  );
}
