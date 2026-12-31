import { useRef, useState } from "react";
import { StyleSheet, View } from "react-native";
import { useSWRConfig } from "swr";
import { Button } from "@/components/button";
import { Dialog } from "@/components/dialog";
import { ErrorNotice, Notice } from "@/components/notice";
import { channelName } from "@/components/status";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import { newKey } from "@/lib/new-key";
import type { OrderDetail } from "@/lib/orders";
import { RejectOrder } from "./reject-order";

type State = OrderDetail["status"];
/** What the person decided, looking at an order in `from`. */
type Intent = { from: string; to: State; key: string };
type Outcome = { intent: Intent; error?: ApiError };

const CLOSURES = ["CANCELLED", "FAILED"];
/** The second press of a double one would land on the button that takes the place of the first. */
const REST_MS = 600;

const canRetry = ({ status }: ApiError) => status === 0 || status === 429 || status >= 500;

type OrderActionsProps = {
  order: OrderDetail;
  /** Shows an answer of the API or, without one, asks for the order again. */
  onRefresh: (order?: OrderDetail) => Promise<unknown>;
};

export function OrderActions({ order, onRefresh }: OrderActionsProps) {
  const tenant = useTenant();
  const { mutate } = useSWRConfig();
  const [confirming, setConfirming] = useState<Intent | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [sending, setSending] = useState<string | null>(null);
  const [cancellingThere, setCancellingThere] = useState(false);
  const [resting, setResting] = useState(false);
  // Two presses can come before the screen shows that it is sending.
  const busy = useRef(false);

  const channel = order.channel ? channelName(order.channel) : t("orders.theChannel");
  const failed = outcome?.error;

  function rest() {
    setResting(true);
    setTimeout(() => setResting(false), REST_MS);
  }

  function decide(to: State) {
    if (busy.current) return;
    // The same button after a failure is the same decision: the first one may have arrived.
    const same = failed && outcome.intent.to.code === to.code && outcome.intent.from === order.status.code;
    const intent = same ? outcome.intent : { from: order.status.code, to, key: newKey() };
    if (!CLOSURES.includes(to.code)) return void send(intent);
    setConfirming(intent);
    rest();
  }

  async function send(intent: Intent) {
    if (busy.current) return;
    busy.current = true;
    setConfirming(null);
    setSending(intent.to.code);
    try {
      const changed = await request(tenant, "post", "/orders/{order_id}/transitions", {
        path: { order_id: order.id },
        body: { from_status: intent.from, to_status: intent.to.code, idempotency_key: intent.key },
      });
      await onRefresh(changed);
      setOutcome({ intent });
      void mutate((key) => typeof key === "string" && key.startsWith('["/orders",'));
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      if (!canRetry(failure)) await onRefresh();
      setOutcome({ intent, error: failure });
    } finally {
      busy.current = false;
      setSending(null);
      rest();
    }
  }

  function describeOutcome() {
    if (!outcome || sending) return null;
    const { intent, error } = outcome;
    // It can also be known later, by the refresh, that a request without an answer did arrive.
    if (order.status.code === intent.to.code && error?.code !== "ORDER_CHANGED") {
      return <Notice tone="success" title={t("actions.done", { status: order.status.label })} />;
    }
    if (!error) return null;
    const moved = order.status.code !== intent.from;
    if (moved || error.code === "ORDER_CHANGED") {
      return (
        <Notice tone="warning" title={t("actions.changedTitle")}>
          <Text>
            {moved
              ? t("actions.changedText", { wanted: intent.to.label, status: order.status.label })
              : t("error.ORDER_CHANGED")}
          </Text>
        </Notice>
      );
    }
    return (
      <ErrorNotice
        title={t("actions.failed", { status: intent.to.label })}
        error={error}
        onRetry={canRetry(error) ? () => void send(intent) : undefined}
      />
    );
  }

  const cancelling = confirming?.to.code === "CANCELLED";
  const notice = describeOutcome();
  // The channel is told by itself, and it is the one that admits a cancellation.
  const connected = order.channel_options !== null;
  const canCancel = Boolean(order.channel_options?.cancel);
  const offers = order.next_states.length > 0 || canCancel;
  const byHand = connected && order.channel === "pedidosya" && order.next_states.some(({ code }) => code === "DELIVERED");
  if (!offers && !notice && !sending && !cancellingThere) return null;
  return (
    <View style={styles.actions}>
      {offers && (
        <>
          <View role="group" aria-label={t("actions.label")} style={styles.buttons}>
            {order.next_states.map((state) => (
              <Button
                key={state.code}
                variant={CLOSURES.includes(state.code) ? "secondary" : "primary"}
                label={labelOf(state)}
                busy={sending === state.code}
                disabled={sending !== null || resting}
                needsConnection
                onPress={() => decide(state)}
              />
            ))}
            {canCancel && (
              <Button
                variant="secondary"
                label={t("actions.cancel")}
                disabled={sending !== null || resting}
                needsConnection
                onPress={() => setCancellingThere(true)}
              />
            )}
          </View>
          {!connected && <Text variant="small">{t("actions.notTold", { channel })}</Text>}
          {byHand && <Text variant="small">{t("actions.deliveredByHand", { channel })}</Text>}
        </>
      )}
      {notice}
      {cancellingThere && (
        <RejectOrder order={order} kind="cancel" onClose={() => setCancellingThere(false)} />
      )}
      {confirming && (
        <Dialog
          title={t(cancelling ? "actions.cancelTitle" : "actions.failTitle", { reference: order.reference })}
          onClose={() => setConfirming(null)}
          actions={
            <>
              <Button variant="secondary" label={t("actions.keep")} onPress={() => setConfirming(null)} />
              <Button
                variant="danger"
                label={labelOf(confirming.to)}
                disabled={resting}
                needsConnection
                onPress={() => void send(confirming)}
              />
            </>
          }
        >
          <Text>{t("actions.noUndo")}</Text>
          <Text variant="strong">
            {t(cancelling ? "actions.cancelThere" : "actions.failThere", { channel })}
          </Text>
        </Dialog>
      )}
    </View>
  );
}

function labelOf({ code, label }: State): string {
  if (code === "CANCELLED") return t("actions.cancel");
  return code === "FAILED" ? t("actions.fail") : t("actions.advance", { status: label });
}

const styles = StyleSheet.create({
  actions: { gap: 10 },
  buttons: { flexDirection: "row", flexWrap: "wrap", gap: 12 },
});
