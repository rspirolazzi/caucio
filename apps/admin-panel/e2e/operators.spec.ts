import type { Page } from "@playwright/test";
import {
  createAccount,
  createTenant,
  expect,
  expectAccessible,
  fillLogin,
  test,
} from "./fixtures";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const row = (page: Page, text: string | RegExp) => page.getByRole("row", { name: text });
const confirm = (page: Page, name: string) =>
  page.getByRole("dialog").getByRole("button", { name, exact: true });

async function takePassword(page: Page, email: string): Promise<string> {
  const dialog = page.getByRole("dialog", { name: `Contraseña temporal de ${email}` });
  const password = await dialog.locator("code").innerText();
  await confirm(page, "Cerrar").click();
  await confirm(page, "Ya la guardé").click();
  await expect(page.getByRole("dialog")).toBeHidden();
  expect(await page.content()).not.toContain(password);
  return password;
}

test("give, change and take away the access of an operator", async ({ page, browser, enter }) => {
  await enter();
  await page.getByRole("link", { name: "Operadores" }).click();
  await expect(page.getByRole("heading", { name: "Operadores", level: 1 })).toBeVisible();
  await expectAccessible(page);

  const email = `op-${Date.now()}@example.com`;
  await button(page, "Agregar operador").click();
  await expectAccessible(page);
  await page.getByLabel("Correo").fill(email);
  await page.getByLabel("Rol", { exact: true }).selectOption({ label: "Lectura" });
  await confirm(page, "Crear operador").click();
  await expect(page.getByText("No se vuelve a mostrar")).toBeVisible();
  const password = await takePassword(page, email);
  await expect(row(page, email)).toContainText("Falta configurar el acceso");

  // With the password, in another browser.
  const other = await (await browser.newContext()).newPage();
  await other.goto("/login");
  await fillLogin(other, { id: "", email, password, secret: null });
  await expect(other.getByText("Paso 1 de 3")).toBeVisible();

  await button(page, `Cambiar rol de ${email}`).click();
  await page.getByLabel("Rol nuevo").selectOption({ label: "Administrador" });
  await expectAccessible(page);
  await confirm(page, "Cambiar rol").click();
  await expect(row(page, email)).toContainText("Administrador");
  await other.goto("/setup");
  await expect(other).toHaveURL(/\/login/);

  await button(page, `Restablecer acceso de ${email}`).click();
  await expectAccessible(page);
  await confirm(page, "Restablecer acceso").click();
  expect(await takePassword(page, email)).not.toBe(password);

  await button(page, `Desactivar a ${email}`).click();
  await expectAccessible(page);
  await confirm(page, "Desactivar operador").click();
  await expect(row(page, email)).toContainText("Desactivado");
  await button(page, `Volver a activar a ${email}`).click();
  await expectAccessible(page);
  await confirm(page, "Activar operador").click();
  await expect(button(page, `Desactivar a ${email}`)).toBeVisible();
  await other.context().close();
});

test("the last administrator stays, and another one can leave", async ({ page, enter }) => {
  const me = await enter();
  // The administrators of the other tests, which have ended.
  const { items } = await (await page.request.get("/api/admin/operators")).json();
  const headers = { Origin: new URL(page.url()).origin };
  const change = (id: string, status: string, expected_status: string) =>
    page.request.patch(`/api/admin/operators/${id}`, {
      headers,
      data: { role: "admin", status, expected_role: "admin", expected_status },
    });
  for (const { id, role, status } of items) {
    if (role !== "admin" || status !== "active" || id === me.id) continue;
    expect((await change(id, "disabled", "active")).status()).toBe(200);
  }
  await page.goto("/operators");
  await expect(page.getByText(`${me.email} es el único administrador activo`)).toBeVisible();
  await expect(button(page, `Desactivar a ${me.email}`)).toHaveAttribute("aria-disabled", "true");
  await expectAccessible(page);
  const rejected = await change(me.id, "disabled", "active");
  expect([rejected.status(), (await rejected.json()).code]).toEqual([409, "LAST_ADMIN"]);

  createAccount("admin", "configured");
  await page.reload();
  await button(page, `Desactivar a ${me.email}`).click();
  await expect(page.getByText("Tu sesión se va a cerrar")).toBeVisible();
  await confirm(page, "Desactivar operador").click();
  await expect(page).toHaveURL(/\/login$/);
});

test("the activity, with its filters", async ({ page, enter }) => {
  const me = await enter();
  const name = `Actividad ${Date.now()}`;
  const id = await createTenant(page, { name });
  await page.request.post(`/api/admin/tenants/${id}/suspend`, {
    headers: { Origin: new URL(page.url()).origin },
    data: { reason: "Falta de pago" },
  });
  await page.goto(`/tenants/${id}`);
  await page.getByRole("link", { name: "Ver la actividad de este comercio" }).click();
  await expect(page.getByLabel("Comercio", { exact: true })).toHaveValue(name);
  const suspended = row(page, /Suspender el comercio/);
  await expect(suspended).toContainText(me.email);
  // The operation ends by itself, and the page follows it.
  await expect(suspended).toContainText("Hecha", { timeout: 15_000 });
  await expect(row(page, /Dar de alta el comercio/)).toContainText("Hecha");
  await expect(page.getByRole("row")).toHaveCount(3);
  await expectAccessible(page);

  await page.getByLabel("Desde el día").fill("2020-01-02");
  await page.getByLabel("Hasta el día").fill("2020-01-03");
  await button(page, "Buscar").click();
  await expect(page.getByText("No hay actividad con estos filtros.")).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("link", { name: "Quitar los filtros" }).click();
  await expect(page).toHaveURL(/\/activity$/);
  await expect(page.getByLabel("Comercio", { exact: true })).toHaveValue("");
  await page.getByLabel("Autor").selectOption(me.email);
  await page.getByLabel("Comercio", { exact: true }).fill(name.toLowerCase());
  await button(page, "Buscar").click();
  await expect(page).toHaveURL(new RegExp(`tenant_id=${id}`));
  await expect(page.getByRole("row")).toHaveCount(3);

  await page.context().clearCookies();
  await enter("read");
  await page.goto(`/activity?actor=${me.email}`);
  await expect(row(page, /Ingresar/)).toContainText("Hecha");
  await page.goto("/operators");
  await expect(row(page, new RegExp(me.email))).toBeVisible();
  await expect(button(page, "Agregar operador")).toBeHidden();
});
