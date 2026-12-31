import { useRef, useState } from "react";
import { ActivityIndicator, StyleSheet, View } from "react-native";
import { Button } from "@/components/button";
import { ErrorNotice, Notice } from "@/components/notice";
import { channelName } from "@/components/status";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import { type ChannelAction, failureText, isDeciding, isTold } from "@/lib/channel-actions";
import type { OrderSummary } from "@/lib/orders";
import { AcceptOrder } from "./accept-order";
import { RejectOrder } from "./reject-order";
import { ResponseTimer } from "./response-timer";
import { useShowOrder } from "./use-decision";

const nameOf = ({ channel }: OrderSummary) => (channel ? channelName(channel) : t("orders.theChannel"));

function Sending({ order }: { order: OrderSummary }) {
  return (
    <View role="status" aria-live="polite" style={styles.line}>
      <ActivityIndicator size="small" color={colors.primary} aria-hidden />
      <Text variant="strong">{t("answer.sending", { channel: nameOf(order) })}</Text>
    </View>
  );
}

function Retry({ order, action }: { order: OrderSummary; action: ChannelAction }) {
  const tenant = useTenant();
  const show = useShowOrder(order.id);
  const [error, setError] = useState<ApiError | null>(null);
  const [sending, setSending] = useState(false);
  // Two presses can come before the screen shows that it is sending.
  const busy = useRef(false);

  async function retry() {
    if (busy.current) return;
    busy.current = true;
    setSending(true);
    setError(null);
    try {
      await show(
        await request(tenant, "post", "/orders/{order_id}/channel-actions/{action_id}/retry", {
          path: { order_id: order.id, action_id: action.id },
        }),
      );
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setError(problem);
    } finally {
      busy.current = false;
      setSending(false);
    }
  }

  return (
    <>
      <View style={styles.line}>
        <Button
          variant="secondary"
          label={t("common.retry")}
          busy={sending}
          needsConnection
          onPress={() => void retry()}
        />
      </View>
      {error && <ErrorNotice title={t("answer.retryFailed")} error={error} />}
    </>
  );
}

/** The order already changed: this is only about whether the channel knows it. */
function Told({ order, action }: { order: OrderSummary; action: ChannelAction }) {
  const channel = nameOf(order);
  const ready = action.kind === "ready";
  if (action.status === "obsolete") return null;
  if (action.status === "failed" || action.status === "refused") {
    return (
      <Notice
        tone="danger"
        title={t(action.status === "failed" ? (ready ? "tell.readyFailed" : "tell.dispatchedFailed") : "tell.refused", { channel })}
      >
        <Text>{failureText(action.error_code)}</Text>
        {action.can_retry && <Retry order={order} action={action} />}
      </Notice>
    );
  }
  if (action.status === "confirmed") {
    if (!action.notified) return <Text variant="small">{t("tell.notNeeded", { channel })}</Text>;
    return <Text variant="small">{t(ready ? "tell.readyDone" : "tell.dispatchedDone", { channel })}</Text>;
  }
  return (
    <View role="status" aria-live="polite">
      <Text variant={action.error_code ? "strong" : "small"}>
        {t(action.error_code ? "tell.waiting" : ready ? "tell.ready" : "tell.dispatched", { channel })}
      </Text>
    </View>
  );
}

/** How the last decision ended. */
function Result({ order, action }: { order: OrderSummary; action: ChannelAction }) {
  const channel = nameOf(order);
  const { status, kind, notified, error_code: code } = action;
  if (status === "confirmed") {
    if (notified) return <Text variant="small">{t("answer.told", { channel })}</Text>;
    if (kind !== "accept") return null;
    return <Text>{t("answer.notNeeded", { channel })}</Text>;
  }
  // Somebody already went on without the channel.
  if (status === "failed" && kind !== "cancel" && order.status.code !== "CREATED") return null;
  const titles = {
    failed: "answer.failed",
    refused: kind === "cancel" ? "answer.cancelRefused" : "answer.refused",
    obsolete: "answer.obsolete",
  } as const;
  if (status === "pending" || status === "sending") return null;
  return (
    <Notice tone={status === "obsolete" ? "warning" : "danger"} title={t(titles[status], { channel })}>
      <Text>{failureText(code)}</Text>
      {action.can_retry && <Retry order={order} action={action} />}
    </Notice>
  );
}

/** In the row of the list: only what is urgent, and accepting. */
export function RowAnswer({ order }: { order: OrderSummary }) {
  const [accepting, setAccepting] = useState(false);
  const action = order.channel_action;
  const failed = action?.status === "failed" && order.status.code === "CREATED";
  const sending = isDeciding(order);
  if (!sending && !failed && !order.can_answer && !order.respond_by && !accepting) return null;
  return (
    <View style={styles.row}>
      {sending ? <Sending order={order} /> : <ResponseTimer order={order} />}
      {failed && (
        <Text variant="strong" style={{ color: colors.failed }}>
          {t("answer.failed", { channel: nameOf(order) })}
        </Text>
      )}
      {order.can_answer && (
        <Button
          label={t("accept.open")}
          accessibilityLabel={t("accept.openOf", { reference: order.reference })}
          needsConnection
          onPress={() => setAccepting(true)}
        />
      )}
      {accepting && <AcceptOrder order={order} onClose={() => setAccepting(false)} />}
    </View>
  );
}

/** In the detail: everything about answering, before the rest of the changes. */
export function ChannelAnswer({ order }: { order: OrderSummary }) {
  const [deciding, setDeciding] = useState<"accept" | "reject" | null>(null);
  const action = order.channel_action;
  const sending = isDeciding(order);
  const close = () => setDeciding(null);
  const author = sending && action ? action.author : null;
  return (
    <>
      {!sending && <ResponseTimer order={order} />}
      {sending && <Sending order={order} />}
      {author && action && (
        <Text variant="small">
          {t(`answer.by.${action.kind as "accept" | "reject" | "cancel"}`, { author })}
        </Text>
      )}
      {!sending && action && (isTold(action) ? <Told order={order} action={action} /> : <Result order={order} action={action} />)}
      {order.can_answer && (
        <View role="group" aria-label={t("answer.label")} style={styles.line}>
          <Button label={t("accept.open")} needsConnection onPress={() => setDeciding("accept")} />
          <Button
            variant="secondary"
            label={t("reject.open")}
            needsConnection
            onPress={() => setDeciding("reject")}
          />
        </View>
      )}
      {deciding === "accept" && <AcceptOrder order={order} onClose={close} />}
      {deciding === "reject" && <RejectOrder order={order} onClose={close} />}
    </>
  );
}

const styles = StyleSheet.create({
  line: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 12 },
  row: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
    paddingHorizontal: 14,
    paddingBottom: 12,
  },
});
