import { Link, useRouter } from "expo-router";
import { useState } from "react";
import { ActivityIndicator, StyleSheet, View } from "react-native";
import { Button } from "@/components/button";
import { Choice } from "@/components/choice";
import type { Sign } from "@/components/icon";
import { ErrorNotice } from "@/components/notice";
import { Chip } from "@/components/status";
import { Text } from "@/components/text";
import { colors, radius } from "@/components/theme";
import { hasMessage, t } from "@/i18n";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import {
  type Delivery, DELIVERY_FILTERS, type DeliveryFilter, type DeliveryStatus, reasonText, senderChannel,
} from "@/lib/channels";
import { formatDate } from "@/lib/format";
import { NO_FILTER, ordersHref } from "@/lib/orders";
import { deliveriesHref } from "@/lib/routes";

const PAGE = 50;
/** As many as the API gives at once. An older one is found from its order. */
const MOST = 200;

const SIGNS: Record<DeliveryStatus, { color: string; sign: Sign }> = {
  pending: { color: colors.preparation, sign: "progress" },
  sent: { color: colors.transit, sign: "arrow" },
  delivered: { color: colors.delivered, sign: "check" },
  failed: { color: colors.failed, sign: "alert" },
  expired: { color: colors.failed, sign: "cross" },
  suspended: { color: colors.failed, sign: "cross" },
  unavailable: { color: colors.failed, sign: "cross" },
  disabled: { color: colors.neutral600, sign: "dot" },
};

function DeliveryCard({ delivery }: { delivery: Delivery }) {
  const tenant = useTenant();
  const { order_id: order, status } = delivery;
  const type = `deliveryEvent.${delivery.event_type}`;
  const reason = reasonText(delivery.reason);
  return (
    <View role="listitem" style={styles.card}>
      {order && delivery.order_reference && (
        <Link href={ordersHref(tenant, NO_FILTER, order)} style={styles.link}>
          <Text variant="strong" style={{ color: colors.primary }}>
            {t("order.title", { reference: delivery.order_reference })}
          </Text>
        </Link>
      )}
      <Text>
        {hasMessage(type) ? t(type) : t("deliveryEvent.other")}
        {delivery.channel !== "none" && ` · ${senderChannel(delivery.channel)}`}
        {delivery.destination_masked && ` ${t("deliveries.to", { destination: delivery.destination_masked })}`}
      </Text>
      <Chip {...SIGNS[status]} label={t(`deliveryStatus.${status}`)} />
      {reason && <Text>{reason}</Text>}
      <Text variant="small">{formatDate(delivery.occurred_at)}</Text>
    </View>
  );
}

/** What was sent to the buyers, or only about one order. */
export function Deliveries({ order }: { order?: string }) {
  const tenant = useTenant();
  const router = useRouter();
  const [filter, setFilter] = useState<DeliveryFilter>("all");
  const [limit, setLimit] = useState(PAGE);
  const { data, error, mutate } = useResource(
    "/deliveries",
    { query: { order_id: order, status: [...DELIVERY_FILTERS[filter]], limit } },
    { live: true },
  );
  const reference = data?.items[0]?.order_reference;

  return (
    <>
      <Text variant="heading">{t("deliveries.title")}</Text>
      {order && (
        <View style={styles.order}>
          <Text style={styles.grow}>
            {reference ? t("deliveries.ofOrder", { reference }) : t("deliveries.ofOne")}
          </Text>
          <Button
            variant="secondary"
            label={t("deliveries.ofAll")}
            onPress={() => router.replace(deliveriesHref(tenant))}
          />
        </View>
      )}
      <View role="radiogroup" aria-label={t("deliveries.filter")}>
        {(Object.keys(DELIVERY_FILTERS) as DeliveryFilter[]).map((one) => (
          <Choice
            key={one}
            single
            label={t(`deliveries.${one}`)}
            selected={filter === one}
            onPress={() => {
              setFilter(one);
              setLimit(PAGE);
            }}
          />
        ))}
      </View>
      {error && <ErrorNotice title={t("deliveries.failed")} error={error} onRetry={() => void mutate()} />}
      {!data && !error && <ActivityIndicator color={colors.primary} aria-label={t("common.loading")} />}
      {data?.items.length === 0 && (
        <Text>{t(filter === "all" ? "deliveries.none" : "deliveries.noneOf")}</Text>
      )}
      {data && data.items.length > 0 && (
        <View role="list" aria-label={t("deliveries.title")} style={styles.list}>
          {data.items.map((delivery) => (
            <DeliveryCard key={delivery.id} delivery={delivery} />
          ))}
        </View>
      )}
      {data?.next_cursor &&
        (limit < MOST ? (
          <Button variant="secondary" label={t("deliveries.more")} onPress={() => setLimit(limit + PAGE)} />
        ) : (
          <Text>{t("deliveries.most", { count: MOST })}</Text>
        ))}
    </>
  );
}

const styles = StyleSheet.create({
  order: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 12 },
  grow: { flexGrow: 1 },
  list: { gap: 12 },
  card: {
    padding: 14,
    gap: 6,
    borderWidth: 1,
    borderRadius: radius,
    borderColor: colors.neutral200,
    backgroundColor: colors.white,
  },
  link: { alignSelf: "flex-start", paddingVertical: 6 },
});
