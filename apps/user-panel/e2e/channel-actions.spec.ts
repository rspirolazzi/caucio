import type { Page } from "@playwright/test";
import {
  channelAction, connected, expect, expectAccessible, order, pedidosya, person, test,
} from "./fixtures";
import type { Merchant, Order } from "./server";

const rows = (page: Page) => page.getByRole("list", { name: "Pedidos" }).getByRole("listitem");
const detail = (page: Page) => page.getByRole("region", { name: "Detalle del pedido" });
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const dialog = (page: Page, name: string) => page.getByRole("dialog", { name });
const ago = (ms: number) => new Date(Date.now() - ms).toISOString();
const MINUTE = 60_000;

const inDetail = (only: Order, merchant: Partial<Merchant> = {}) => ({
  screen: `orders/${only.id}`, merchant: { orders: [only], ...merchant },
});

test.describe("in a phone", () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test("two touches from the list accept an order", async ({ page, enter, setMerchant }) => {
    const only = connected({ reference: "R-100" });
    const { merchant } = await enter({ role: "write" }, {
      screen: "orders", merchant: { orders: [only], channelAnswer: "confirm" },
    });
    await expect(rows(page).first()).toContainText(/Quedan 3:\d\d/);
    await expectAccessible(page);
    await button(page, "Aceptar el pedido R-100").click();
    await expect(dialog(page, "Aceptar el pedido R-100")).toContainText("20 min");
    await expectAccessible(page);
    await button(page, "Aceptar pedido").click();
    await expect(rows(page).first()).toContainText("Avisando a Rappi…");
    await expect(rows(page).first()).toContainText("En preparación", { timeout: 4000 });
    await expect(rows(page).first()).not.toContainText("Quedan");
    const { decisions } = await setMerchant({ slug: merchant.slug });
    expect(decisions).toEqual([{ kind: "accept", minutes: 20, idempotency_key: expect.any(String) }]);
  });
});

test("the time stays inside of what the channel admits", async ({ page, enter, setMerchant }) => {
  const only = connected();
  const { merchant } = await enter({}, inDetail(only, { channelAnswer: "confirm" }));
  await button(page, "Aceptar").click();
  for (const minutes of [25, 30, 35, 40]) {
    await button(page, "Más tiempo").click();
    await expect(page.getByText(`${minutes} min`)).toBeVisible();
  }
  await expect(button(page, "Más tiempo")).toBeDisabled();
  await button(page, "Menos tiempo").click();
  await button(page, "Aceptar pedido").dblclick();
  await expect(page.getByText("Rappi ya recibió la respuesta.")).toBeVisible();
  await expect(button(page, "Pasar a Listo")).toBeVisible();
  const { decisions } = await setMerchant({ slug: merchant.slug });
  expect(decisions.map(({ minutes }) => minutes)).toEqual([35]);
});

test("a channel without a time, that does not need the notice", async ({ page, enter }) => {
  const only = pedidosya();
  await enter({}, inDetail(only, { channelAnswer: "not_needed" }));
  await expect(page.getByRole("timer")).toHaveCount(0);
  await button(page, "Aceptar").click();
  await expect(page.getByText("El tiempo lo maneja PedidosYa")).toBeVisible();
  await expect(button(page, "Más tiempo")).toHaveCount(0);
  await button(page, "Aceptar pedido").click();
  await expect(page.getByText("Aceptado. PedidosYa no necesita este aviso.")).toBeVisible();
});

test("rejecting asks for a reason, and for the products", async ({ page, enter, setMerchant }) => {
  const only = connected({ reference: "R-7" });
  const { merchant } = await enter({}, inDetail(only, { channelAnswer: "confirm" }));
  await button(page, "Rechazar").click();
  const open = dialog(page, "Rechazar el pedido R-7");
  await expect(open).toContainText("No se puede deshacer.");
  await expect(open).toContainText("Muchos rechazos pueden hacer que Rappi apague tu local.");
  await button(page, "Rechazar pedido").click();
  await expect(open.getByRole("alert")).toHaveText("Elegí un motivo.");
  await open.getByRole("radio", { name: "Sin stock" }).click();
  await expect(open).toContainText("Solo su Soporte puede volver a activarlos.");
  await button(page, "Rechazar pedido").click();
  await expect(open.getByRole("alert")).toHaveText("Elegí al menos un producto.");
  await expectAccessible(page);
  await open.getByRole("checkbox", { name: "Fainá" }).click();
  await button(page, "Rechazar pedido").click();
  await expect(open).toBeHidden();
  await expect(detail(page)).toContainText("Avisando a Rappi…");
  await expect(detail(page)).toContainText("Cancelado");
  const { decisions } = await setMerchant({ slug: merchant.slug });
  expect(decisions).toEqual([{
    kind: "reject", reason: "ITEM_OUT_OF_STOCK", item_ids: ["p2"], idempotency_key: expect.any(String),
  }]);
});

test("another channel does not have the warnings of Rappi", async ({ page, enter }) => {
  await enter({}, inDetail(pedidosya()));
  await button(page, "Rechazar").click();
  await expect(page.getByRole("radio")).toHaveText(["Sin stock", "Local cerrado"]);
  await expect(page.getByText("apague tu local")).toHaveCount(0);
});

test("a failure says what to do, and it is tried again", async ({ page, enter, setMerchant }) => {
  const only = connected({ reference: "R-5" });
  const { merchant } = await enter({}, inDetail(only, { channelAnswer: "fail" }));
  await button(page, "Aceptar").click();
  await button(page, "Aceptar pedido").click();
  const failed = detail(page).getByRole("alert");
  await expect(failed).toContainText("No pudimos avisarle a Rappi");
  await expect(failed).toContainText("hacelo desde la aplicación del canal");
  await expect(rows(page).first()).toContainText("No pudimos avisarle a Rappi");
  await expectAccessible(page);
  await setMerchant({ slug: merchant.slug, channelAnswer: "confirm" });
  await button(page, "Reintentar").click();
  await expect(failed).toBeHidden();
  await expect(detail(page)).toContainText("Avisando a Rappi…");
  await expect(detail(page)).toContainText("Rappi ya recibió la respuesta.");
  // It is the same decision.
  expect((await setMerchant({ slug: merchant.slug })).decisions).toHaveLength(1);
});

test("the channel had already cancelled it", async ({ page, enter }) => {
  await enter({}, inDetail(connected(), { channelAnswer: "refuse" }));
  await button(page, "Aceptar").click();
  await button(page, "Aceptar pedido").click();
  await expect(detail(page).getByRole("alert")).toContainText("Rappi no aceptó la respuesta");
  await expect(detail(page)).toContainText("El pedido ya había cambiado en el canal.");
  await expect(detail(page)).toContainText("Cancelado");
});

test("a lost answer is not sent twice", async ({ page, enter, setMerchant }) => {
  const only = connected({ reference: "R-9" });
  const { merchant } = await enter({}, inDetail(only));
  // Not by cutting the connection: Chromium itself would send it again.
  await page.route("**/channel-actions", async (route) => {
    await route.fetch();
    await route.abort();
  }, { times: 1 });
  await button(page, "Aceptar").click();
  await button(page, "Aceptar pedido").click();
  // The refresh finds out that it had arrived.
  await expect(dialog(page, "Aceptar el pedido R-9")).toContainText("Este pedido ya no espera una respuesta.");
  await button(page, "Volver").click();
  await expect(detail(page)).toContainText("Avisando a Rappi…");
  expect((await setMerchant({ slug: merchant.slug })).decisions).toHaveLength(1);
});

test("somebody else answered first", async ({ page, enter, setMerchant }) => {
  const only = connected({ reference: "R-3" });
  const { merchant } = await enter({}, { screen: "orders", merchant: { orders: [only] } });
  await button(page, "Aceptar el pedido R-3").click();
  const open = dialog(page, "Aceptar el pedido R-3");
  await expect(open).toContainText("20 min");
  const answered = { ...only, can_answer: false, channel_action: channelAction() };
  await setMerchant({ slug: merchant.slug, orders: [answered] });
  await button(page, "Aceptar pedido").click();
  await expect(open).toContainText(/Ya hay una respuesta en camino|Ya respondió otra@comercio.test/);
  await button(page, "Volver").click();
  await rows(page).first().getByRole("link").click();
  await expect(detail(page)).toContainText("otra@comercio.test aceptó el pedido.");
  await expect(button(page, "Aceptar")).toHaveCount(0);
  expect((await setMerchant({ slug: merchant.slug })).decisions).toEqual([]);
});

test("the ones that expire go first, and say it", async ({ page, enter }) => {
  const orders = [
    order({ reference: "NUEVO", channel: "glovo" }),
    connected({ reference: "TRANQUILO", created_at: ago(MINUTE), respond_by: ago(-4 * MINUTE) }),
    connected({ reference: "APURADO", created_at: ago(3 * MINUTE), respond_by: ago(-MINUTE) }),
    connected({ reference: "VENCIDO", created_at: ago(6 * MINUTE), respond_by: ago(MINUTE), can_answer: false }),
  ];
  await enter({}, { screen: "orders", merchant: { orders } });
  await expect(rows(page)).toHaveText([/APURADO/, /TRANQUILO/, /NUEVO/, /VENCIDO/]);
  await expect(rows(page).nth(0)).toContainText(/¡Se vence! Quedan 0:\d\d/);
  await expect(rows(page).nth(1).getByRole("timer")).toHaveText(/^Quedan 3:\d\d$/);
  await expect(rows(page).nth(3)).toContainText("Se terminó el tiempo para responder");
  await expect(rows(page).nth(3).getByRole("button")).toHaveCount(0);
  await expectAccessible(page);
});

test("the time ends while the person decides", async ({ page, enter }) => {
  const only = connected({ created_at: ago(4 * MINUTE), respond_by: ago(-5000) });
  await enter({}, inDetail(only));
  await button(page, "Aceptar").click();
  await expect(detail(page).getByText("Se terminó el tiempo para responder")).toBeAttached({ timeout: 8000 });
  await button(page, "Aceptar pedido").click();
  await expect(page.getByRole("dialog")).toContainText("Se terminó el tiempo para responder este pedido.");
});

test("what was told to the channel stays, with who did it", async ({ page, enter }) => {
  const { can_retry: _, ...before } = channelAction({ kind: "accept", status: "refused", author: "ana@comercio.test" });
  const only = connected({
    status: { code: "CANCELLED", label: "Cancelado" }, can_answer: false, respond_by: null,
    channel_action: channelAction({ kind: "reject", status: "confirmed", notified: true, reason: "ITEM_OUT_OF_STOCK" }),
    channel_history: [before],
  });
  await enter({ role: "read" }, inDetail(only));
  await expect(detail(page).getByText("Respuestas a Rappi")).toBeVisible();
  const told = detail(page).getByRole("listitem").filter({ hasText: "comercio.test" });
  await expect(told).toHaveText([
    /^Rechazar · Recibida por el canal.*Motivo: Sin stock.*Por otra@comercio.test/,
    /^Aceptar · El canal no la aceptó.*Por ana@comercio.test/,
  ]);
  await expectAccessible(page);
});

test("who can only read sees it, and decides nothing", async ({ page, enter }) => {
  const failed = channelAction({ status: "failed", error_code: "CHANNEL_UNAVAILABLE", can_retry: true });
  const orders = [connected({ reference: "R-1" }), connected({ reference: "R-2", channel_action: failed })];
  await enter({ role: "read" }, { screen: "orders", merchant: { orders, people: [person()] } });
  await expect(rows(page)).toHaveCount(2);
  await expect(rows(page).first()).toContainText("Quedan");
  await expect(page.getByRole("button", { name: /^Aceptar/ })).toHaveCount(0);
  await rows(page).filter({ hasText: "R-2" }).getByRole("link").click();
  await expect(detail(page)).toContainText("No pudimos avisarle a Rappi");
  for (const name of ["Reintentar", "Rechazar", "Aceptar"]) await expect(button(page, name)).toHaveCount(0);
});

/** An order that was accepted, with what the channel admits now. */
const accepted = (cancel: boolean, changes: Partial<Order> = {}) => {
  const reasons = pedidosya().channel_options?.reject ?? null;
  return pedidosya({
    status: { code: "IN_PREPARATION", label: "En preparación" }, can_answer: false,
    channel_options: { accept: null, reject: null, cancel: cancel ? reasons : null }, ...changes,
  });
};

test("cancelling tells the channel, with a reason", async ({ page, enter, setMerchant }) => {
  const only = accepted(true, { reference: "P-1" });
  const { merchant, me } = await enter({}, inDetail(only, { channelAnswer: "confirm" }));
  await expect(detail(page)).not.toContainText("El cambio no se informa");
  await button(page, "Cancelar pedido").click();
  const open = dialog(page, "¿Cancelar el pedido P-1?");
  await expect(open).toContainText("No se puede deshacer.");
  await expectAccessible(page);
  await open.getByRole("radio", { name: "Local cerrado" }).click();
  await open.getByRole("button", { name: "Cancelar pedido" }).click();
  await expect(open).toBeHidden();
  await expect(detail(page)).toContainText("Avisando a PedidosYa…");
  await expect(button(page, "Pasar a Listo")).toHaveCount(0);
  await expect(detail(page)).toContainText(`Lo canceló ${me.email}`);
  await expect(detail(page)).toContainText("Motivo: Local cerrado");
  const { decisions } = await setMerchant({ slug: merchant.slug });
  expect(decisions).toEqual([{ kind: "cancel", reason: "CLOSED", idempotency_key: expect.any(String) }]);
});

test("the channel does not let cancel it", async ({ page, enter }) => {
  await enter({}, inDetail(accepted(true), { channelAnswer: "refuse" }));
  await button(page, "Cancelar pedido").click();
  await page.getByRole("radio", { name: "Sin stock" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar pedido" }).click();
  await expect(detail(page).getByRole("alert")).toContainText("PedidosYa no aceptó la cancelación");
  await expect(detail(page)).toContainText("En preparación");
  await expect(button(page, "Pasar a Listo")).toBeVisible();
});

test("cancelling is only offered while the channel admits it", async ({ page, enter }) => {
  await enter({}, inDetail(accepted(false)));
  await expect(button(page, "Pasar a Listo")).toBeVisible();
  await expect(button(page, "Cancelar pedido")).toHaveCount(0);
  await expect(button(page, "Marcar como fallido")).toBeVisible();
});

test("the channel is told that it is ready, and the order does not wait", async ({ page, enter, setMerchant }) => {
  const { merchant } = await enter({}, inDetail(accepted(false), { channelAnswer: "fail" }));
  await button(page, "Pasar a Listo").click();
  await expect(detail(page)).toContainText("Avisando a PedidosYa que está listo…");
  await expect(button(page, "Pasar a En camino")).toBeVisible();
  const failed = detail(page).getByRole("alert");
  await expect(failed).toContainText("PedidosYa no sabe que está listo");
  await expectAccessible(page);
  await setMerchant({ slug: merchant.slug, channelAnswer: "confirm" });
  await button(page, "Reintentar").click();
  await expect(detail(page)).toContainText("PedidosYa ya sabe que está listo.");
  await expect(failed).toBeHidden();
});

test("a notice that is taking long says it", async ({ page, enter }) => {
  const waiting = channelAction({ kind: "ready", status: "pending", minutes: null, error_code: "CHANNEL_UNAVAILABLE" });
  await enter({}, inDetail(accepted(false, { channel_action: waiting })));
  await expect(detail(page)).toContainText("Todavía no pudimos avisarle a PedidosYa.");
  await expect(rows(page).first()).not.toContainText("Avisando");
});

test("who cancelled it in the channel, and why", async ({ page, enter, setMerchant }) => {
  const status = { code: "CANCELLED", label: "Cancelado" };
  const closed = (changes: Partial<Order>) => connected({
    status, can_answer: false, respond_by: null,
    channel_options: { accept: null, reject: null, cancel: null },
    history: [{ from: null, to: status, author: null, source: "rappi", occurred_at: ago(0) }], ...changes,
  });
  const only = closed({ fulfilment: { cancel_reason: "cancel_by_user" } });
  const { merchant } = await enter({}, inDetail(only));
  await expect(detail(page)).toContainText("Se canceló en Rappi");
  await expect(detail(page)).toContainText("Lo canceló el comprador.");
  const other = closed({ id: only.id, channel: "pedidosya", fulfilment: { cancelled_by: "CUSTOMER", cancel_reason: "NEW_CODE" } });
  await setMerchant({ slug: merchant.slug, orders: [other] });
  await page.reload();
  await expect(detail(page)).toContainText("Lo canceló el comprador");
  await expect(detail(page)).toContainText("Motivo: NEW_CODE");
});

test("PedidosYa does not tell the delivery", async ({ page, enter }) => {
  const status = { code: "IN_TRANSIT", label: "En tránsito" };
  await enter({}, inDetail(accepted(false, { status })));
  await expect(button(page, "Pasar a Entregado")).toBeVisible();
  await expect(detail(page)).toContainText("PedidosYa no informa la entrega. Marcala cuando llegue.");
});
