"use client";

import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { t } from "@/i18n";
import { ApiError } from "@/lib/api/errors";
import { Button } from "./button";
import { Dialog } from "./dialog";
import { ErrorNotice } from "./notice";

type ActionFormProps = {
  title: string;
  failed: string;
  submit: string;
  danger?: boolean;
  children: ReactNode;
  /** Reading what the person needs to know before confirming. */
  waiting?: boolean;
  /** False if there is something to correct before sending it. */
  check: () => boolean;
  send: () => Promise<unknown>;
  onClose: () => void;
  onFailed: (error: ApiError) => Promise<unknown>;
};

/** A dialog that sends something, stays open if it fails, and says why. */
export function ActionForm(props: ActionFormProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const form = useRef<HTMLFormElement>(null);
  const [rejected, setRejected] = useState(0);
  // Once the problems are on the page, it goes to the first one.
  useEffect(() => {
    if (rejected) form.current?.querySelector<HTMLElement>("[aria-invalid]")?.focus();
  }, [rejected]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!props.check()) {
      setRejected((times) => times + 1);
      return;
    }
    setBusy(true);
    try {
      await props.send();
      props.onClose();
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      await props.onFailed(failure);
      setError(failure);
      setBusy(false);
    }
  }

  return (
    <Dialog title={props.title} onClose={busy ? undefined : props.onClose}>
      <form ref={form} onSubmit={submit} noValidate>
        {error && <ErrorNotice title={props.failed} error={error} />}
        {props.children}
        <div className="dialog__actions">
          <Button variant="secondary" onClick={() => !busy && props.onClose()}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" variant={props.danger ? "danger" : "primary"} busy={busy || props.waiting}>
            {props.submit}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
