"use client";

import { useEffect, useState } from "react";
import { t } from "@/i18n";
import { Button } from "./button";
import { CopyText } from "./copy-text";
import { DateTime } from "./date-time";
import { Dialog } from "./dialog";
import { Notice } from "./notice";

type PasswordDialogProps = {
  email: string;
  password: string;
  expiresAt: string;
  onClose: () => void;
};

/** It lives only here. Leaving asks first, because it cannot be shown again. */
export function PasswordDialog({ email, password, expiresAt, onClose }: PasswordDialogProps) {
  const [leaving, setLeaving] = useState(false);
  useEffect(() => {
    // Closing or reloading the page asks too, with the text of the browser.
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);
  return (
    <Dialog
      title={t(leaving ? "issued.leaveTitle" : "issued.title", { email })}
      onClose={() => setLeaving(!leaving)}
      actions={
        leaving ? (
          <>
            <Button variant="secondary" onClick={() => setLeaving(false)}>
              {t("issued.back")}
            </Button>
            <Button onClick={onClose}>{t("issued.leave")}</Button>
          </>
        ) : (
          <Button onClick={() => setLeaving(true)}>{t("issued.done")}</Button>
        )
      }
    >
      {leaving ? (
        <p>{t("issued.leaveText")}</p>
      ) : (
        <>
          <Notice tone="warning" title={t("issued.once")} />
          <CopyText label={t("issued.label")} value={password} />
          <p>
            {t("issued.expires")} <DateTime value={expiresAt} />
          </p>
          <p>{t("issued.change")}</p>
        </>
      )}
    </Dialog>
  );
}
