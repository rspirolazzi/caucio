import { Link, useRouter } from "expo-router";
import type { ReactNode } from "react";
import { ActivityIndicator, Platform, ScrollView, StyleSheet, View } from "react-native";
import { canSee } from "@/components/access/sections";
import { Button } from "@/components/button";
import { ErrorNotice, Notice } from "@/components/notice";
import { useTitle } from "@/components/screen";
import { ChannelChip, channelName, OrderStatus } from "@/components/status";
import { Text } from "@/components/text";
import { colors, radius } from "@/components/theme";
import { t } from "@/i18n";
import { useTenant } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import { cancellationText, isSending, reasonText } from "@/lib/channel-actions";
import { customersHref } from "@/lib/customers";
import { describeAddress, describeAll, formatDate, formatMoney } from "@/lib/format";
import { useMe } from "@/lib/me";
import { type OrderDetail as Order, type OrderFilter, ordersHref } from "@/lib/orders";
import { ChannelAnswer } from "./channel-answer";
import { OrderActions } from "./order-actions";
import { TrackingLink } from "./tracking-link";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <View style={styles.section}>
      <Text variant="heading">{title}</Text>
      {children}
    </View>
  );
}

/** What the channel says, when it is not the same as here. */
function ChannelNotice({ order }: { order: Order }) {
  const channel = order.channel ? channelName(order.channel) : t("orders.theChannel");
  if (order.status_unknown) {
    return (
      <Notice tone="warning" title={t("order.unknownTitle", { channel })}>
        <Text>{t("order.unknownText", { channel, status: order.raw_status ?? "" })}</Text>
      </Notice>
    );
  }
  if (!order.channel_status || order.channel_status.code === order.status.code) return null;
  const status = order.channel_status.label;
  return (
    <Notice
      tone={order.needs_review ? "warning" : "info"}
      title={t("order.differentTitle", { channel, status })}
    >
      <Text>{t(order.needs_review ? "order.differentReview" : "order.differentText", { channel })}</Text>
    </Notice>
  );
}

/** Who cancelled it and why. A person of the merchant, or somebody in the channel. */
function Cancellation({ order }: { order: Order }) {
  const entry = order.history.findLast(({ to }) => to.code === "CANCELLED");
  if (order.status.code !== "CANCELLED" || !entry) return null;
  const channel = order.channel ? channelName(order.channel) : t("orders.theChannel");
  const action = order.channel_action;
  const reason = action && ["reject", "cancel"].includes(action.kind) ? action.reason : null;
  const said = entry.author
    ? {
        who: t("cancellation.byPerson", { author: entry.author }),
        why: reason && t("told.reason", { reason: reasonText(reason) }),
      }
    : cancellationText(order.fulfilment ?? {}, channel);
  if (!said) return null;
  return (
    <Notice tone="info" title={said.who}>
      {said.why && <Text>{said.why}</Text>}
    </Notice>
  );
}

/** What the kitchen needs before the products. Nothing, if the channel did not tell any of it. */
function Delivery({ order }: { order: Order }) {
  const { pickup_code, delivery_by, comments, collect_amount } = order.fulfilment ?? {};
  const collects = collect_amount !== undefined && collect_amount > 0;
  if (!order.scheduled_for && !pickup_code && !delivery_by && !comments && !collects) return null;
  const channel = order.channel ? channelName(order.channel) : t("orders.theChannel");
  return (
    <Section title={t("order.delivery")}>
      {order.scheduled_for && (
        <Text variant="strong">
          {t("orders.scheduled", { date: formatDate(order.scheduled_for, { full: true }) })}
        </Text>
      )}
      {pickup_code && (
        <View>
          <Text variant="small">{t("order.pickupCode")}</Text>
          <Text variant="title" selectable style={styles.code}>
            {pickup_code}
          </Text>
        </View>
      )}
      {delivery_by && <Text>{t(`order.deliveryBy.${delivery_by}`, { channel })}</Text>}
      {collects && (
        <View style={styles.collect}>
          <Text variant="strong">
            {t("order.collect", { amount: formatMoney(String(collect_amount), order.currency) })}
          </Text>
        </View>
      )}
      {comments && <Text>{t("order.comments", { text: comments })}</Text>}
    </Section>
  );
}

function Products({ order }: { order: Order }) {
  if (!order.items.length) return <Text>{t("order.noItems")}</Text>;
  return (
    <View role="list">
      {order.items.map((item, index) => (
        // Two equal products can be in the same order.
        <View role="listitem" key={`${index} ${item.title}`} style={styles.item}>
          <Text variant="strong">{t("order.quantity", { count: item.quantity })}</Text>
          <View style={styles.grow}>
            <Text>{item.title}</Text>
            {describeAll(item.options).map((option) => (
              <Text key={option} variant="strong" style={styles.option}>
                {option}
              </Text>
            ))}
          </View>
          <Text>
            {item.unit_price === null
              ? t("order.noPrice")
              : formatMoney(item.unit_price, order.currency)}
          </Text>
        </View>
      ))}
    </View>
  );
}

function Customer({ customer }: { customer: Order["customer"] }) {
  const tenant = useTenant();
  const lines = customer
    ? [customer.name, customer.phone, customer.email, ...describeAddress(customer.address)]
    : [];
  const known = lines.filter((line): line is string => Boolean(line));
  if (!known.length) return <Text>{t("order.noCustomer")}</Text>;
  return (
    <>
      {known.map((line, index) => (
        <Text key={`${index} ${line}`} selectable>
          {line}
        </Text>
      ))}
      {customer?.id && (
        <Link href={customersHref(tenant, customer.id)} style={styles.link}>
          <Text variant="strong" style={{ color: colors.primary }}>
            {t("order.sameCustomer")}
          </Text>
        </Link>
      )}
    </>
  );
}

function History({ history }: { history: Order["history"] }) {
  return (
    <View role="list">
      {history.map((entry, index) => {
        const source = entry.source === "panel" ? t("order.platform") : channelName(entry.source);
        return (
          <View role="listitem" key={`${index} ${entry.occurred_at}`} style={styles.entry}>
            <Text>
              <Text variant="strong">{entry.to.label}</Text>
              {` · ${formatDate(entry.occurred_at, { full: true })}`}
            </Text>
            <Text variant="small">{t("order.by", { author: entry.author ?? source })}</Text>
          </View>
        );
      })}
    </View>
  );
}

/** What was told to the channel, from the newest to the oldest, with who decided it. */
function ChannelHistory({ order }: { order: Order }) {
  const actions = [order.channel_action, ...order.channel_history].filter((action) => action !== null);
  if (!actions.length) return null;
  const channel = order.channel ? channelName(order.channel) : t("orders.theChannel");
  return (
    <Section title={t("told.title", { channel })}>
      <View role="list">
        {actions.map((action) => (
          <View role="listitem" key={action.id} style={styles.entry}>
            <Text>
              <Text variant="strong">{t(`told.${action.kind}`)}</Text>
              {` · ${t(action.status === "confirmed" && !action.notified ? "told.not_needed" : `told.${action.status}`)}`}
            </Text>
            {action.reason && <Text>{t("told.reason", { reason: reasonText(action.reason) })}</Text>}
            <Text variant="small">
              {formatDate(action.finished_at ?? action.created_at, { full: true })}
              {action.author && ` · ${t("order.by", { author: action.author })}`}
            </Text>
          </View>
        ))}
      </View>
    </Section>
  );
}

type OrderDetailProps = {
  id: string;
  /** Kept to go back to the same list. */
  filter: OrderFilter;
  /** The list is not next to it. */
  alone: boolean;
  /** The one whose orders the person was seeing. */
  customer?: string;
};

export function OrderDetail({ id, filter, alone, customer }: OrderDetailProps) {
  const tenant = useTenant();
  const router = useRouter();
  const me = useMe();
  const { data: order, error, mutate } = useResource("/orders/{order_id}", { path: { order_id: id } }, { live: true, hurry: isSending });
  useTitle(order ? t("order.title", { reference: order.reference }) : t("orders.title"));

  return (
    <ScrollView
      style={styles.scroll}
      contentContainerStyle={styles.content}
      // So that the arrow keys move it, even if there is nothing to press in it.
      tabIndex={Platform.OS === "web" ? 0 : undefined}
      role="region"
      aria-label={t("order.label")}
    >
      {(alone || customer) && (
        <View style={styles.back}>
          <Button
            variant="secondary"
            label={t(customer ? "order.backToCustomer" : "order.back")}
            onPress={() =>
              router.dismissTo(customer ? customersHref(tenant, customer) : ordersHref(tenant, filter))
            }
          />
        </View>
      )}
      {!order && error && (
        <ErrorNotice title={t("order.failed")} error={error} onRetry={() => void mutate()} />
      )}
      {!order && !error && (
        <View role="status" style={styles.loading}>
          <ActivityIndicator color={colors.primary} aria-hidden />
          <Text>{t("common.loading")}</Text>
        </View>
      )}
      {order && (
        <>
          <Text variant="title">{t("order.title", { reference: order.reference })}</Text>
          <View style={styles.chips}>
            <OrderStatus {...order.status} />
            {order.channel && <ChannelChip channel={order.channel} />}
          </View>
          <ChannelAnswer order={order} />
          <OrderActions
            order={order}
            onRefresh={(changed) => (changed ? mutate(changed, { revalidate: false }) : mutate())}
          />
          <Cancellation order={order} />
          <ChannelNotice order={order} />
          <Delivery order={order} />
          <Section title={t("order.items")}>
            <Products order={order} />
            <View style={styles.total}>
              <Text variant="strong">{t("order.total")}</Text>
              <Text variant="strong">{formatMoney(order.total, order.currency)}</Text>
            </View>
          </Section>
          <Section title={t("order.customer")}>
            <Customer customer={order.customer} />
          </Section>
          {canSee(me, "write") && (
            <Section title={t("tracking.title")}>
              <TrackingLink order={order} />
            </Section>
          )}
          <Section title={t("order.history")}>
            <Text variant="small">
              {t("order.received", { date: formatDate(order.created_at, { full: true }) })}
              {order.channel_created_at &&
                ` ${t("order.channelDate", { date: formatDate(order.channel_created_at, { full: true }) })}`}
            </Text>
            <History history={order.history} />
          </Section>
          <ChannelHistory order={order} />
        </>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  scroll: { flex: 1 },
  content: { width: "100%", maxWidth: 720, padding: 20, gap: 16 },
  back: { flexDirection: "row" },
  link: { alignSelf: "flex-start", paddingVertical: 10 },
  loading: { alignItems: "center", gap: 12, padding: 24 },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  section: {
    padding: 16,
    gap: 8,
    borderWidth: 1,
    borderColor: colors.neutral200,
    borderRadius: radius,
    backgroundColor: colors.white,
  },
  code: { fontSize: 36, lineHeight: 44 },
  collect: {
    padding: 12,
    borderLeftWidth: 4,
    borderLeftColor: colors.primary,
    backgroundColor: colors.neutral100,
  },
  item: {
    flexDirection: "row",
    gap: 12,
    paddingVertical: 10,
    borderBottomWidth: 1,
    borderBottomColor: colors.neutral200,
  },
  grow: { flex: 1 },
  option: { fontSize: 14, lineHeight: 20 },
  total: { flexDirection: "row", justifyContent: "space-between" },
  entry: { paddingVertical: 6 },
});
