import type { Href } from "expo-router";
import type { components } from "./api/schema";
import { t } from "@/i18n";
import { ordersHref, NO_FILTER } from "./orders";

export type Customer = components["schemas"]["Customer"];

export const customersHref = (tenant: string, id?: string) =>
  `/${tenant}/customers${id ? `/${encodeURIComponent(id)}` : ""}` as Href;

/** An order that is opened from a customer, to be able to go back to it. */
export const orderOfCustomerHref = (tenant: string, order: string, customer: string) =>
  `${ordersHref(tenant, NO_FILTER, order) as string}?customer=${encodeURIComponent(customer)}` as Href;

export const customerName = ({ name }: Customer) => name ?? t("customers.noName");

export const countOrders = ({ order_count: count }: Customer) =>
  t(count === 1 ? "customers.oneOrder" : "customers.orders", { count });

/**
 * The first page, which is refreshed, and the older ones. A customer who buys again goes up, so
 * the same one can be in two pages.
 */
export function mergeCustomers(page: Customer[], loaded: Customer[]): Customer[] {
  const known = new Set(page.map(({ id }) => id));
  return [...page, ...loaded.filter(({ id }) => !known.has(id))].sort(
    (one, other) => Date.parse(other.last_order_at) - Date.parse(one.last_order_at),
  );
}
