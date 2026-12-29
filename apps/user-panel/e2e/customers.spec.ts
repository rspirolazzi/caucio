import { randomUUID } from "node:crypto";
import type { Page } from "@playwright/test";
import { expect, expectAccessible, order, test } from "./fixtures";
import type { Order } from "./server";

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const list = (page: Page, name = "Compradores") => page.getByRole("list", { name, exact: true }).getByRole("listitem");
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const screen = "customers";

function bought(id: string, name: string | null, minutes: number, changes: Partial<Order> = {}): Order {
  return order({
    customer: { id, name, email: null, phone: "+5491155550000", address: null },
    customer_name: name, created_at: minutesAgo(minutes), ...changes,
  });
}

function merchantOf() {
  const [ana, beto] = [randomUUID(), randomUUID()];
  const orders = [
    bought(ana, "Ana Pérez", 1, { reference: "A-2" }),
    bought(beto, "Beto", 2, { reference: "B-1", channel: "glovo" }),
    bought(ana, "Ana Pérez", 3, { reference: "A-1" }),
    order({ reference: "NADIE", customer: null, customer_name: null, created_at: minutesAgo(4) }),
  ];
  return { ana, merchant: { orders } };
}

test("finds a customer, opens an order and comes back", async ({ page, enter }) => {
  const { ana, merchant } = merchantOf();
  const { merchant: { slug } } = await enter({ role: "read" }, { screen, merchant });
  // The order without data is not one of them.
  await expect(list(page)).toHaveCount(2);
  await expect(list(page).first()).toContainText("Ana Pérez");
  await expect(list(page).first()).toContainText("+5491155550000");
  await expect(list(page).first()).toContainText("2 pedidos · último:");
  await expect(list(page).last()).toContainText("1 pedido ·");
  await expect(page).toHaveTitle("Compradores · Caucio");
  await expectAccessible(page);

  await page.getByLabel("Buscar por nombre, teléfono o correo").fill("ana");
  await expect(list(page)).toHaveCount(1);
  await expect(page).toHaveURL(`/${slug}/customers`);
  await list(page).first().getByRole("link").click();
  await expect(page).toHaveURL(`/${slug}/customers/${ana}`);
  await expect(page).toHaveTitle("Datos del comprador · Caucio");
  const theirs = list(page, "Pedidos del comprador");
  await expect(theirs).toHaveCount(2);
  await expect(theirs.first()).toContainText("A-2");
  await expectAccessible(page);

  await theirs.last().getByRole("link").click();
  await expect(page.getByRole("heading", { name: "Pedido A-1" })).toBeVisible();
  await button(page, "Volver al comprador").click();
  await expect(page).toHaveURL(new RegExp(`/${slug}/customers/${ana}`));
  await expect(theirs).toHaveCount(2);
  // What a browser keeps after it is closed says nothing about anybody.
  expect(await page.evaluate(() => [Object.keys(localStorage), Object.keys(sessionStorage), document.cookie])).toEqual([["caucio.tenant"], [], ""]);
  // And with the browser.
  await theirs.last().getByRole("link").click();
  await expect(page.getByRole("heading", { name: "Pedido A-1" })).toBeVisible();
  await page.goBack();
  await expect(theirs).toHaveCount(2);
});

test("an order leads to its customer, if there is one", async ({ page, enter }) => {
  const { ana, merchant } = merchantOf();
  const { merchant: { slug } } = await enter({}, { screen: "orders", merchant });
  const orders = page.getByRole("list", { name: "Pedidos", exact: true });
  await orders.getByRole("link", { name: /NADIE/ }).click();
  await expect(page.getByText("El canal no informó los datos del comprador.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Ver todos sus pedidos" })).toHaveCount(0);
  await expect(button(page, "Volver al comprador")).toHaveCount(0);
  await orders.getByRole("link", { name: /A-1/ }).click();
  await page.getByRole("link", { name: "Ver todos sus pedidos" }).click();
  await expect(page).toHaveURL(`/${slug}/customers/${ana}`);
  await expect(page.getByRole("heading", { name: "Ana Pérez" })).toBeVisible();
});

test("a new order appears in the one that is open", async ({ page, enter, setMerchant }) => {
  const { ana, merchant } = merchantOf();
  const { merchant: { slug } } = await enter({}, { screen: `customers/${ana}`, merchant });
  await expect(page.getByRole("heading", { name: "2 pedidos" })).toBeVisible();
  await setMerchant({ slug, orders: [bought(ana, "Ana Pérez", 0, { reference: "A-3" }), ...merchant.orders] });
  await expect(page.getByRole("heading", { name: "3 pedidos" })).toBeVisible();
  await expect(list(page, "Pedidos del comprador").first()).toContainText("A-3");
});

test("going down loads the older ones", async ({ page, enter }) => {
  const orders = Array.from({ length: 120 }, (_, index) => bought(randomUUID(), `C-${index + 1}`, index + 1));
  await enter({}, { screen, merchant: { orders } });
  await page.getByText("C-1", { exact: true }).hover();
  await expect(async () => {
    await page.mouse.wheel(0, 6000);
    await expect(page.getByText("C-120", { exact: true })).toBeInViewport({ timeout: 300 });
  }).toPass({ timeout: 20_000 });
});

test("what there is to say without customers, without matches and with a failure", async ({ page, enter, setMerchant }) => {
  const { merchant: { slug } } = await enter({}, { screen });
  await expect(page.getByText("Todavía no hay compradores.")).toBeVisible();
  await page.getByLabel("Buscar por nombre, teléfono o correo").fill("zz");
  await expect(page.getByText("Ningún comprador coincide.")).toBeVisible();
  await setMerchant({ slug, broken: true });
  await page.reload();
  await expect(page.getByText("No se pudieron cargar los compradores")).toBeVisible();
  await expect(page.getByText("Ningún comprador coincide.")).toHaveCount(0);
  await setMerchant({ slug, broken: false, orders: [bought(randomUUID(), null, 1)] });
  await button(page, "Reintentar").click();
  await expect(list(page).first()).toContainText("Sin nombre");
  await page.goto(`/${slug}/customers/${randomUUID()}`);
  await expect(page.getByText("Ese comprador ya no existe.")).toBeVisible();
});

test.describe("in a phone", () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test("one covers the list, and going back keeps the search", async ({ page, enter }) => {
    const { merchant } = merchantOf();
    const { merchant: { slug } } = await enter({}, { screen, merchant });
    await page.getByLabel("Buscar por nombre, teléfono o correo").fill("ana");
    await expect(list(page)).toHaveCount(1);
    await list(page).first().getByRole("link").click();
    await expect(page.getByRole("heading", { name: "2 pedidos" })).toBeVisible();
    await expect(page.getByLabel("Buscar por nombre, teléfono o correo")).toBeHidden();
    await expectAccessible(page);
    await button(page, "Volver a los compradores").click();
    await expect(page).toHaveURL(`/${slug}/customers`);
    await expect(list(page)).toHaveCount(1);
  });
});
