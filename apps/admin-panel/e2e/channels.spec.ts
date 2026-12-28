import type { Page } from "@playwright/test";
import { createTenant, expect, expectAccessible, test } from "./fixtures";

const action = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const card = (page: Page, name: string) => page.getByRole("article", { name, exact: true });
const confirm = (page: Page, name: string) =>
  page.getByRole("dialog").getByRole("button", { name, exact: true });

async function add(page: Page, channel: string) {
  await action(page, "Agregar canal").click();
  await page.getByRole("dialog").getByLabel("Canal").selectOption(channel);
  await confirm(page, "Agregar canal").click();
}

async function loadSecret(page: Page, channel: string, secret: string) {
  await action(page, `Cargar secreto de ${channel}`).click();
  await page.getByLabel("Secreto nuevo").fill(secret);
  await confirm(page, "Guardar secreto").click();
}

test("add a channel, load its secret, disable it and remove it", async ({ page, enter }) => {
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await enter();
  const id = await createTenant(page, { name: "Canales lento" });
  await page.goto(`/tenants/${id}`);
  await page.getByRole("link", { name: "Canales" }).click();
  await expect(card(page, "Rappi")).toContainText("Falta el secreto");
  await expectAccessible(page);

  await action(page, "Agregar canal").click();
  await expectAccessible(page);
  await confirm(page, "Cancelar").click();
  await add(page, "Glovo");
  const glovo = card(page, "Glovo");
  await expect(glovo).toContainText("En preparación");
  await expect(action(page, "Cargar secreto de Glovo")).toBeHidden();
  await expect(page.getByText(/Glovo se agregó/)).toBeVisible({ timeout: 15_000 });
  await expect(glovo).toContainText("Falta el secreto");
  await action(page, "Copiar dirección de Glovo").click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(
    /\/webhooks\/canales-lento[^/]*\/glovo$/,
  );
  // With two channels, the plan has no more room.
  await expect(action(page, "Agregar canal")).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByText(/El plan starter permite 2 canales/)).toBeVisible();

  await action(page, "Cargar secreto de Glovo").click();
  await expectAccessible(page);
  await confirm(page, "Cancelar").click();
  await loadSecret(page, "Glovo", "glovo-top-secret");
  await expect(glovo).toContainText("Activo");
  expect(await page.content()).not.toContain("glovo-top-secret");

  await action(page, "Desactivar Glovo").click();
  await expectAccessible(page);
  await confirm(page, "Desactivar Glovo").click();
  await expect(glovo).toContainText("Desactivado");
  await action(page, "Activar Glovo").click();
  await expect(glovo).toContainText("Activo");

  await page.route("**/removal-impact", (route) =>
    route.fulfill({ json: { pending_deliveries: 3 } }),
  );
  await action(page, "Quitar Glovo").click();
  await expect(page.getByText(/Hay 3 pedidos sin entregar/)).toBeVisible();
  await expectAccessible(page);
  await confirm(page, "Quitar Glovo").click();
  await expect(glovo).toContainText("Quitándose");
  await expect(page.getByText("Glovo se quitó.")).toBeVisible({ timeout: 15_000 });
  await expect(glovo).toBeHidden();
  await expect(card(page, "Rappi")).toBeVisible();
  await expect(page.getByRole("row", { name: /Glovo/ })).toHaveCount(2);
  await expectAccessible(page);

  await action(page, "Quitar Rappi").click();
  await expect(page.getByText(/Rappi es el único canal/)).toBeVisible();
});

test("what a service left half done is retried", async ({ page, enter }) => {
  await enter();
  const id = await createTenant(page, { name: "Canales incompleto" });
  await page.goto(`/tenants/${id}/channels`);
  await add(page, "Cabify");
  const cabify = card(page, "Cabify");
  await expect(cabify).toContainText("El canal no se terminó de agregar", { timeout: 15_000 });
  await expect(cabify).toContainText("Convoy no respondió");
  await expect(cabify).not.toContainText("internal text");
  await expectAccessible(page);
  await page.reload();
  await action(page, "Reintentar agregar Cabify").click();
  await expect(page.getByText(/Cabify se agregó/)).toBeVisible({ timeout: 15_000 });

  await action(page, "Quitar Cabify").click();
  await expect(page.getByText("No hay pedidos sin entregar.")).toBeVisible();
  await confirm(page, "Quitar Cabify").click();
  await expect(cabify).toContainText("El canal no se terminó de quitar", { timeout: 15_000 });
  await action(page, "Reintentar quitar Cabify").click();
  await expect(page.getByText("Cabify se quitó.")).toBeVisible({ timeout: 15_000 });
});

test("a suspended tenant, and who can only read", async ({ page, enter }) => {
  await enter();
  const id = await createTenant(page, { name: "Canales leídos" });
  await page.request.post(`/api/admin/tenants/${id}/suspend`, {
    headers: { Origin: new URL(page.url()).origin },
    data: { reason: "Falta de pago" },
  });
  await page.goto(`/tenants/${id}/channels`);
  await expect(page.getByText(/Reactivalo para cambiar sus canales/)).toBeVisible({ timeout: 15_000 });
  await expect(action(page, "Quitar Rappi")).toHaveAttribute("aria-disabled", "true");
  await expectAccessible(page);
  await page.context().clearCookies();
  await enter("read");
  await page.goto(`/tenants/${id}/channels`);
  await expect(card(page, "Rappi")).toContainText("Falta el secreto");
  await expect(action(page, "Agregar canal")).toBeHidden();
  await expectAccessible(page);
});
