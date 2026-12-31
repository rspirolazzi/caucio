import { type Href, Link } from "expo-router";
import { Pressable, StyleSheet, View } from "react-native";
import { Icon } from "@/components/icon";
import { ChannelChip, OrderStatus } from "@/components/status";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { formatDate, formatMoney } from "@/lib/format";
import type { OrderSummary } from "@/lib/orders";
import { RowAnswer } from "./channel-answer";

export function OrderRow({ order, href, open = false }: { order: OrderSummary; href: Href; open?: boolean }) {
  return (
    // The button cannot be inside of the link.
    <View style={open ? styles.openRow : styles.row}>
      <Link href={href} aria-current={open ? "true" : undefined} asChild>
        <Pressable style={styles.link}>
          <View style={styles.line}>
            <Text variant="strong" style={styles.grow}>
              {order.reference}
            </Text>
            <Text variant="small">{formatDate(order.created_at)}</Text>
          </View>
          <View style={styles.line}>
            <Text style={styles.grow} numberOfLines={1}>
              {order.customer_name ?? t("orders.noCustomer")}
            </Text>
            <Text>{formatMoney(order.total, order.currency)}</Text>
          </View>
          {order.scheduled_for && (
            <Text variant="strong">
              {t("orders.scheduled", { date: formatDate(order.scheduled_for) })}
            </Text>
          )}
          <View style={styles.chips}>
            <OrderStatus {...order.status} />
            {order.channel && <ChannelChip channel={order.channel} />}
            {order.needs_review && (
              <View style={styles.review}>
                <Icon sign="alert" color={colors.failed} size={14} />
                <Text variant="small" style={{ color: colors.failed }}>
                  {t("orders.review")}
                </Text>
              </View>
            )}
          </View>
        </Pressable>
      </Link>
      <RowAnswer order={order} />
    </View>
  );
}

const row = {
  borderBottomWidth: 1,
  borderBottomColor: colors.neutral200,
  borderLeftWidth: 4,
  borderLeftColor: colors.white,
  backgroundColor: colors.white,
} as const;
const styles = StyleSheet.create({
  row,
  openRow: { ...row, borderLeftColor: colors.primary, backgroundColor: colors.neutral100 },
  link: { padding: 14, gap: 6 },
  line: { flexDirection: "row", alignItems: "center", gap: 12 },
  grow: { flex: 1 },
  chips: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 8 },
  review: { flexDirection: "row", alignItems: "center", gap: 4 },
});
