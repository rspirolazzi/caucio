import { useState } from "react";
import { View } from "react-native";
import { Choice } from "@/components/choice";
import { DecisionDialog } from "@/components/decision-dialog";
import { channelName } from "@/components/status";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { reasonText } from "@/lib/channel-actions";
import type { OrderSummary } from "@/lib/orders";
import { DecisionLoading } from "./decision-loading";
import { useDecision } from "./use-decision";

type RejectOrderProps = {
  order: Pick<OrderSummary, "id" | "reference" | "channel">;
  /** `cancel` is the same for an order that was already accepted. */
  kind?: "reject" | "cancel";
  onClose: () => void;
};

export function RejectOrder({ order: { id, reference, channel: code }, kind = "reject", onClose }: RejectOrderProps) {
  const { order, error, refresh, decide } = useDecision(id);
  const [reason, setReason] = useState<string | null>(null);
  const [items, setItems] = useState<string[]>([]);
  const [missing, setMissing] = useState<"reason" | "items" | null>(null);
  const channel = code ? channelName(code) : t("orders.theChannel");
  const cancelling = kind === "cancel";
  const title = t(cancelling ? "actions.cancelTitle" : "reject.title", { reference });
  const reasons = order?.channel_options?.[kind]?.reasons;
  if (!order || !reasons) {
    return <DecisionLoading title={title} order={order} error={error} onRetry={refresh} onClose={onClose} />;
  }

  const needsItems = reasons.some((one) => one.code === reason && one.needs_items);
  const products = order.items.flatMap(({ id: item, title: name }) => (item ? [{ id: item, name }] : []));

  function submit() {
    const wrong = !reason ? "reason" : needsItems && !items.length ? "items" : null;
    setMissing(wrong);
    if (wrong || !reason) return false;
    return decide({ kind, reason, ...(needsItems && { item_ids: items }) }).then(onClose);
  }

  return (
    <DecisionDialog
      danger
      title={title}
      action={t(cancelling ? "actions.cancel" : "reject.action")}
      cancel={t("actions.keep")}
      failure={t(cancelling ? "actions.cancelFailed" : "reject.failed")}
      uncertain={t("answer.uncertain")}
      onSubmit={submit}
      onClose={onClose}
      onRefresh={refresh}
    >
      <Text variant="strong">{t("actions.noUndo")}</Text>
      {code === "rappi" && !cancelling && <Text>{t("reject.rappiMany")}</Text>}
      <View role="radiogroup" aria-label={t("reject.reason")}>
        <Text variant="heading">{t("reject.reason")}</Text>
        {reasons.map((one) => (
          <Choice
            key={one.code}
            single
            label={reasonText(one.code)}
            selected={reason === one.code}
            onPress={() => {
              setReason(one.code);
              setMissing(null);
            }}
          />
        ))}
      </View>
      {needsItems && (
        <View role="group" aria-label={t("reject.items")}>
          <Text variant="heading">{t("reject.items")}</Text>
          {products.map((product, index) => (
            // The same product can be twice in an order.
            <Choice
              key={`${index} ${product.id}`}
              label={product.name}
              selected={items.includes(product.id)}
              onPress={() => {
                setItems((chosen) =>
                  chosen.includes(product.id)
                    ? chosen.filter((other) => other !== product.id)
                    : [...chosen, product.id],
                );
                setMissing(null);
              }}
            />
          ))}
          <Text variant="strong">{t("reject.itemsOff", { channel })}</Text>
        </View>
      )}
      {missing && (
        <View role="alert">
          <Text style={{ color: colors.failed }}>
            {t(missing === "reason" ? "reject.missingReason" : "reject.missingItems")}
          </Text>
        </View>
      )}
    </DecisionDialog>
  );
}
