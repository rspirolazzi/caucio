import { useLocalSearchParams, useRouter } from "expo-router";
import { ActivityIndicator, Platform, ScrollView, StyleSheet, useWindowDimensions, View } from "react-native";
import { Button } from "@/components/button";
import { ErrorNotice } from "@/components/notice";
import { OrderRow } from "@/components/orders/order-row";
import { useTitle } from "@/components/screen";
import { ChannelChip } from "@/components/status";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import { countOrders, customerName, customersHref, orderOfCustomerHref } from "@/lib/customers";
import { WIDE } from "@/lib/routes";

function CustomerDetail({ id }: { id: string }) {
  const tenant = useTenant();
  const router = useRouter();
  const alone = useWindowDimensions().width < WIDE;
  const { data: customer, error, mutate } = useResource(
    "/customers/{customer_id}", { path: { customer_id: id } }, { live: true },
  );
  // Without the name, which would stay in the history of the browser.
  useTitle(t("customers.label"));

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.content}
      // So that the arrow keys move it, even if there is nothing to press in it.
      tabIndex={Platform.OS === "web" ? 0 : undefined}
      role="region"
      aria-label={t("customers.label")}
    >
      {alone && (
        <View style={styles.line}>
          <Button
            variant="secondary"
            label={t("customers.back")}
            onPress={() => router.dismissTo(customersHref(tenant))}
          />
        </View>
      )}
      {!customer && error && (
        <ErrorNotice title={t("customers.openFailed")} error={error} onRetry={() => void mutate()} />
      )}
      {!customer && !error && (
        <ActivityIndicator color={colors.primary} aria-label={t("common.loading")} />
      )}
      {customer && (
        <>
          <Text variant="title">{customerName(customer)}</Text>
          {customer.channel && (
            <View style={styles.line}>
              <ChannelChip channel={customer.channel} />
            </View>
          )}
          {customer.phone && <Text selectable>{customer.phone}</Text>}
          {customer.email && <Text selectable>{customer.email}</Text>}
          {!customer.phone && !customer.email && <Text>{t("customers.noContact")}</Text>}
          <Text variant="heading">{countOrders(customer)}</Text>
          <View role="list" aria-label={t("customers.theirOrders")} style={styles.orders}>
            {customer.orders.map((order) => (
              <View key={order.id} role="listitem">
                <OrderRow order={order} href={orderOfCustomerHref(tenant, order.id, id)} />
              </View>
            ))}
          </View>
          {customer.order_count > customer.orders.length && (
            <Text>{t("customers.onlyRecent", { count: customer.orders.length })}</Text>
          )}
        </>
      )}
    </ScrollView>
  );
}

export default function CustomerScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <CustomerDetail key={id} id={id} />;
}

const styles = StyleSheet.create({
  scroll: { flex: 1 },
  content: { width: "100%", maxWidth: 720, padding: 20, gap: 12 },
  line: { flexDirection: "row" },
  orders: { borderWidth: 1, borderBottomWidth: 0, borderColor: colors.neutral200 },
});
