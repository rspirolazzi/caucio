import { t } from "@/i18n";

const LOCALE = "es-AR";

/** Some channels do not tell the currency, and one of them must not be made up. */
export function formatMoney(amount: string | null, currency: string | null): string {
  if (amount === null) return t("money.noAmount");
  const value = Number(amount);
  if (!currency) {
    const number = value.toLocaleString(LOCALE, { minimumFractionDigits: 2 });
    return t("money.noCurrency", { amount: number });
  }
  try {
    return new Intl.NumberFormat(LOCALE, { style: "currency", currency }).format(value);
  } catch {
    // Not a code that this device knows.
    return `${currency} ${value.toLocaleString(LOCALE, { minimumFractionDigits: 2 })}`;
  }
}

export const formatTime = (date: Date) =>
  date.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

/** In the time of the device. Today, only the time. */
export function formatDate(iso: string, { full = false } = {}): string {
  const date = new Date(iso);
  const now = new Date();
  const time = formatTime(date);
  if (!full && date.toDateString() === now.toDateString()) return time;
  const day = date.toLocaleDateString(LOCALE, {
    day: "numeric",
    month: "short",
    ...(date.getFullYear() !== now.getFullYear() && { year: "numeric" }),
  });
  return `${day}, ${time}`;
}

type Data = Record<string, unknown>;
const isText = (value: unknown): value is string | number =>
  typeof value === "number" || (typeof value === "string" && value.trim() !== "");

function describe(value: unknown): string {
  if (typeof value === "boolean") return t(value ? "common.yes" : "common.no");
  if (Array.isArray(value)) return value.map(describe).filter(Boolean).join(", ");
  if (typeof value === "object" && value !== null) return describeAll(value as Data).join(", ");
  return isText(value) ? String(value) : "";
}

/** What a channel sent without a fixed form, such as the options of a product. */
export function describeAll(data: Data | null): string[] {
  return Object.entries(data ?? {})
    .map(([name, value]) => [name.replaceAll("_", " "), describe(value)])
    .filter(([, text]) => text)
    .map((pair) => pair.join(": "));
}

export function describeAddress(address: Data | null): string[] {
  const { line1, line2, postal_code, city, region, country, ...others } = address ?? {};
  const town = [postal_code, city].filter(isText).join(" ");
  return [...[line1, line2, town, region, country].filter(isText).map(String), ...describeAll(others)];
}
