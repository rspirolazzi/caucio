import type { Page } from "@playwright/test";
import { expect, expectAccessible, test } from "./fixtures";

const screen = "settings/states";
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const inDialog = (page: Page, name: string) => page.getByRole("dialog").getByRole("button", { name, exact: true });
const option = (page: Page, name: string) => page.getByRole("radio", { name, exact: true });
const steps = (page: Page, list = "Estados del pedido") => page.getByRole("list", { name: list }).getByRole("listitem");
const ONLY_NEW = "Vale solo para los pedidos nuevos.";

async function fill(page: Page, name: string, place: string, replaces = false) {
  await button(page, "Agregar estado").click();
  await page.getByLabel("Nombre").fill(name);
  if (replaces) await option(page, "Va en lugar de un estado original").click();
  await option(page, place).click();
  await inDialog(page, "Ver cómo queda").click();
}

test("adds a step after seeing how the flow would be", async ({ page, enter, setMerchant }) => {
  const { merchant: { slug } } = await enter({}, { screen });
  await expect(steps(page)).toHaveText([/Creado/, /En preparación/, /Listo/, /En camino/, /Entregado/]);
  await expect(page.getByRole("button", { name: /^Quitar/ })).toHaveCount(0);
  await button(page, "Agregar estado").click();
  await inDialog(page, "Ver cómo queda").click();
  await expect(page.getByText("Escribí un nombre.")).toBeVisible();
  await expect(page.getByText("Elegí una opción.")).toBeVisible();
  await expect(option(page, "Después de Entregado")).toHaveCount(0);
  await page.setViewportSize({ width: 1280, height: 1400 });
  await expectAccessible(page);
  await page.getByLabel("Nombre").fill("Control de calidad");
  await option(page, "Después de Listo").click();
  await inDialog(page, "Ver cómo queda").click();

  await expect(steps(page, "Flujo nuevo").nth(3)).toContainText("Control de calidad");
  await expect(steps(page, "Flujo nuevo").nth(3)).toContainText("Nuevo");
  await expect(page.getByRole("dialog")).toContainText(ONLY_NEW);
  await expectAccessible(page);
  expect((await setMerchant({ slug })).flow.version).toBe(1);
  // What was written is still there.
  await inDialog(page, "Volver").click();
  await expect(page.getByLabel("Nombre")).toHaveValue("Control de calidad");
  await expect(option(page, "Después de Listo")).toBeChecked();
  await inDialog(page, "Ver cómo queda").click();
  // What was saved is seen at once, without asking for it.
  await page.route("**/order-states", (route) =>
    route.request().method() === "GET" ? route.abort() : route.continue());
  await inDialog(page, "Guardar").click();
  await expect(page.getByText("Estados guardados")).toBeVisible();
  await expect(page.getByText(ONLY_NEW)).toBeVisible();
  await expect(steps(page)).toHaveCount(6);
  // Nobody has to see the technical code.
  await expect(page.getByText("CUSTOM_")).toHaveCount(0);
});

test("replaces an original, which comes back when it is removed", async ({ page, enter }) => {
  await enter({}, { screen });
  await fill(page, "Embalado", "Listo", true);
  await expect(steps(page, "Flujo nuevo").nth(2)).toContainText("En lugar de Listo");
  await expect(page.getByRole("dialog")).toContainText("Sale: Listo.");
  await inDialog(page, "Guardar").click();
  await expect(steps(page).nth(2)).toContainText("Embalado");
  await expectAccessible(page);

  await button(page, "Quitar Embalado").click();
  await expect(page.getByRole("dialog")).toContainText("Los que ya entraron lo conservan.");
  await expect(page.getByRole("dialog")).toContainText("Vuelve el original: Listo.");
  await inDialog(page, "Ver cómo queda").click();
  await expect(steps(page, "Flujo nuevo").nth(2)).toContainText("Listo");
  await expect(page.getByRole("dialog")).toContainText("Sale: Embalado.");
  await expectAccessible(page);
  await inDialog(page, "Quitar").click();
  await expect(page.getByText("Estados guardados")).toBeVisible();
  await expect(steps(page)).toHaveText([/Creado/, /En preparación/, /Listo/, /En camino/, /Entregado/]);
});

test("does not overwrite the change of another person", async ({ page, enter, setMerchant }) => {
  const { merchant: { slug, flow } } = await enter({}, { screen });
  await fill(page, "Embalado", "Después de Listo");
  await expect(steps(page, "Flujo nuevo")).toHaveCount(6);
  const other = { code: "CUSTOM_1", label: "Control", kind: "custom", is_terminal: false, replaces: null } as const;
  await setMerchant({ slug, flow: { version: 2, states: [flow.states[0]!, other, ...flow.states.slice(1)] } });
  await inDialog(page, "Guardar").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("No se guardó tu cambio")).toBeVisible();
  await expect(steps(page).nth(1)).toContainText("Control");
  await expect(steps(page)).toHaveCount(6);
  await expect(page.getByText("Embalado")).toHaveCount(0);
});

test("a repeated name is explained, and a lost answer is not saved twice", async ({ page, enter, setMerchant }) => {
  const { merchant: { slug } } = await enter({}, { screen });
  await fill(page, "Entregado", "Después de Listo");
  await expect(page.getByText("Ya hay un estado con ese nombre.")).toBeVisible();
  await page.getByLabel("Nombre").fill("Control");
  await inDialog(page, "Ver cómo queda").click();
  await page.route("**/order-states", async (route) => {
    await route.fetch();
    await route.abort();
  }, { times: 1 });
  await inDialog(page, "Guardar").click();
  await expect(page.getByRole("dialog")).toContainText("repetirlo no lo guarda dos veces");
  await inDialog(page, "Guardar").click();
  await expect(page.getByText("Estados guardados")).toBeVisible();
  await expect(steps(page)).toHaveCount(6);
  expect((await setMerchant({ slug })).flow.version).toBe(2);
});

test("only who administers sees it", async ({ page, enter }) => {
  await enter({ role: "write" });
  await expect(page.getByRole("link", { name: "Estados del pedido" })).toHaveCount(0);
});
