"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/button";
import { CopyText } from "@/components/copy-text";
import { Dialog } from "@/components/dialog";
import { Notice } from "@/components/notice";
import { t } from "@/i18n";

type RecoveryCodesProps = { codes: string[]; onLeave: () => void };

export function RecoveryCodes({ codes, onLeave }: RecoveryCodesProps) {
  const [leaving, setLeaving] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    title.current?.focus();
    // Closing or reloading the page asks too, with the text of the browser.
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  return (
    <>
      <h1 ref={title} tabIndex={-1}>
        {t("setup.codes.title")}
      </h1>
      <p>{t("setup.codes.text")}</p>
      <Notice tone="warning" title={t("setup.codes.once")} />
      <div className="stack stack--lines">
        <CopyText label={t("setup.codes.label")} value={codes.join("\n")} />
      </div>
      <Button onClick={() => setLeaving(true)}>{t("setup.codes.enter")}</Button>
      {leaving && (
        <Dialog
          title={t("setup.codes.confirmTitle")}
          onClose={() => setLeaving(false)}
          actions={
            <>
              <Button variant="secondary" onClick={() => setLeaving(false)}>
                {t("setup.codes.back")}
              </Button>
              <Button onClick={onLeave}>{t("setup.codes.leave")}</Button>
            </>
          }
        >
          <p>{t("setup.codes.confirmText")}</p>
        </Dialog>
      )}
    </>
  );
}
