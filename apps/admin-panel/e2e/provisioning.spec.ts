import type { Page } from "@playwright/test";
import { createTenant, expect, expectAccessible, test } from "./fixtures";

async function fill(page: Page, name: string) {
  await page.getByLabel("Nombre").fill(name);
  await page.getByLabel("País").selectOption("AR");
  await page.getByLabel("Plan").selectOption("starter");
  await page.getByLabel("Rappi").check();
}

const send = (page: Page) => page.getByRole("button", { name: "Dar de alta" });
const section = (page: Page, name: string) => page.getByRole("region", { name, exact: true });

async function countOf(page: Page, name: string): Promise<number> {
  const response = await page.request.get("/api/admin/tenants", { params: { search: name } });
  return (await response.json()).total;
}

test("from the form to an active tenant, without reloading", async ({ page, enter }) => {
  await enter();
  await page.goto("/tenants");
  await page.getByRole("link", { name: "Dar de alta un comercio" }).click();
  await expect(page).toHaveURL("/tenants/new");
  let requests = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/admin/tenants")) requests += 1;
  });
  await fill(page, "Alta lento");
  await page.getByLabel("PedidosYa").check();
  await page.getByLabel("Glovo").check();
  await expect(page.getByText(/El plan starter permite 2 y elegiste 3/)).toBeVisible();
  await expectAccessible(page);
  await send(page).click();
  expect(requests).toBe(0);
  await page.getByLabel("Glovo").uncheck();
  await page.getByRole("button", { name: "Agregar usuario" }).click();
  await page.getByLabel("Correo del usuario 1").fill("duenia@example.com");
  await send(page).dblclick();

  await expect(page).toHaveURL(/\/tenants\/[0-9a-f-]{36}$/);
  const progress = section(page, "Avance del alta");
  const seen = new Set<string>();
  await expect
    .poll(async () => {
      const text = (await progress.getByRole("status").first().textContent()) ?? "";
      seen.add(text);
      return text;
    }, { timeout: 25_000 })
    .toContain("El alta terminó bien");
  expect([...seen].filter((text) => /^Paso \d+ de 19/.test(text)).length).toBeGreaterThan(1);
  await expect(progress.getByRole("listitem")).toHaveCount(19);
  await expect(progress.getByRole("listitem").filter({ hasText: "Listo" })).toHaveCount(19);
  await expect(page.getByText("Activo", { exact: true })).toBeVisible();
  await expect(section(page, "Altas")).toContainText("Terminó bien");
  await expectAccessible(page);
  expect(requests).toBe(1);
  expect(await countOf(page, "Alta lento")).toBe(1);
  await page.getByRole("link", { name: "Usuarios" }).click();
  await expect(page.getByRole("row", { name: /duenia@example.com/ })).toBeVisible();
});

test("a lost answer does not create two tenants", async ({ page, enter }) => {
  await enter();
  await page.goto("/tenants/new");
  await fill(page, "Alta cortada");
  // It reaches the platform, and the connection is cut before the answer.
  await page.route(
    "**/api/admin/tenants",
    async (route) => {
      await route.fetch();
      await route.abort();
    },
    { times: 1 },
  );
  await send(page).click();
  await expect(page.getByRole("alert").filter({ hasText: "No hubo respuesta" })).toBeVisible();
  expect(await countOf(page, "Alta cortada")).toBe(1);
  await expect(page.getByLabel("Nombre")).toHaveValue("Alta cortada");
  await send(page).click();
  await expect(page.getByRole("heading", { level: 1, name: "Alta cortada" })).toBeVisible();
  expect(await countOf(page, "Alta cortada")).toBe(1);

  await page.goto("/tenants/new");
  await fill(page, "Alta Cortada");
  await send(page).click();
  await expect(page.getByText("Ya hay un comercio con ese nombre. Usá otro.")).toBeVisible();
  await expectAccessible(page);
});

test("a provisioning that fails can be retried", async ({ page, enter }) => {
  await enter();
  await page.goto("/tenants/new");
  await fill(page, "Alta con falla");
  await send(page).click();
  const progress = section(page, "Avance del alta");
  await expect(progress.getByRole("alert")).toContainText(
    "El alta falló en el paso: Crear la base de datos",
    { timeout: 20_000 },
  );
  await expect(progress).toContainText("PostgreSQL no respondió");
  await expect(progress).not.toContainText("internal text");
  await expect(page.getByText("Alta fallida")).toBeVisible();
  await expect(page.getByRole("button", { name: "Cambiar nombre" })).toBeHidden();
  const retry = progress.getByRole("button", { name: "Reintentar el alta" });
  await expect(retry).toBeVisible({ timeout: 15_000 });
  await expectAccessible(page);
  await retry.click();
  await expect(progress).toContainText("El alta terminó bien", { timeout: 20_000 });
  await expect(page.getByText("Activo", { exact: true })).toBeVisible();
  await expect(section(page, "Altas").getByRole("rowheader")).toHaveCount(2);
});

test("the name changes everywhere, and a change of somebody else is not overwritten", async ({
  page,
  enter,
}) => {
  await enter();
  const id = await createTenant(page, { name: "Nombre Viejo" });
  await page.goto(`/tenants/${id}`);
  await page.getByRole("button", { name: "Cambiar nombre" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Nombre nuevo").fill("Nombre Nuevo");
  await expectAccessible(page);

  const other = await page.request.patch(`/api/admin/tenants/${id}`, {
    headers: { Origin: new URL(page.url()).origin },
    data: { name: "Nombre Ajeno", expected_name: "Nombre Viejo" },
  });
  expect(other.status(), await other.text()).toBe(200);
  await dialog.getByRole("button", { name: "Guardar nombre" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Los datos cambiaron");
  await expect(dialog).toContainText("Nombre actual: Nombre Ajeno");
  await dialog.getByRole("button", { name: "Guardar nombre" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("heading", { level: 1, name: "Nombre Nuevo" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Cambiar nombre" })).toBeFocused();
  await expect(section(page, "Datos")).toContainText("nombre-viejo");
  await page.getByRole("link", { name: "Volver a los comercios" }).click();
  await expect(page.getByRole("link", { name: "Nombre Nuevo" })).toBeVisible();
});

test("who can only read has no actions", async ({ page, enter }) => {
  await enter("read");
  await page.goto("/tenants");
  await expect(page.getByRole("heading", { name: "Comercios" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Dar de alta un comercio" })).toBeHidden();
  await page.goto("/tenants/new");
  await expect(page.getByText("Tu rol no permite esta acción")).toBeVisible();
  await expectAccessible(page);
});
