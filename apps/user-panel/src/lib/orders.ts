import type { Href } from "expo-router";
import type { components, paths } from "./api/schema";

export type OrderSummary = components["schemas"]["OrderSummary"];
export type OrderPage = components["schemas"]["OrderPage"];
export type OrderDetail = components["schemas"]["OrderDetail"];
export type OrderQuery = NonNullable<paths["/orders"]["get"]["parameters"]["query"]>;

export const PERIODS = ["today", "yesterday", "week"] as const;
export type Period = (typeof PERIODS)[number];

/** What the address says after `/orders`, so that a reload or a link keeps it. */
export type OrderFilter = {
  status: string[];
  channel: string[];
  period: Period | null;
  /** Days of the device, as `2026-05-10`. Both are included. */
  from: string | null;
  to: string | null;
};

export const NO_FILTER: OrderFilter = {
  status: [], channel: [], period: null, from: null, to: null,
};

type Params = Record<string, string | string[] | undefined>;

const pad = (value: number) => String(value).padStart(2, "0");
export const isoDay = (date: Date) =>
  `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;

/** The start of a day in the time of the device, some days later. Null if it does not exist. */
function startOf(day: string, later = 0): Date | null {
  const parts = /^(\d{4})-(\d\d)-(\d\d)$/.exec(day);
  if (!parts) return null;
  const [year = 0, month = 0, date = 0] = parts.slice(1).map(Number);
  if (isoDay(new Date(year, month - 1, date)) !== day) return null;
  return new Date(year, month - 1, date + later);
}

/** Anybody can write the address: what is not valid is left out. */
export function readFilter(params: Params): OrderFilter {
  const text = (name: string) => {
    const value = params[name];
    return (Array.isArray(value) ? value[0] : value) ?? "";
  };
  const codes = (name: string) =>
    [...new Set(text(name).split(","))].filter((code) => /^\w{1,64}$/.test(code)).slice(0, 20);
  const day = (name: string) => (startOf(text(name)) ? text(name) : null);
  const period = PERIODS.find((one) => one === text("period")) ?? null;
  return {
    status: codes("status"),
    channel: codes("channel"),
    period,
    from: period ? null : day("from"),
    to: period ? null : day("to"),
  };
}

/** `undefined` takes a parameter out of the address. */
export function writeFilter(filter: OrderFilter): Record<keyof OrderFilter, string | undefined> {
  return {
    status: filter.status.join(",") || undefined,
    channel: filter.channel.join(",") || undefined,
    period: filter.period ?? undefined,
    from: filter.from ?? undefined,
    to: filter.to ?? undefined,
  };
}

export function ordersHref(tenant: string, filter: OrderFilter, id?: string): Href {
  const query = Object.entries(writeFilter(filter))
    .flatMap(([name, value]) => (value ? [`${name}=${encodeURIComponent(value)}`] : []))
    .join("&");
  const path = `/${tenant}/orders${id ? `/${encodeURIComponent(id)}` : ""}`;
  return `${path}${query && `?${query}`}` as Href;
}

export const countFilters = ({ status, channel, period, from, to }: OrderFilter) =>
  status.length + channel.length + (period || from || to ? 1 : 0);

export function toQuery(filter: OrderFilter, now = new Date()): OrderQuery {
  const today = isoDay(now);
  const { from, to } = filter;
  const range = {
    today: [startOf(today), null],
    yesterday: [startOf(today, -1), startOf(today)],
    week: [startOf(today, -6), null],
    chosen: [from && startOf(from), to && startOf(to, 1)],
  }[filter.period ?? "chosen"];
  const [since, until] = range.map((date) => (date ? (date as Date).toISOString() : undefined));
  return {
    ...(filter.status.length && { status: filter.status }),
    ...(filter.channel.length && { channel: filter.channel }),
    ...(since && { from: since }),
    ...(until && { to: until }),
  };
}

/** `10/5/2026`, as people write it, to `2026-05-10`. */
export function parseDay(text: string): string | null {
  const parts = /^\s*(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\s*$/.exec(text);
  if (!parts) return null;
  const [, day = "", month = "", year] = parts;
  const iso = `${year}-${month.padStart(2, "0")}-${day.padStart(2, "0")}`;
  return startOf(iso) && iso;
}

export const showDay = (iso: string | null) => iso?.split("-").reverse().join("/") ?? "";

/**
 * The page that was just refreshed, followed by the older orders that were already loaded.
 * What is missing between its orders changed and no longer matches the filter.
 */
export function mergeOrders(loaded: OrderSummary[], page: OrderPage): OrderSummary[] {
  const last = page.items.at(-1);
  if (!last || !page.next_cursor) return page.items;
  const refreshed = new Set(page.items.map(({ id }) => id));
  const older = loaded.filter((order) => !refreshed.has(order.id) && order.created_at <= last.created_at);
  return [...page.items, ...older];
}
