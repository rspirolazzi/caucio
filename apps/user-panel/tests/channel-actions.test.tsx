import { render, screen } from "@testing-library/react-native";
import { ResponseTimer } from "@/components/orders/response-timer";
import { expiringFirst, failureText, formatLeft, reasonText, stepMinutes } from "@/lib/channel-actions";
import { type Notice, noticeHelp, noticeTitle } from "@/lib/notices";
import type { OrderSummary } from "@/lib/orders";

const NOW = Date.parse("2026-05-10T12:00:00.000Z");
const at = (minutes: number) => new Date(NOW + minutes * 60_000).toISOString();
const order = (id: string, changes: Partial<OrderSummary> = {}): OrderSummary => ({
  id, reference: id, channel: "rappi", status: { code: "CREATED", label: "Creado" }, customer_name: null,
  total: null, currency: null, created_at: at(0), needs_review: false, respond_by: null,
  scheduled_for: null, can_answer: false, channel_action: null, ...changes,
});

it("puts first the ones that expire, and keeps the others", () => {
  const orders = [order("a"), order("b", { respond_by: at(4) }), order("c", { respond_by: at(1) }), order("d", { respond_by: at(-1) })];
  expect(expiringFirst(orders, NOW).map(({ id }) => id)).toEqual(["c", "b", "a", "d"]);
  const quiet = [order("a"), order("b")];
  expect(expiringFirst(quiet, NOW)).toBe(quiet);
});

it("shows the seconds, and never less than nothing", () => {
  expect([130_000, 59_001, 9_000, 0].map(formatLeft)).toEqual(["2:10", "1:00", "0:09", "0:00"]);
});

it("moves the time without leaving the range", () => {
  const wide = { min: 1, max: 240 };
  expect([stepMinutes(30, 1, wide), stepMinutes(30, -1, wide), stepMinutes(3, -1, wide)]).toEqual([35, 25, 1]);
  expect(stepMinutes(20, 1, { min: 15, max: 25 })).toBe(21);
});

it("warns with a third of the time", async () => {
  jest.useFakeTimers({ now: NOW });
  const { unmount } = await render(<ResponseTimer order={order("a", { created_at: at(-1), respond_by: at(2) })} />);
  expect(screen.getByText("Quedan 2:00")).toBeTruthy();
  await unmount();
  await render(<ResponseTimer order={order("a", { created_at: at(-2), respond_by: at(1) })} />);
  expect(screen.getByText("¡Se vence! Quedan 1:00")).toBeTruthy();
  jest.useRealTimers();
});

it("has a text for a code that it does not know", () => {
  expect(reasonText("TOO_BUSY")).toBe("Demasiados pedidos");
  expect(reasonText("SOMETHING")).toBe("SOMETHING");
  expect(failureText("SOMETHING")).toBe(failureText("CHANNEL_UNAVAILABLE"));
});

it("says in a notice what to do", () => {
  const notice = (type: Notice["type"], reason: string | null): Notice => ({
    id: "n", type, order_id: "o", order_reference: "R-1", channel: "rappi", reason, count: null, occurred_at: at(0), read: false,
  });
  expect(noticeTitle(notice("order.expiring", null))).toBe("Se termina el tiempo para responder el pedido R-1 de Rappi");
  expect(noticeHelp(notice("order.expiring", null))).toBe("Aceptalo o rechazalo antes de que venza.");
  expect(noticeTitle(notice("order.modified", null))).toBe("Rappi cambió el pedido R-1");
  expect(noticeHelp(notice("order.modified", null))).toMatch(/^Revisá los productos/);
  expect(noticeTitle(notice("channel.action_failed", "CHANNEL_REFUSED"))).toBe("Rappi no recibió un aviso del pedido R-1");
  expect(noticeHelp(notice("channel.action_failed", "CHANNEL_REFUSED"))).toMatch(/^El canal rechazó .* Abrí el pedido/);
  expect(noticeTitle(notice("channel.credentials_rejected", null))).toBe("Rappi no acepta la conexión");
  expect(noticeHelp(notice("channel.credentials_rejected", null))).toMatch(/Rappi no se entera .* contactá al operador/);
});
