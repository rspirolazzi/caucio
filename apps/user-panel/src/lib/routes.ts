import type { Href } from "expo-router";
import { createContext } from "react";

/** What somebody wanted to see before entering. */
export const AfterLoginContext = createContext<Href | null>(null);

/** As the platform writes the slugs. */
export const isTenant = (value: string) => /^[a-z0-9]+(-[a-z0-9]+)*$/.test(value) && value.length <= 63;

/** From this width the navigation goes at the side, and an order opens next to the list. */
export const WIDE = 900;

/** Where somebody lands after entering. */
export const homeOf = (tenant: string) => `/${tenant}/orders` as Href;
export const passwordOf = (tenant: string) => `/${tenant}/password` as Href;

export const loginOf = (tenant: string, next?: string) =>
  `/${tenant}/login${next ? `?next=${encodeURIComponent(next)}` : ""}` as Href;

/** `next` comes in the address, so it can only lead to another screen of the same merchant. */
export function destinationOf(tenant: string, next: string | undefined): Href {
  const valid = next?.startsWith(`/${tenant}/`) && !/[\\\s]|\/\/|\/login\b/.test(next);
  return valid ? (next as Href) : homeOf(tenant);
}

/** What was sent to the buyers, or only about one order. */
export const deliveriesHref = (tenant: string, order?: string) =>
  `/${tenant}/settings/channels${order ? `?order=${encodeURIComponent(order)}` : ""}` as Href;
