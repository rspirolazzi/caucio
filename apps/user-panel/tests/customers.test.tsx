import { type Customer, customersHref, mergeCustomers, orderOfCustomerHref } from "@/lib/customers";

const customer = (id: string, day: number): Customer => ({
  id, name: id, email: null, phone: null, channel: "rappi", order_count: 1,
  last_order_at: `2026-05-${10 + day}T12:00:00.000Z`,
});

it("keeps everyone when one of them buys again", () => {
  const loaded = [customer("a", 5), customer("b", 4), customer("c", 3), customer("d", 2)];
  // The first page has two: `d` went up, and `b` went down to where it was not loaded again.
  const merged = mergeCustomers([customer("d", 6), customer("a", 5)], loaded);
  expect(merged.map(({ id }) => id).join("")).toBe("dabc");
});

it("writes addresses without data of anybody", () => {
  expect(customersHref("shop")).toBe("/shop/customers");
  expect(customersHref("shop", "7")).toBe("/shop/customers/7");
  expect(orderOfCustomerHref("shop", "o1", "7")).toBe("/shop/orders/o1?customer=7");
});
