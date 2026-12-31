import type { Href } from "expo-router";
import { channelName } from "@/components/status";
import { hasMessage, t } from "@/i18n";
import type { components } from "./api/schema";
import { failureText } from "./channel-actions";
import { NO_FILTER, ordersHref } from "./orders";

export type Notice = components["schemas"]["Notice"];
export type NoticePage = components["schemas"]["NoticePage"];
export type NoticesRead = components["schemas"]["NoticesRead"];

const channelOf = ({ channel }: Notice) => (channel ? channelName(channel) : t("orders.theChannel"));

export function noticeTitle(notice: Notice): string {
  return t(`notice.${notice.type}`, {
    order: notice.order_reference ?? "",
    channel: channelOf(notice),
  });
}

/** What to do about a failure. A notice of an order says everything in its title. */
export function noticeHelp(notice: Notice): string | null {
  if (notice.type === "order.expiring") return t("notice.expiringHelp");
  if (notice.type === "order.modified") return t("notice.modifiedHelp");
  if (notice.type === "channel.credentials_rejected") {
    return t("notice.credentialsHelp", { channel: channelOf(notice) });
  }
  if (notice.type === "channel.action_failed") {
    return `${failureText(notice.reason)} ${t("notice.actionHelp")}`;
  }
  if (notice.type !== "ingestion.failed") return null;
  const key = `reason.${notice.reason}`;
  const count = notice.count ?? 1;
  return [
    count > 1 ? t("notice.count", { count }) : "",
    hasMessage(key) ? t(key) : "",
    t("notice.failedHelp", { channel: channelOf(notice) }),
  ].filter(Boolean).join(" ");
}

export const noticeHref = (tenant: string, { order_id: id }: Notice): Href | null =>
  id ? ordersHref(tenant, NO_FILTER, id) : null;

/** The list is from the newest to the oldest, so `up_to` covers what follows it. */
export function applyRead(items: Notice[], which: NoticesRead): Notice[] {
  const start = "up_to" in which ? items.findIndex(({ id }) => id === which.up_to) : -1;
  return items.map((notice, index) => {
    const read = "ids" in which ? which.ids.includes(notice.id) : start >= 0 && index >= start;
    return read ? { ...notice, read: true } : notice;
  });
}

/**
 * The first page that was just refreshed, followed by what was already loaded. If so many
 * arrived that nothing joins them, it starts again: otherwise the ones in the middle would
 * be missing without anybody knowing.
 */
export function mergeNotices(loaded: Notice[], page: NoticePage): { items: Notice[]; joined: boolean } {
  const ids = new Set(page.items.map(({ id }) => id));
  const older = loaded.filter(({ id }) => !ids.has(id));
  const joined = !page.next_cursor || older.length < loaded.length;
  return { items: joined ? [...page.items, ...older] : page.items, joined };
}
