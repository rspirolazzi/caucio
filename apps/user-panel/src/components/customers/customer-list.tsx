import { Link } from "expo-router";
import { useRef, useState } from "react";
import { Pressable, StyleSheet, View } from "react-native";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { ResourceList } from "@/components/resource-list";
import { ChannelChip } from "@/components/status";
import { Text } from "@/components/text";
import { colors } from "@/components/theme";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { isUnreachable } from "@/lib/api/connection";
import { ApiError } from "@/lib/api/errors";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import {
  countOrders, type Customer, customerName, customersHref, mergeCustomers,
} from "@/lib/customers";
import { formatDate } from "@/lib/format";
import { searchHeader, useSearch } from "@/lib/use-search";

const PAGE = 50;

function CustomerRow({ customer, open }: { customer: Customer; open: boolean }) {
  const contact = [customer.phone, customer.email].filter(Boolean).join(" · ");
  return (
    <Link
      href={customersHref(useTenant(), customer.id)}
      aria-current={open ? "true" : undefined}
      asChild
    >
      <Pressable style={open ? styles.openRow : styles.row}>
        <Text variant="strong">{customerName(customer)}</Text>
        <Text>{contact || t("customers.noContact")}</Text>
        <View style={styles.line}>
          {customer.channel && <ChannelChip channel={customer.channel} />}
          <Text variant="small">
            {`${countOrders(customer)} · ${t("customers.last", { date: formatDate(customer.last_order_at) })}`}
          </Text>
        </View>
      </Pressable>
    </Link>
  );
}

/** With its own `key` for each search, so that it starts again with another one. */
function Customers({ search, openId }: { search: string; openId?: string }) {
  const tenant = useTenant();
  const { data, error, mutate } = useResource("/customers", { ...searchHeader(search), query: { limit: PAGE } });
  const [loaded, setLoaded] = useState<Customer[]>([]);
  /** Where the oldest page ended. Undefined while there is only the first one. */
  const [end, setEnd] = useState<string | null>();
  const [olderError, setOlderError] = useState<ApiError>();
  const loading = useRef(false);
  const failure = error ?? olderError;

  async function loadMore() {
    const cursor = end === undefined ? data?.next_cursor : end;
    if (!data || !cursor || loading.current) return;
    loading.current = true;
    setOlderError(undefined);
    try {
      const older = await request(tenant, "get", "/customers", {
        ...searchHeader(search),
        query: { limit: PAGE, cursor },
      });
      // With the first page as it was, because a refresh can push some of it down.
      setLoaded((before) => mergeCustomers([...data.items, ...older.items], before));
      setEnd(older.next_cursor);
    } catch (problem) {
      if (!(problem instanceof ApiError)) throw problem;
      setOlderError(problem);
    } finally {
      loading.current = false;
    }
  }

  const retry = () => void (olderError ? loadMore() : mutate());
  return (
    <ResourceList
      label={t("customers.title")}
      items={data && mergeCustomers(data.items, loaded)}
      error={error}
      renderItem={(customer) => <CustomerRow customer={customer} open={customer.id === openId} />}
      empty={t(search ? "customers.noMatches" : "customers.none")}
      failure={t("customers.failed")}
      onRetry={retry}
      onMore={() => void loadMore()}
      // Without connection there is already a notice for every screen.
      footer={
        failure && !isUnreachable(failure) ? (
          <ErrorNotice title={t("customers.failed")} error={failure} onRetry={retry} />
        ) : undefined
      }
    />
  );
}

/** `openId` is the customer that is open, if any. */
export function CustomerList({ openId }: { openId?: string }) {
  const { text, setText, search } = useSearch();
  return (
    <>
      <View style={styles.header}>
        <Text variant="title">{t("customers.title")}</Text>
        <Field
          label={t("customers.search")}
          value={text}
          onChangeText={setText}
          inputMode="search"
          autoCapitalize="none"
          autoCorrect={false}
          maxLength={100}
        />
      </View>
      <View style={styles.list}>
        <Customers key={search} search={search} openId={openId} />
      </View>
    </>
  );
}

const row = {
  padding: 14,
  gap: 6,
  borderBottomWidth: 1,
  borderBottomColor: colors.neutral200,
  borderLeftWidth: 4,
  borderLeftColor: colors.white,
  backgroundColor: colors.white,
} as const;
const styles = StyleSheet.create({
  header: { padding: 16, gap: 12 },
  list: { flex: 1 },
  row,
  openRow: { ...row, borderLeftColor: colors.primary, backgroundColor: colors.neutral100 },
  line: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 8 },
});
