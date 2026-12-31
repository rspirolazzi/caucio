import type { Page } from "@playwright/test";
import { createTenant, expect, expectAccessible, test } from "./fixtures";

const action = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const card = (page: Page, name: string) => page.getByRole("article", { name, exact: true });
const dialog = (page: Page) => page.getByRole("dialog");
const confirm = (page: Page, name: string) =>
  dialog(page).getByRole("button", { name, exact: true });
const field = (page: Page, name: string) => dialog(page).getByLabel(name, { exact: true });

async function open(page: Page, name: string, channels: string[]): Promise<string> {
  const id = await createTenant(page, { name, channels });
  await page.goto(`/tenants/${id}/channels`);
  return id;
}

type Data = { environment?: string; store?: string; key?: string; notices?: string };

async function fill(page: Page, { environment = "sandbox", store, key = "the-key", notices }: Data) {
  await field(page, "Ambiente").selectOption(environment);
  if (store) await field(page, "Local").fill(store);
  await field(page, "Usuario de la integración").fill("the-client");
  await field(page, "Clave de la integración").fill(key);
  if (notices) {
    await field(page, "Cadena").fill("chain-1");
    await field(page, "Clave de los avisos").fill(notices);
  }
}

test("connect PedidosYa, with its address and without losing what was typed", async ({
  page,
  enter,
}) => {
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await enter();
  await open(page, "Conecta PeYa lento", ["pedidosya", "glovo"]);
  const channel = card(page, "PedidosYa");
  await expect(channel).toContainText("Formato de prueba");
  // Glovo only has the test format.
  await expect(card(page, "Glovo")).toContainText("Formato de prueba");
  await expect(action(page, "Conectar Glovo")).toBeHidden();

  await action(page, "Conectar PedidosYa").click();
  await expect(field(page, "País de la cuenta")).toHaveValue("AR");
  await expectAccessible(page);
  await confirm(page, "Copiar dirección de PedidosYa").click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(
    /\/webhooks\/conecta-peya[^/]*\/pedidosya$/,
  );
  await confirm(page, "Conectar PedidosYa").click();
  await expect(dialog(page).getByText("Elegí el ambiente.")).toBeVisible();
  await expect(field(page, "Ambiente")).toBeFocused();
  await expectAccessible(page);

  await fill(page, { store: "peya-7", key: "wrong", notices: "short" });
  await confirm(page, "Conectar PedidosYa").click();
  await expect(dialog(page).getByText("Tiene que tener 12 caracteres o más.")).toBeVisible();
  await field(page, "Clave de los avisos").fill("the-notices-key");
  await confirm(page, "Conectar PedidosYa").click();
  await expect(dialog(page).getByText(/El canal no acepta las claves/)).toBeVisible();
  await expect(field(page, "Local")).toHaveValue("peya-7");
  await expect(field(page, "Cadena")).toHaveValue("chain-1");
  await expect(field(page, "Usuario de la integración")).toHaveValue("the-client");
  await expect(field(page, "Clave de la integración")).toHaveValue("");
  await expect(field(page, "Clave de los avisos")).toHaveValue("");
  await expectAccessible(page);

  await fill(page, { notices: "the-notices-key" });
  await confirm(page, "Conectar PedidosYa").click();
  await expect(channel).toContainText("Conectándose: prueba");
  await expect(page.getByText("PedidosYa se conectó. Ya recibe pedidos.")).toBeVisible({
    timeout: 15_000,
  });
  await expect(channel).toContainText("Conectado: prueba");
  await expect(channel).toContainText("Activo");
  await expect(action(page, "Cambiar secreto de PedidosYa")).toBeHidden();
  const content = await page.content();
  for (const key of ["the-key", "the-notices-key", "the-client"]) expect(content).not.toContain(key);
  await expectAccessible(page);
});

test("replace Rappi with its production account, and check it", async ({ page, enter }) => {
  await enter();
  const id = await open(page, "Reemplaza vencido", ["rappi"]);
  const rappi = card(page, "Rappi");
  await action(page, "Conectar Rappi").click();
  // Only PedidosYa has them.
  await expect(field(page, "Clave de la integración")).toBeVisible();
  await expect(field(page, "Cadena")).toBeHidden();
  await fill(page, { store: "unknown" });
  await confirm(page, "Conectar Rappi").click();
  await expect(dialog(page).getByText(/no para ese local/)).toBeVisible();
  await fill(page, { store: "rappi-31" });
  await confirm(page, "Conectar Rappi").click();
  await expect(rappi).toContainText("Conectado: prueba", { timeout: 15_000 });
  await action(page, "Comprobar conexión de Rappi").click();
  await expect(page.getByText("Rappi acepta las claves y el local.")).toBeVisible();

  await action(page, "Reemplazar conexión de Rappi").click();
  await expect(field(page, "Local")).toHaveValue("rappi-31");
  await expect(field(page, "Usuario de la integración")).toHaveValue("");
  await expect(field(page, "Clave de la integración")).toHaveValue("");
  await fill(page, { environment: "production", store: "rappi-32", key: "expires" });
  await expect(dialog(page).getByText(/van a entrar pedidos reales/)).toBeVisible();
  await expectAccessible(page);
  await confirm(page, "Reemplazar conexión de Rappi").click();
  // Its keys stopped working after it was connected.
  await expect(rappi).toContainText("Conectado: producción", { timeout: 15_000 });
  await action(page, "Comprobar conexión de Rappi").click();
  await expect(rappi).toContainText("Rappi rechazó las claves");
  await expect(rappi).toContainText("Conectado: producción");
  await expectAccessible(page);
  await page.goto(`/tenants/${id}`);
  await expect(page.getByText("Rappi rechazó las claves")).toBeVisible();
  await expect(page.getByRole("row", { name: /Rappi/ }).first()).toContainText(
    "Conectado: producción",
  );
  await expectAccessible(page);
});

test("disconnect with open orders", async ({ page, enter }) => {
  await enter();
  await open(page, "Desconecta pedidos", ["rappi"]);
  await action(page, "Conectar Rappi").click();
  await fill(page, { store: "rappi-41" });
  await confirm(page, "Conectar Rappi").click();
  await expect(card(page, "Rappi")).toContainText("Conectado: prueba", { timeout: 15_000 });

  await action(page, "Desconectar Rappi").click();
  await expectAccessible(page);
  await confirm(page, "Desconectar Rappi").click();
  await expect(dialog(page).getByText(/tiene pedidos abiertos de este canal/)).toBeVisible();
  await expectAccessible(page);
  await confirm(page, "Desconectar Rappi").click();
  await expect(dialog(page).getByText(/Marcá la casilla/)).toBeVisible();
  await dialog(page).getByLabel("Desconectar aunque queden pedidos abiertos de Rappi").check();
  await confirm(page, "Desconectar Rappi").click();
  await expect(page.getByText(/Rappi se desconectó y volvió al formato de prueba/)).toBeVisible({
    timeout: 15_000,
  });
  await expect(card(page, "Rappi")).toContainText("Formato de prueba");
  await expect(card(page, "Rappi")).toContainText("Falta el secreto");
  await expect(action(page, "Conectar Rappi")).toBeVisible();
});

test("a connection left half done is corrected", async ({ page, enter }) => {
  await enter();
  await open(page, "Conexion incompleto", ["rappi"]);
  const rappi = card(page, "Rappi");
  await action(page, "Conectar Rappi").click();
  await fill(page, { store: "rappi-51" });
  await confirm(page, "Conectar Rappi").click();
  await expect(rappi).toContainText("El canal no se terminó de conectar", { timeout: 15_000 });
  await expect(rappi).toContainText("cambiar la entrada de pedidos en Convoy");
  await expect(action(page, "Desconectar Rappi")).toBeVisible();
  await expectAccessible(page);
  await action(page, "Reemplazar conexión de Rappi").click();
  await fill(page, { store: "rappi-52" });
  await confirm(page, "Reemplazar conexión de Rappi").click();
  await expect(rappi).toContainText("Conectado: prueba", { timeout: 15_000 });
});

test("who can only read sees the environment and changes nothing", async ({ page, enter }) => {
  await enter();
  const id = await open(page, "Conexion leida", ["rappi"]);
  await action(page, "Conectar Rappi").click();
  await fill(page, { store: "rappi-61" });
  await confirm(page, "Conectar Rappi").click();
  await expect(card(page, "Rappi")).toContainText("Conectado: prueba", { timeout: 15_000 });
  await page.context().clearCookies();
  await enter("read");
  await page.goto(`/tenants/${id}/channels`);
  await expect(card(page, "Rappi")).toContainText("Conectado: prueba");
  for (const name of ["Reemplazar conexión", "Comprobar conexión", "Desconectar"])
    await expect(page.getByRole("button", { name })).toHaveCount(0);
  await expectAccessible(page);
});
