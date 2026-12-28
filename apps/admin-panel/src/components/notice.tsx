import type { ReactNode } from "react";
import { t } from "@/i18n";
import { type ApiError, errorText } from "@/lib/api/errors";
import { Button } from "./button";
import { type Tone, ToneIcon } from "./icon";

type NoticeProps = { tone: Tone; title: string; children?: ReactNode };

export function Notice({ tone, title, children }: NoticeProps) {
  return (
    <div className={`notice tone-${tone}`} role={tone === "danger" ? "alert" : "status"}>
      <ToneIcon tone={tone} />
      <div className="notice__body">
        <p className="notice__title">{title}</p>
        {children}
      </div>
    </div>
  );
}

type ErrorNoticeProps = {
  /** What could not be done or shown. */
  title: string;
  error: ApiError;
  onRetry?: () => void;
  /** Trying again. */
  busy?: boolean;
};

export function ErrorNotice({ title, error, onRetry, busy }: ErrorNoticeProps) {
  return (
    <Notice tone="danger" title={title}>
      <p className="notice__text">{errorText(error)}</p>
      {error.reference && (
        <p className="notice__reference">
          {t("error.reference")} <code>{error.reference}</code>
        </p>
      )}
      {onRetry && (
        <Button variant="secondary" busy={busy} onClick={onRetry}>
          {t("common.retry")}
        </Button>
      )}
    </Notice>
  );
}
