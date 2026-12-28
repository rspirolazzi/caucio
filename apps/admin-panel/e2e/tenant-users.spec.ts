import type { Page } from "@playwright/test";
import { createTenant, expect, expectAccessible, test } from "./fixtures";

const action = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const row = (page: Page, email: string) => page.getByRole("row", { name: new RegExp(email) });
const confirm = (page: Page, name: string) =>
  page.getByRole("dialog").getByRole("button", { name, exact: true });

async function add(page: Page, email: string, role: string) {
  await action(page, "Agregar usuario").click();
  await page.getByLabel("Correo").fill(email);
  await page.getByLabel("Rol", { exact: true }).selectOption({ label: role });
  await confirm(page, "Crear usuario").click();
}

/** Reads the password and leaves. */
async function takePassword(page: Page, email: string): Promise<string> {
  const dialog = page.getByRole("dialog", { name: `Contraseña temporal de ${email}` });
  const password = await dialog.locator("code").innerText();
  expect(password).toMatch(/^\w{16}$/);
  await confirm(page, "Cerrar").click();
  await confirm(page, "Ya la guardé").click();
  await expect(page.getByRole("dialog")).toBeHidden();
  expect(await page.content()).not.toContain(password);
  return password;
}

test("give, change and revoke the access of the users", async ({ page, enter }) => {
  await enter();
  const id = await createTenant(page, {
    name: "Usuarios Sur",
    users: [{ email: "duenia@example.com", role: "admin" }],
  });
  await page.goto(`/tenants/${id}`);
  await page.getByRole("link", { name: "Usuarios" }).click();
  await expect(row(page, "duenia@example.com")).toContainText("Falta cambiar");
  await expectAccessible(page);

  await action(page, "Agregar usuario").click();
  await expectAccessible(page);
  await confirm(page, "Cancelar").click();
  await add(page, "ana@example.com", "Escritura");
  await expect(page.getByText("No se vuelve a mostrar")).toBeVisible();
  await expectAccessible(page);
  // Escape does not lose it: it asks first.
  await page.keyboard.press("Escape");
  await expect(page.getByText("Al cerrar no se puede recuperar")).toBeVisible();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  const first = await takePassword(page, "ana@example.com");
  await add(page, "beto@example.com", "Lectura");
  await takePassword(page, "beto@example.com");
  await expect(page.getByText("3 de 3 usuarios")).toBeVisible();
  await expect(action(page, "Agregar usuario")).toHaveAttribute("aria-disabled", "true");

  await action(page, "Nueva contraseña temporal para ana@example.com").click();
  await expectAccessible(page);
  await confirm(page, "Generar contraseña").click();
  expect(await takePassword(page, "ana@example.com")).not.toBe(first);

  await action(page, "Cambiar rol de ana@example.com").click();
  await page.getByLabel("Rol nuevo").selectOption({ label: "Lectura" });
  await expectAccessible(page);
  await confirm(page, "Cambiar rol").click();
  await expect(row(page, "ana@example.com")).toContainText("Lectura");

  await action(page, "Revocar duenia@example.com").click();
  await expect(page.getByText(/Es el único administrador/)).toBeVisible();
  await expectAccessible(page);
  await confirm(page, "Revocar usuario").click();
  await expect(row(page, "duenia@example.com")).toContainText("Revocado");
  await expect(row(page, "beto@example.com")).toContainText("Falta cambiar");
  await expect(page.getByText("2 de 3 usuarios")).toBeVisible();
  await expectAccessible(page);

  await add(page, "duenia@example.com", "Administrador");
  await takePassword(page, "duenia@example.com");
  await expect(row(page, "duenia@example.com")).toHaveCount(1);
  await expect(row(page, "duenia@example.com")).toContainText("Falta cambiar");
});

test("the users of a suspended tenant, and who can only read", async ({ page, enter }) => {
  await enter();
  const id = await createTenant(page, {
    name: "Usuarios leídos",
    users: [{ email: "duenia@example.com", role: "admin" }],
  });
  await page.request.post(`/api/admin/tenants/${id}/suspend`, {
    headers: { Origin: new URL(page.url()).origin },
    data: { reason: "Falta de pago" },
  });
  await page.goto(`/tenants/${id}/users`);
  await expect(page.getByText(/Reactivalo para cambiar sus usuarios/)).toBeVisible({
    timeout: 15_000,
  });
  await expect(action(page, "Agregar usuario")).toHaveAttribute("aria-disabled", "true");
  await expectAccessible(page);
  await page.context().clearCookies();
  await enter("read");
  await page.goto(`/tenants/${id}/users`);
  await expect(row(page, "duenia@example.com")).toContainText("Administrador");
  await expect(action(page, "Agregar usuario")).toBeHidden();
  await expectAccessible(page);
});
