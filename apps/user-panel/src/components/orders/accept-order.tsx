import { useState } from "react";
import { StyleSheet, View } from "react-native";
import { Button } from "@/components/button";
import { DecisionDialog } from "@/components/decision-dialog";
import { channelName } from "@/components/status";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { stepMinutes } from "@/lib/channel-actions";
import type { OrderSummary } from "@/lib/orders";
import { DecisionLoading } from "./decision-loading";
import { useDecision } from "./use-decision";

type AcceptOrderProps = { order: Pick<OrderSummary, "id" | "reference" | "channel">; onClose: () => void };

/** The suggested time is already chosen, so that accepting is only one more touch. */
export function AcceptOrder({ order: { id, reference, channel: code }, onClose }: AcceptOrderProps) {
  const { order, error, refresh, decide } = useDecision(id);
  const [chosen, setChosen] = useState<number | null>(null);
  const channel = code ? channelName(code) : t("orders.theChannel");
  const title = t("accept.title", { reference });
  const options = order?.channel_options?.accept;
  if (!options) {
    return <DecisionLoading title={title} order={order} error={error} onRetry={refresh} onClose={onClose} />;
  }

  const { minutes: range } = options;
  const minutes = chosen ?? range?.suggested;
  return (
    <DecisionDialog
      title={title}
      action={t("accept.action")}
      cancel={t("actions.keep")}
      failure={t("accept.failed")}
      uncertain={t("answer.uncertain")}
      onSubmit={() => decide({ kind: "accept", ...(range && { minutes }) }).then(onClose)}
      onClose={onClose}
      onRefresh={refresh}
    >
      {range && minutes !== undefined ? (
        <>
          <Text>{t("accept.question")}</Text>
          <View role="group" aria-label={t("accept.time")} style={styles.time}>
            <Button
              variant="secondary"
              label="−"
              accessibilityLabel={t("accept.less")}
              disabled={minutes <= range.min}
              onPress={() => setChosen(stepMinutes(minutes, -1, range))}
            />
            <View role="status" aria-live="polite" style={styles.value}>
              <Text variant="title">{t("accept.minutes", { minutes })}</Text>
            </View>
            <Button
              variant="secondary"
              label="+"
              accessibilityLabel={t("accept.more")}
              disabled={minutes >= range.max}
              onPress={() => setChosen(stepMinutes(minutes, 1, range))}
            />
          </View>
        </>
      ) : (
        <Text>{t("accept.noTime", { channel })}</Text>
      )}
    </DecisionDialog>
  );
}

const styles = StyleSheet.create({
  time: { flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 16 },
  value: { minWidth: 120, alignItems: "center" },
});
