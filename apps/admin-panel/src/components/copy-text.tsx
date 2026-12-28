"use client";

import { useState } from "react";
import { t } from "@/i18n";
import { Button } from "./button";

type CopyTextProps = {
  /** What is copied, to tell this button from others. */
  label: string;
  value: string;
};

export function CopyText({ label, value }: CopyTextProps) {
  const [result, setResult] = useState<"copied" | "failed" | null>(null);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setResult("copied");
    } catch {
      // Without permission, or without https. The text can still be selected.
      setResult("failed");
    }
  }

  return (
    <div className="copy-text">
      <code className="copy-text__value">{value}</code>
      <Button variant="secondary" onClick={copy} aria-label={t("copy.action", { label })}>
        {t("copy.button")}
      </Button>
      <span role="status">{result && t(`copy.${result}`)}</span>
    </div>
  );
}
