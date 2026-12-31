import { hasMessage, t } from "@/i18n";
import type { components } from "./api/schema";
import type { OrderDetail, OrderSummary } from "./orders";

export type ChannelAction = NonNullable<OrderSummary["channel_action"]>;
export type ChannelDecision = components["schemas"]["ChannelDecision"];
export type Reasons = components["schemas"]["ChannelReasons"]["reasons"];

const isOnItsWay = ({ status }: ChannelAction) => status === "pending" || status === "sending";

/** What the channel is told after the order already changed. */
export const isTold = ({ kind }: ChannelAction): boolean => kind === "ready" || kind === "dispatched";

/** Until the channel answers, nobody can change the order. */
export const isDeciding = ({ channel_action: action }: OrderSummary) =>
  Boolean(action && !isTold(action) && isOnItsWay(action));

/** An answer is about to arrive. After a failure, a notice can take many minutes. */
export const isSending = ({ channel_action: action }: OrderSummary) =>
  Boolean(action && isOnItsWay(action) && (!isTold(action) || !action.error_code));

/** What is left to answer, in milliseconds. Null if nobody is waiting for an answer. */
export function timeLeft({ respond_by }: OrderSummary, now = Date.now()): number | null {
  return respond_by === null ? null : Math.max(0, Date.parse(respond_by) - now);
}

/** With a third of the time or less, as the notice that sounds. */
export function isUrgent(order: OrderSummary, left: number): boolean {
  return left * 3 <= Date.parse(order.respond_by ?? "") - Date.parse(order.created_at);
}

/** `2:10` */
export function formatLeft(left: number): string {
  const seconds = Math.ceil(left / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

/** The ones that expire go first, from the one with the least time. The others keep their place. */
export function expiringFirst(orders: OrderSummary[], now = Date.now()): OrderSummary[] {
  const expires = (order: OrderSummary) => Boolean(timeLeft(order, now));
  const first = orders
    .filter(expires)
    .sort((one, other) => Date.parse(one.respond_by ?? "") - Date.parse(other.respond_by ?? ""));
  return first.length ? [...first, ...orders.filter((order) => !expires(order))] : orders;
}

/** Fewer touches in a long range, and every minute in a short one. */
export function stepMinutes(now: number, direction: 1 | -1, { min, max }: { min: number; max: number }): number {
  const step = max - min > 15 ? 5 : 1;
  return Math.min(max, Math.max(min, now + step * direction));
}

export function reasonText(code: string): string {
  const key = `rejection.${code}`;
  return hasMessage(key) ? t(key) : code;
}

/** Who cancelled it and why, in the words of the channel. Null if it did not say. */
export function cancellationText(
  { cancelled_by: by, cancel_reason: reason }: NonNullable<OrderDetail["fulfilment"]>,
  channel: string,
): { who: string; why: string | null } | null {
  if (!by && !reason) return null;
  const why = `cancellation.${reason}`;
  const who = `cancellation.by.${by}`;
  return {
    who: hasMessage(who) ? t(who) : t("cancellation.byChannel", { channel }),
    why: !reason ? null : hasMessage(why) ? t(why) : t("told.reason", { reason: reasonText(reason) }),
  };
}

export function failureText(code: string | null): string {
  const key = `error.${code}`;
  return hasMessage(key) ? t(key) : t("error.CHANNEL_UNAVAILABLE");
}
