import { randomUUID } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";
import type { components } from "../src/lib/api/schema";
import type { Merchant, Order, Person } from "./server";

type Notice = components["schemas"]["Notice"];
type ChannelAction = NonNullable<Order["channel_action"]>;

export { expect };

export function person(changes: Partial<Person> = {}): Person {
  const id = randomUUID();
  return {
    id,
    email: `persona-${id.slice(0, 8)}@comercio.test`,
    role: "admin",
    must_change_password: false,
    merchant_name: "Pizzería Demo",
    password: `clave-${id}`,
    ...changes,
  };
}

export function order(changes: Partial<Order> = {}): Order {
  const id = `order_${randomUUID().slice(0, 8)}`;
  const status = { code: "CREATED", label: "Creado" };
  const created_at = new Date().toISOString();
  return {
    id,
    reference: id.slice(6).toUpperCase(),
    channel: "rappi",
    status,
    customer_name: "Ana Pérez",
    total: "15500.00",
    currency: "ARS",
    created_at,
    needs_review: false,
    respond_by: null,
    scheduled_for: null,
    can_answer: false,
    channel_action: null,
    channel_options: null,
    channel_history: [],
    fulfilment: null,
    items: [{ id: null, title: "Pizza muzzarella", quantity: 2, unit_price: "7750.00", options: { sin: ["cebolla"] } }],
    customer: {
      id: null, name: "Ana Pérez", email: "ana@example.com", phone: "+5491155550000",
      address: { line1: "Calle Falsa 123", city: "Rosario" },
    },
    raw_status: "created",
    channel_status: status,
    status_unknown: false,
    channel_created_at: null,
    next_states: [],
    history: [{ from: null, to: status, author: null, source: "rappi", occurred_at: created_at }],
    ...changes,
  };
}

const reasons = (codes: Record<string, boolean>) => ({
  reasons: Object.entries(codes).map(([code, needs_items]) => ({ code, needs_items })),
});

/** A new order of a real Rappi, that waits for an answer. */
export function connected(changes: Partial<Order> = {}): Order {
  return order({
    respond_by: new Date(Date.now() + 4 * 60_000).toISOString(),
    can_answer: true,
    items: [
      { id: "p1", title: "Pizza muzzarella", quantity: 2, unit_price: "7000.00", options: null },
      { id: "p2", title: "Fainá", quantity: 1, unit_price: "1500.00", options: null },
    ],
    channel_options: {
      accept: { minutes: { suggested: 20, min: 10, max: 40 } },
      reject: reasons({ OTHER: false, ITEM_OUT_OF_STOCK: true, ORDER_TOTAL_INCORRECT: false }),
      cancel: null,
    },
    ...changes,
  });
}

export function pedidosya(changes: Partial<Order> = {}): Order {
  return connected({
    channel: "pedidosya",
    respond_by: null,
    channel_options: { accept: { minutes: null }, reject: reasons({ ITEM_UNAVAILABLE: false, CLOSED: false }), cancel: null },
    ...changes,
  });
}

export function channelAction(changes: Partial<ChannelAction> = {}): ChannelAction {
  return {
    id: randomUUID(), kind: "accept", status: "sending", notified: false, minutes: 20, reason: null,
    author: "otra@comercio.test", error_code: null, created_at: new Date().toISOString(),
    finished_at: null, can_retry: false, ...changes,
  };
}

export function notice(changes: Partial<Notice> = {}): Notice {
  return {
    id: randomUUID(),
    type: "order.created",
    order_id: null,
    order_reference: "R-1",
    channel: "rappi",
    reason: null,
    count: null,
    occurred_at: new Date().toISOString(),
    read: false,
    ...changes,
  };
}

export async function expectAccessible(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([]);
}

export async function fillLogin(page: Page, { email, password }: Person, slug?: string) {
  if (slug !== undefined) await page.getByLabel("Comercio").fill(slug);
  await page.getByLabel("Correo").fill(email);
  await page.getByLabel("Contraseña").fill(password);
  await page.getByRole("button", { name: "Ingresar" }).click();
}

type Fixtures = {
  /** Fails the test if the security policy blocked anything. */
  policy: undefined;
  /** Creates a merchant, or changes the one with that `slug`. */
  setMerchant: (values: Partial<Merchant>) => Promise<Merchant>;
  /** Opens the application with the session of a person of a new merchant. */
  enter: (
    changes?: Partial<Person>,
    options?: { screen?: string; merchant?: Partial<Merchant> },
  ) => Promise<{ merchant: Merchant; me: Person }>;
};

export const test = base.extend<Fixtures>({
  policy: [
    async ({ page }, use) => {
      const blocked: string[] = [];
      page.on("console", (message) => {
        if (message.text().includes("Content Security Policy")) blocked.push(message.text());
      });
      await use(undefined);
      expect(blocked).toEqual([]);
    },
    { auto: true },
  ],
  setMerchant: async ({ playwright, baseURL }, use) => {
    // Apart from the page, so that its cookies do not mix.
    const context = await playwright.request.newContext({ baseURL });
    await use(async ({ slug, ...values }) => {
      const answer = await context.post(`/test/merchants${slug ? `/${slug}` : ""}`, {
        data: values,
      });
      expect(answer.ok()).toBe(true);
      return answer.json();
    });
    await context.dispose();
  },
  enter: async ({ page, setMerchant }, use) => {
    await use(async (changes, { screen = "account", merchant: values } = {}) => {
      const me = person(changes);
      const merchant = await setMerchant({ ...values, people: [me] });
      const next = encodeURIComponent(`/${merchant.slug}/${screen}`);
      await page.goto(`/${merchant.slug}/login?next=${next}`);
      await fillLogin(page, me);
      await expect(page.getByRole("navigation")).toBeVisible();
      return { merchant, me };
    });
  },
});
