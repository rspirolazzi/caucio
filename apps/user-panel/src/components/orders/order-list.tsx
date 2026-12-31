import { useRouter } from "expo-router";
import { useRef, useState } from "react";
import { type FlatList, StyleSheet, View } from "react-native";
import { Button } from "@/components/button";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { ResourceList } from "@/components/resource-list";
import { Text } from "@/components/text";
import { t } from "@/i18n";
import { isUnreachable } from "@/lib/api/connection";
import { useTenant } from "@/lib/api/provider";
import { expiringFirst } from "@/lib/channel-actions";
import {
  countFilters,
  NO_FILTER,
  type OrderFilter,
  type OrderSummary,
  ordersHref,
  toQuery,
  writeFilter,
} from "@/lib/orders";
import { useSearch } from "@/lib/use-search";
import { OrderFilters } from "./order-filters";
import { OrderRow } from "./order-row";
import { useOrders } from "./use-orders";

type OrderListProps = {
  filter: OrderFilter;
  /** The order that is open, if any. */
  openId?: string;
  /** False while another screen covers it. */
  visible: boolean;
};

/** With its own `key` for each filter and search, so that it starts again with another one. */
function Orders({ filter, search, openId, visible }: OrderListProps & { search: string }) {
  const { items, error, loadMore, retry } = useOrders(toQuery(filter), search, visible);
  const tenant = useTenant();
  const list = useRef<FlatList<OrderSummary>>(null);
  // The first order when the person went down. The ones that arrive later wait for a touch.
  const [first, setFirst] = useState<OrderSummary | null>(null);
  const waiting = first
    ? (items ?? []).filter(({ created_at: at }) => at > first.created_at).length
    : 0;
  const filtered = countFilters(filter) > 0 || search !== "";

  return (
    <View style={styles.list}>
      <ResourceList
        listRef={list}
        label={t("orders.title")}
        items={items && expiringFirst(items.slice(waiting))}
        error={error}
        renderItem={(order) => (
          <OrderRow order={order} href={ordersHref(tenant, filter, order.id)} open={order.id === openId} />
        )}
        empty={t(filtered ? "orders.noMatches" : "orders.none")}
        failure={t("orders.failed")}
        onRetry={retry}
        onMore={loadMore}
        onScroll={(offset) => {
          if (offset <= 20) setFirst(null);
          else if (!first) setFirst(items?.[0] ?? null);
        }}
        // Without connection there is already a notice for every screen.
        footer={
          error && !isUnreachable(error) ? (
            <ErrorNotice title={t("orders.failed")} error={error} onRetry={retry} />
          ) : undefined
        }
      />
      <View role="status" aria-live="polite" style={styles.waiting} pointerEvents="box-none">
        {waiting > 0 && (
          <Button
            label={t(waiting === 1 ? "orders.oneNew" : "orders.new", { count: waiting })}
            onPress={() => {
              setFirst(null);
              list.current?.scrollToOffset({ offset: 0, animated: false });
            }}
          />
        )}
      </View>
    </View>
  );
}

export function OrderList({ filter, openId, visible }: OrderListProps) {
  const router = useRouter();
  const { text, setText, search } = useSearch();
  const [choosing, setChoosing] = useState(false);
  const count = countFilters(filter);

  function apply(changed: OrderFilter) {
    setChoosing(false);
    router.setParams(writeFilter(changed));
  }

  return (
    <>
      <View style={styles.header}>
        <Text variant="title">{t("orders.title")}</Text>
        <Field
          label={t("orders.search")}
          value={text}
          onChangeText={setText}
          inputMode="search"
          autoCapitalize="none"
          autoCorrect={false}
          maxLength={100}
        />
        <View style={styles.chips}>
          <Button
            variant="secondary"
            label={count ? t("orders.filtersCount", { count }) : t("orders.filters")}
            onPress={() => setChoosing(true)}
          />
          {count > 0 && (
            <Button
              variant="secondary"
              label={t("orders.clearFilters")}
              onPress={() => apply(NO_FILTER)}
            />
          )}
        </View>
      </View>
      <Orders
        key={JSON.stringify([writeFilter(filter), search])}
        filter={filter}
        search={search}
        openId={openId}
        visible={visible}
      />
      {choosing && (
        <OrderFilters filter={filter} onApply={apply} onClose={() => setChoosing(false)} />
      )}
    </>
  );
}

const styles = StyleSheet.create({
  header: { padding: 16, gap: 12 },
  list: { flex: 1 },
  chips: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 8 },
  waiting: { position: "absolute", top: 8, left: 0, right: 0, alignItems: "center" },
});
