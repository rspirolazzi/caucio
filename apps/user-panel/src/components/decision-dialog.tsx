import { type ReactNode, useRef, useState } from "react";
import { t } from "@/i18n";
import { ApiError } from "@/lib/api/errors";
import { Button } from "./button";
import { Dialog } from "./dialog";
import { ErrorNotice } from "./notice";
import { Text } from "./text";

type DecisionDialogProps = {
  title: string;
  action: string;
  failure: string;
  danger?: boolean;
  /** What to look at if the answer was lost, because it may have been made. */
  uncertain: string;
  cancel?: string;
  /** Returns false if there is something to correct first. */
  onSubmit: () => Promise<void> | false;
  onClose: () => void;
  /** The list may have changed, although the answer was an error. */
  onRefresh: () => void;
  children: ReactNode;
};

/** A decision that the server has to accept. It closes by itself only when it was accepted. */
export function DecisionDialog({
  title, action, failure, danger = false, uncertain, cancel = t("common.cancel"), onSubmit, onClose, onRefresh, children,
}: DecisionDialogProps) {
  const [error, setError] = useState<ApiError | null>(null);
  const [sending, setSending] = useState(false);
  // Two presses can come before the screen shows that it is sending.
  const busy = useRef(false);

  async function submit() {
    if (busy.current) return;
    setError(null);
    const sent = onSubmit();
    if (!sent) return;
    busy.current = true;
    setSending(true);
    try {
      await sent;
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setError(problem);
      onRefresh();
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  return (
    <Dialog
      title={title}
      // While it is sending, closing would hide a password that nobody can see again.
      onClose={() => !busy.current && onClose()}
      actions={
        <>
          <Button variant="secondary" label={cancel} disabled={sending} onPress={onClose} />
          <Button
            variant={danger ? "danger" : "primary"}
            label={action}
            busy={sending}
            needsConnection
            onPress={() => void submit()}
          />
        </>
      }
    >
      {error && <ErrorNotice title={failure} error={error} />}
      {/* It may have been made, and then only the answer was lost. */}
      {error && (error.status === 0 || error.status >= 500) && <Text>{uncertain}</Text>}
      {children}
    </Dialog>
  );
}
