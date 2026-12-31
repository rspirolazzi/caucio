import { render, screen } from "@testing-library/react-native";
import { OrderRow } from "@/components/orders/order-row";
import { describeAddress, describeAll, formatDate, formatMoney } from "@/lib/format";
import { newKey } from "@/lib/new-key";
import {
  mergeOrders, NO_FILTER, type OrderSummary, ordersHref, parseDay, readFilter, toQuery, writeFilter,
} from "@/lib/orders";

const plain = (text: string) => text.replace(/\s/g, " ");

it("never makes up an amount nor a currency", () => {
  expect(plain(formatMoney("15500.5", "ARS"))).toBe("$ 15.500,50");
  expect(plain(formatMoney("10", "USD"))).toMatch(/^US\$ ?10,00$/);
  expect(formatMoney("10", null)).toBe("10,00 (moneda no informada)");
  expect(formatMoney("0", "$$$")).toBe("$$$ 0,00");
  expect(formatMoney(null, "ARS")).toBe("Importe no informado");
});

it("only leaves out the day of today", () => {
  const now = new Date();
  expect(formatDate(now.toISOString())).toMatch(/^\d\d:\d\d$/);
  expect(formatDate(now.toISOString(), { full: true })).toContain(",");
  expect(formatDate("2020-05-10T12:00:00Z")).toMatch(/^10.*may.*2020, /);
});

it("shows whatever a channel sends", () => {
  expect(describeAll({ sin: ["cebolla", "ajo"], bien_cocida: true, nota: "", n: null, extra: { queso: 2 } }))
    .toEqual(["sin: cebolla, ajo", "bien cocida: sí", "extra: queso: 2"]);
  expect(describeAll(null)).toEqual([]);
  expect(describeAddress({ line1: "Calle 1", city: "Rosario", postal_code: 2000, piso: "3" }))
    .toEqual(["Calle 1", "2000 Rosario", "piso: 3"]);
  expect(describeAddress(null)).toEqual([]);
});

describe("the filter in the address", () => {
  it("is read back as it was written", () => {
    const filter = { ...NO_FILTER, status: ["READY", "CUSTOM_1"], channel: ["rappi"], from: "2026-05-10" };
    expect(readFilter(writeFilter(filter))).toEqual(filter);
    expect(ordersHref("uno", filter, "order_1")).toBe(
      "/uno/orders/order_1?status=READY%2CCUSTOM_1&channel=rappi&from=2026-05-10",
    );
    expect(ordersHref("uno", NO_FILTER)).toBe("/uno/orders");
  });

  it("leaves out what is not valid", () => {
    expect(readFilter({ status: "a b,,READY,READY", period: "never", from: "2026-02-31", to: "x", channel: ["glovo", "z"] }))
      .toEqual({ ...NO_FILTER, status: ["READY"], channel: ["glovo"] });
  });

  it("uses the days of the device", () => {
    const now = new Date(2026, 4, 10, 15);
    const iso = (...date: [number, number, number]) => new Date(...date).toISOString();
    expect(toQuery({ ...NO_FILTER, period: "today" }, now)).toEqual({ from: iso(2026, 4, 10) });
    expect(toQuery({ ...NO_FILTER, period: "yesterday" }, now)).toEqual({ from: iso(2026, 4, 9), to: iso(2026, 4, 10) });
    expect(toQuery({ ...NO_FILTER, period: "week" }, now)).toEqual({ from: iso(2026, 4, 4) });
    expect(toQuery({ ...NO_FILTER, to: "2026-05-31" }, now)).toEqual({ to: iso(2026, 5, 1) });
    expect([parseDay("1/5/2026"), parseDay("31/02/2026"), parseDay("2026-05-01")]).toEqual(["2026-05-01", null, null]);
  });
});

it("keeps the older orders under the page that was refreshed", () => {
  const order = (id: string, minute: number) =>
    ({ id, created_at: `2026-05-10T12:0${minute}:00.000Z` }) as OrderSummary;
  const loaded = [order("d", 4), order("c", 3), order("b", 2), order("a", 1)];
  const page = [order("e", 5), order("d", 4), order("b", 2)];
  const ids = (next_cursor: string | null) =>
    mergeOrders(loaded, { items: page, next_cursor }).map(({ id }) => id).join("");
  // `c` no longer matches the filter.
  expect(ids("x")).toBe("edba");
  expect(ids(null)).toBe("edb");
});

it("makes keys that the API accepts, and a different one each time", () => {
  const keys = Array.from({ length: 1000 }, newKey);
  expect(new Set(keys).size).toBe(1000);
  for (const key of keys) expect(key).toMatch(/^[\da-f]{8}-[\da-f]{4}-4[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/);
});

it("tells the scheduled time in the list, only if there is one", async () => {
  const one = {
    id: "o", reference: "R-1", channel: "rappi", status: { code: "CREATED", label: "Creado" }, customer_name: null,
    total: null, currency: null, created_at: "2026-05-10T12:00:00Z", needs_review: false, respond_by: null, can_answer: false, channel_action: null,
    scheduled_for: null as string | null,
  };
  const view = await render(<OrderRow order={one} href="/uno/orders/o" />);
  expect(screen.queryByText(/Programado/)).toBeNull();
  await view.rerender(<OrderRow order={{ ...one, scheduled_for: "2020-05-10T12:00:00Z" }} href="/uno/orders/o" />);
  expect(screen.getByText(/^Programado para 10.*2020/)).toBeTruthy();
});
