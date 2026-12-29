import type { Page } from "@playwright/test";
import { expect, expectAccessible, order, test } from "./fixtures";

const rows = (page: Page) => page.getByRole("list", { name: "Pedidos" }).getByRole("listitem");
const detail = (page: Page) => page.getByRole("region", { name: "Detalle del pedido" });
const actions = (page: Page) => page.getByRole("group", { name: "Cambiar el estado" });
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const READY = { code: "READY", label: "Listo" };

/** Opens a new order, already in the screen of one person. */
const one = () => {
  const only = order({ reference: "R-100" });
  return { only, options: { screen: `orders/${only.id}`, merchant: { orders: [only] } } };
};

test.describe("in a phone", () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test("two touches from the list move an order", async ({ page, enter }) => {
    const { options } = one();
    await enter({ role: "write" }, { ...options, screen: "orders" });
    await rows(page).first().getByRole("link").click();
    await button(page, "Pasar a En preparación").click();
    await expect(page.getByText("El pedido pasó a En preparación")).toBeVisible();
    await expect(button(page, "Pasar a Listo")).toBeEnabled();
    await expect(detail(page).getByText(/^Por persona-/)).toBeVisible();
    await expect(page.getByText("El cambio no se informa a Rappi.")).toBeVisible();
    await expectAccessible(page);
    // The list already has it, without waiting for its refresh.
    await button(page, "Volver a los pedidos").click();
    await expect(rows(page).first()).toContainText("En preparación", { timeout: 1000 });
  });
});

test("until it is delivered, and then there is nothing else to do", async ({ page, enter }) => {
  const { options } = one();
  await enter({}, options);
  for (const label of ["En preparación", "Listo", "En camino", "Entregado"]) {
    await button(page, `Pasar a ${label}`).click();
    await expect(page.getByText(`El pedido pasó a ${label}`)).toBeVisible();
  }
  await expect(actions(page)).toBeHidden();
  await expect(rows(page).first()).toContainText("Entregado");
});

test("cancelling asks first, and names the channel", async ({ page, enter, setMerchant }) => {
  const { options } = one();
  const { merchant } = await enter({}, options);
  const dialog = page.getByRole("dialog", { name: "¿Cancelar el pedido R-100?" });
  // The second press of a double one never confirms.
  await button(page, "Cancelar pedido").dblclick();
  await expect(dialog).toContainText("No se puede deshacer.");
  await expect(dialog).toContainText("Cancelalo también en Rappi");
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Volver" }).click();
  await expect(dialog).toBeHidden();
  expect((await setMerchant({ slug: merchant.slug })).received).toEqual([]);

  await button(page, "Cancelar pedido").click();
  await dialog.getByRole("button", { name: "Cancelar pedido" }).click();
  await expect(page.getByText("El pedido pasó a Cancelado")).toBeVisible();
  await expect(actions(page)).toBeHidden();
});

test("a failed order also asks first", async ({ page, enter }) => {
  const { options } = one();
  await enter({}, options);
  await button(page, "Marcar como fallido").click();
  const dialog = page.getByRole("dialog", { name: "¿Marcar como fallido el pedido R-100?" });
  await expect(dialog).toContainText("Avisá también en Rappi");
  await dialog.getByRole("button", { name: "Marcar como fallido" }).click();
  await expect(page.getByText("El pedido pasó a Fallido")).toBeVisible();
});

test("a double touch moves it only one step", async ({ page, enter, setMerchant }) => {
  const { options } = one();
  const { merchant } = await enter({}, options);
  // Slower than the answer, so the button of the next step is already there.
  await button(page, "Pasar a En preparación").dblclick({ delay: 60 });
  await expect(page.getByText("El pedido pasó a En preparación")).toBeVisible();
  await expect(button(page, "Pasar a Listo")).toBeEnabled();
  const { received, orders } = await setMerchant({ slug: merchant.slug });
  expect(received).toHaveLength(1);
  expect(orders[0]?.status.code).toBe("IN_PREPARATION");
});

test("somebody else changed it first", async ({ page, enter, setMerchant }) => {
  const { only, options } = one();
  const { merchant } = await enter({}, options);
  // The dialog keeps what the person was seeing, although the order is refreshed behind it.
  await button(page, "Cancelar pedido").click();
  await setMerchant({ slug: merchant.slug, orders: [{ ...only, status: READY }] });
  await expect(detail(page).getByText("Listo", { exact: true })).toBeAttached();
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar pedido" }).click();
  await expect(page.getByText("No se aplicó el cambio a Cancelado. Ahora está en Listo.")).toBeVisible();
  await expect(button(page, "Pasar a En camino")).toBeVisible();
  await expectAccessible(page);
  const { received, applied } = await setMerchant({ slug: merchant.slug });
  expect([received.length, applied.length]).toEqual([1, 0]);
});

test("a cut before it arrives is sent again with the same key", async ({ page, enter, setMerchant }) => {
  const { options } = one();
  const { merchant } = await enter({}, options);
  const address = "**/transitions";
  const keys: string[] = [];
  await page.route(address, (route) => {
    keys.push(route.request().postDataJSON().idempotency_key);
    return route.abort();
  });
  await button(page, "Pasar a En preparación").click();
  const failed = page.getByText("No pudimos confirmar el cambio a En preparación");
  await expect(failed).toBeVisible();
  // The button is as good as "Reintentar".
  await button(page, "Pasar a En preparación").click();
  await expect.poll(() => keys.length).toBe(2);
  await expect(failed).toBeVisible();
  await page.unroute(address);
  await button(page, "Reintentar").click();
  await expect(page.getByText("El pedido pasó a En preparación")).toBeVisible();
  const { received } = await setMerchant({ slug: merchant.slug });
  expect(new Set([...keys, ...received.map((sent) => sent.idempotency_key)]).size).toBe(1);
});

test("a cut after it arrives does not repeat it", async ({ page, enter, setMerchant }) => {
  const { options } = one();
  const { merchant } = await enter({}, { ...options, merchant: { ...options.merchant, cutAnswers: 1 } });
  await button(page, "Pasar a En preparación").click();
  // The refresh, or the browser trying again, finds out that it did arrive.
  await expect(page.getByText("El pedido pasó a En preparación")).toBeVisible();
  await expect(page.getByText("No pudimos confirmar")).toBeHidden();
  const { orders, applied } = await setMerchant({ slug: merchant.slug });
  expect(applied).toHaveLength(1);
  expect(orders[0]?.history).toHaveLength(2);
});

test("who can only read has no actions", async ({ page, enter }) => {
  const { only, options } = one();
  const { merchant } = await enter({ role: "read" }, options);
  await expect(detail(page).getByText("Pizza muzzarella")).toBeVisible();
  await expect(actions(page)).toBeHidden();
  const status = await page.evaluate(async (path) => {
    const body = JSON.stringify({ from_status: "CREATED", to_status: "CANCELLED", idempotency_key: "x" });
    return (await fetch(path, { method: "POST", body })).status;
  }, `/api/${merchant.slug}/orders/${only.id}/transitions`);
  expect(status).toBe(403);
});
