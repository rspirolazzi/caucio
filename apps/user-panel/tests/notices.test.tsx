import { applyRead, mergeNotices, type Notice, noticeHelp, noticeHref, noticeTitle } from "@/lib/notices";

const notice = (id: string, changes: Partial<Notice> = {}): Notice => ({
  id, type: "order.created", order_id: "order_1", order_reference: "R-1", channel: "rappi",
  reason: null, count: null, occurred_at: "2026-05-10T12:00:00.000Z", read: false, ...changes,
});
const idsOf = (items: Notice[]) => items.map(({ id }) => id).join("");

it("says what happened and leads to the order", () => {
  expect(noticeTitle(notice("a"))).toBe("Pedido nuevo R-1 de Rappi");
  expect(noticeTitle(notice("a", { type: "order.cancelled" }))).toBe("Se canceló el pedido R-1 de Rappi");
  expect(noticeHelp(notice("a"))).toBeNull();
  expect(noticeHref("uno", notice("a"))).toBe("/uno/orders/order_1");
});

it("says what to do about a failure, also with a cause that it does not know", () => {
  const failure = { type: "ingestion.failed", order_id: null, order_reference: null, count: 3 } as const;
  const known = notice("a", { ...failure, reason: "DELIVERY_EXHAUSTED" });
  expect(noticeTitle(known)).toBe("No pudimos recibir novedades de Rappi");
  expect(noticeHelp(known)).toBe(
    "Pasó con 3 novedades. No se pudieron procesar después de varios intentos. "
      + "Revisá en Rappi si falta algún pedido o un cambio.",
  );
  expect(noticeHelp({ ...known, count: 1, reason: "SOMETHING_NEW", channel: null })).toBe(
    "Revisá en el canal si falta algún pedido o un cambio.",
  );
  expect(noticeHref("uno", known)).toBeNull();
});

it("marks some, or one and the ones before it", () => {
  const items = [notice("c"), notice("b"), notice("a")];
  const read = (which: Parameters<typeof applyRead>[1]) =>
    idsOf(applyRead(items, which).filter((item) => item.read));
  expect(read({ ids: ["b"] })).toBe("b");
  expect(read({ up_to: "b" })).toBe("ba");
  expect(read({ up_to: "unknown" })).toBe("");
});

it("keeps the older notices only if nothing is missing in the middle", () => {
  const loaded = [notice("c"), notice("b"), notice("a")];
  const merge = (page: Notice[], next_cursor: string | null) => {
    const { items, joined } = mergeNotices(loaded, { items: page, next_cursor, unread: 0 });
    return [idsOf(items), joined];
  };
  expect(merge([notice("d"), notice("c")], "x")).toEqual(["dcba", true]);
  expect(merge([notice("f"), notice("e")], "x")).toEqual(["fe", false]);
  expect(mergeNotices([], { items: [notice("a")], next_cursor: "x", unread: 0 }).joined).toBe(false);
});
