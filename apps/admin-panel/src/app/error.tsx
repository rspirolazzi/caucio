"use client";

import { Button } from "@/components/button";
import { t } from "@/i18n";

export default function PageError({ reset }: { reset: () => void }) {
  return (
    <main className="page">
      <h1>{t("pageError.title")}</h1>
      <p>{t("pageError.text")}</p>
      <Button onClick={reset}>{t("common.retry")}</Button>
    </main>
  );
}
