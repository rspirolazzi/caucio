import type { Page } from "@playwright/test";
import { expect, expectAccessible, fillLogin, order, test } from "./fixtures";
import type { Order } from "./server";

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const READY = { code: "READY", label: "Listo" };
const rows = (page: Page) => page.getByRole("list", { name: "Pedidos" }).getByRole("listitem");
const many = (count: number): Order[] =>
  Array.from({ length: count }, (_, index) =>
    order({ reference: `N-${index + 1}`, created_at: minutesAgo(index + 1) }),
  );
const orders = { screen: "orders" };

test("the orders of every channel, and one open next to them", async ({ page, enter }) => {
  const one = order({ reference: "R-100" });
  const other = order({
    reference: "G-200", channel: "glovo", status: READY, customer_name: null, currency: null, created_at: minutesAgo(5),
  });
  const { merchant } = await enter({}, { ...orders, merchant: { orders: [other, one] } });
  await expect(rows(page)).toHaveCount(2);
  await expect(rows(page).first()).toContainText("R-100");
  await expect(rows(page).first()).toContainText("Rappi");
  await expect(rows(page).first()).toContainText("$ 15.500,00");
  await expect(rows(page).last()).toContainText("Comprador no informado");
  await expect(rows(page).last()).toContainText("15.500,00 (moneda no informada)");
  await expect(page).toHaveTitle("Pedidos · Caucio");
  await expectAccessible(page);

  await rows(page).first().getByRole("link").click();
  await expect(page).toHaveURL(`/${merchant.slug}/orders/${one.id}`);
  await expect(page).toHaveTitle("Pedido R-100 · Caucio");
  for (const text of ["Pizza muzzarella", "sin: cebolla", "Calle Falsa 123", "ana@example.com", "Por Rappi"]) {
    await expect(page.getByText(text)).toBeVisible();
  }
  await expect(rows(page).first()).toBeVisible();
  await expectAccessible(page);
});

test("a new order appears, and it does not move the list of who went down", async ({ page, enter, setMerchant }) => {
  const list = many(40);
  const { merchant } = await enter({}, { ...orders, merchant: { orders: list } });
  const { slug } = merchant;
  await expect(rows(page).first()).toContainText("N-1");
  await setMerchant({ slug, orders: [order({ reference: "NUEVO-1" }), ...list] });
  await expect(rows(page).first()).toContainText("NUEVO-1");

  const seen = page.getByText("N-14", { exact: true });
  await seen.scrollIntoViewIfNeeded();
  await expect(page.getByText("NUEVO-1")).not.toBeInViewport();
  await expect(seen).toBeInViewport();
  await page.waitForTimeout(500);
  const before = await seen.boundingBox();
  const next = [order({ reference: "NUEVO-3" }), order({ reference: "NUEVO-2" }), order({ reference: "NUEVO-1", created_at: minutesAgo(0.5) }), ...list];
  // The one that is seen also changes, in its place.
  const changed = next.map((one) => (one.reference === "N-14" ? { ...one, status: READY } : one));
  await setMerchant({ slug, orders: changed });
  const pill = page.getByRole("button", { name: /pedidos? nuevos?/ });
  await expect(pill).toBeVisible();
  await expect(rows(page).filter({ has: seen })).toContainText("Listo");
  expect(await seen.boundingBox()).toEqual(before);
  await expectAccessible(page);
  await pill.click();
  await expect(page.getByText("NUEVO-3")).toBeInViewport();
  await expect(pill).toBeHidden();
});

test("going down loads the older ones", async ({ page, enter }) => {
  await enter({}, { ...orders, merchant: { orders: many(230) } });
  await expect(rows(page).first()).toContainText("N-1");
  await page.getByText("N-1", { exact: true }).hover();
  await expect(async () => {
    await page.mouse.wheel(0, 6000);
    await expect(page.getByText("N-230", { exact: true })).toBeInViewport({ timeout: 300 });
  }).toPass({ timeout: 20_000 });
  // The refresh of the first ones does not take the older ones out.
  await page.waitForTimeout(3500);
  await expect(page.getByText("N-230", { exact: true })).toBeInViewport();
});

test("the filters stay in the address", async ({ page, enter }) => {
  const found = order({ reference: "R-1", status: READY });
  const { me } = await enter({}, {
    ...orders,
    merchant: {
      orders: [
        found,
        order({ reference: "R-2" }),
        order({ reference: "G-3", channel: "glovo", status: READY }),
        order({ reference: "R-4", status: READY, created_at: minutesAgo(60 * 24 * 20) }),
      ],
    },
  });
  await expect(rows(page)).toHaveCount(4);
  await page.getByRole("button", { name: "Filtros" }).click();
  const dialog = page.getByRole("dialog", { name: "Filtrar pedidos" });
  await dialog.getByRole("checkbox", { name: "Listo" }).click();
  await dialog.getByRole("checkbox", { name: "Rappi" }).click();
  await expect(dialog.getByRole("checkbox", { name: "Rappi" })).toBeChecked();
  await dialog.getByRole("radio", { name: "Últimos 7 días" }).click();
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Ver pedidos" }).click();
  await expect(rows(page)).toHaveCount(1);
  await expect(page).toHaveURL(/status=READY/);
  await page.reload();
  await expect(page.getByRole("button", { name: "Filtros (3)" })).toBeVisible();
  await expect(rows(page)).toHaveCount(1);
  await rows(page).getByRole("link").click();
  await expect(page.getByRole("heading", { name: "Pedido R-1" })).toBeVisible();
  await expect(rows(page)).toHaveCount(1);
  await expect(page).toHaveURL(/channel=rappi/);

  // Also for who has to enter first.
  const address = page.url();
  await page.context().clearCookies();
  await page.goto(address);
  await expect(page).toHaveURL(/\/login\?next=.*channel/);
  await fillLogin(page, me);
  await expect(page.getByRole("heading", { name: "Pedido R-1" })).toBeVisible();
  await expect(page).toHaveURL(address);
});

test("between two dates", async ({ page, enter }) => {
  const at = (day: number) => new Date(2026, 4, day, 12).toISOString();
  await enter({}, { ...orders, merchant: { orders: [9, 10, 11, 12].map((day) => order({ reference: `D-${day}`, created_at: at(day) })) } });
  await page.getByRole("button", { name: "Filtros" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("radio", { name: "Entre dos fechas" }).click();
  await dialog.getByLabel("Desde").fill("11/5/2026");
  await dialog.getByLabel("Hasta").fill("32/5/2026");
  await dialog.getByRole("button", { name: "Ver pedidos" }).click();
  await expect(dialog.getByText("Escribí una fecha como 28/12/2026.")).toBeVisible();
  await dialog.getByLabel("Hasta").fill("10/5/2026");
  await dialog.getByRole("button", { name: "Ver pedidos" }).click();
  await expect(dialog.getByText("Tiene que ser posterior")).toBeVisible();
  await dialog.getByLabel("Desde").fill("10/5/2026");
  await dialog.getByLabel("Hasta").fill("11/5/2026");
  await dialog.getByRole("button", { name: "Ver pedidos" }).click();
  await expect(rows(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Quitar filtros" }).click();
  await expect(rows(page)).toHaveCount(4);
});

test("nothing found, nothing yet and a failure are different", async ({ page, enter, setMerchant }) => {
  const { merchant } = await enter({}, orders);
  const { slug } = merchant;
  const none = page.getByText("Todavía no hay pedidos.");
  await expect(none).toBeVisible();
  await expectAccessible(page);
  await setMerchant({ slug, orders: [order({ reference: "R-1" })] });
  await expect(rows(page)).toHaveCount(1);
  await page.getByLabel("Buscar por número o comprador").fill("zzz");
  await expect(page.getByText("Ningún pedido coincide")).toBeVisible();
  // The browser keeps the addresses in its history.
  expect(page.url()).not.toContain("zzz");
  await page.getByLabel("Buscar por número o comprador").fill("ana");
  await expect(rows(page)).toHaveCount(1);

  await setMerchant({ slug, orders: [], broken: true });
  await page.goto(`/${slug}/orders`);
  await expect(page.getByText("No se pudieron cargar los pedidos")).toBeVisible();
  await expect(none).toHaveCount(0);
  await expectAccessible(page);
  await setMerchant({ slug, broken: false });
  await expect(none).toBeVisible();
});

test("without connection the orders stay, and they refresh when it comes back", async ({ page, enter, setMerchant }) => {
  const one = order({ reference: "R-1" });
  const { merchant } = await enter({}, { ...orders, merchant: { orders: [one] } });
  const { slug } = merchant;
  await expect(rows(page)).toHaveCount(1);
  await setMerchant({ slug, down: true });
  await expect(page.getByText(/Sin conexión\. Actualizado a las/)).toBeVisible({ timeout: 10_000 });
  await expect(rows(page)).toHaveCount(1);
  await setMerchant({ slug, down: false, orders: [{ ...one, status: READY }] });
  await expect(rows(page).first()).toContainText("Listo");
  await expect(page.getByText(/Sin conexión/)).toBeHidden();
});

test("what the channel says differently", async ({ page, enter, setMerchant }) => {
  const one = order({ reference: "R-1", status: READY, needs_review: true, status_unknown: true, raw_status: "en_pausa", channel_status: null });
  const { merchant } = await enter({}, { ...orders, merchant: { orders: [one] } });
  const { slug } = merchant;
  await expect(rows(page).first()).toContainText("Revisar en el canal");
  await rows(page).getByRole("link").click();
  await expect(page.getByText("Revisá este pedido en Rappi")).toBeVisible();
  await expect(page.getByText(/“en_pausa”/)).toBeVisible();
  await expectAccessible(page);
  const known = { ...one, status_unknown: false, needs_review: false, channel_status: { code: "IN_PREPARATION", label: "En preparación" } };
  await setMerchant({ slug, orders: [known] });
  await expect(page.getByText("Rappi informa otro estado: En preparación")).toBeVisible();
  await page.goto(`/${slug}/orders/no-existe`);
  await expect(page.getByText("Ese pedido no existe en este comercio.")).toBeVisible();
});

test("in a phone, going back finds the list where it was", async ({ page, enter }) => {
  await page.setViewportSize({ width: 390, height: 700 });
  const { merchant } = await enter({}, { ...orders, merchant: { orders: many(45) } });
  await expect(rows(page).first()).toContainText("N-1");
  const seen = page.getByText("N-14", { exact: true });
  await seen.scrollIntoViewIfNeeded();
  await expect(seen).toBeInViewport();
  await page.waitForTimeout(300);
  const before = await seen.boundingBox();
  for (const back of ["button", "browser"]) {
    await seen.click();
    await expect(page.getByRole("heading", { name: "Pedido N-14" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Pedidos" })).toBeHidden();
    await expectAccessible(page);
    if (back === "button") await page.getByRole("button", { name: "Volver a los pedidos" }).click();
    else await page.goBack();
    await expect(page).toHaveURL(`/${merchant.slug}/orders`);
    await expect(page.getByRole("heading", { name: "Pedidos" })).toBeVisible();
    expect(await seen.boundingBox()).toEqual(before);
  }
  await expectAccessible(page);
});

test("what the kitchen needs of an order of a real channel, before its products", async ({ page, enter }) => {
  const scheduled_for = new Date(Date.now() + 3 * 86_400_000).toISOString();
  const full = order({
    reference: "P-1", channel: "pedidosya", scheduled_for,
    fulfilment: {
      pickup_code: "wxfr-2440", delivery_by: "merchant", collect_amount: 450.2, comments: "Sin cubiertos",
    },
    items: [{ id: null, title: "Hamburguesa", quantity: 1, unit_price: "10", options: { opciones: ["2 × Queso"], comentario: "Sin sal" } }],
  });
  const some = order({
    reference: "R-2", created_at: minutesAgo(5), fulfilment: { delivery_by: "channel", collect_amount: 0 },
  });
  const none = order({ reference: "R-3", created_at: minutesAgo(9), fulfilment: { cancel_reason: "x" } });
  await enter({}, { ...orders, merchant: { orders: [full, some, none] } });
  await expect(page.getByText("Programado para")).toHaveCount(1);
  await expect(rows(page).first()).toContainText("Programado para");

  await rows(page).first().getByRole("link").click();
  const detail = page.getByRole("region", { name: "Detalle del pedido" });
  const code = detail.getByText("wxfr-2440", { exact: true });
  await expect(code).toHaveCSS("font-size", "36px");
  for (const text of [
    /^Programado para \d/, "Código de retiro", "Lo entrega el comercio.", "Cobrar al entregar: $ 450,20",
    "Comentario: Sin cubiertos", "opciones: 2 × Queso", "comentario: Sin sal",
  ]) {
    await expect(detail.getByText(text)).toBeVisible();
  }
  const top = async (text: string) => (await detail.getByText(text, { exact: true }).boundingBox())!.y;
  expect(await top("wxfr-2440")).toBeLessThan(await top("Productos"));
  await expectAccessible(page);

  await rows(page).nth(1).getByRole("link").click();
  await expect(detail.getByText("Lo retira un repartidor de Rappi.")).toBeVisible();
  await expect(detail.getByText(/Código|Cobrar|Comentario|Programado/)).toHaveCount(0);

  await rows(page).nth(2).getByRole("link").click();
  await expect(detail.getByText("Pedido R-3")).toBeVisible();
  await expect(detail.getByText("Entrega", { exact: true })).toHaveCount(0);
});
