import type { Page } from "@playwright/test";
import { PANEL_URL } from "./environment";
import { createTenant, expect, expectAccessible, test } from "./fixtures";

const rows = (page: Page) => page.getByRole("rowheader");
const unavailable = (code: string) => ({
  status: 503,
  headers: { "X-Correlation-ID": "ref-1" },
  json: { code, detail: "internal text" },
});

test("the filters are kept in the address", async ({ page, enter }) => {
  await enter("admin");
  // A prefix of its own: other tests create tenants in the same platform.
  await createTenant(page, { name: "Filtro Pizzería Ñandú", country: "CL", plan: "pro" });
  await createTenant(page, { name: "Filtro Sushi", country: "CL" });
  await createTenant(page, { name: "Filtro Empanadas", country: "PE" });
  await page.getByRole("link", { name: "Comercios", exact: true }).click();
  await expect(page).toHaveURL("/tenants");
  await expect(page).toHaveTitle("Comercios · Caucio · Panel Admin");

  await page.getByLabel("Nombre").fill("filtro");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL("/tenants?search=filtro");
  await expect(rows(page)).toHaveText(["Filtro Empanadas", "Filtro Sushi", "Filtro Pizzería Ñandú"]);
  await page.getByLabel("País").selectOption("Chile");
  await page.getByLabel("Plan").selectOption("pro");
  await page.getByLabel("Estado").selectOption("Activo");
  await page.getByRole("button", { name: "Buscar" }).click();
  await expect(rows(page)).toHaveText(["Filtro Pizzería Ñandú"]);
  await expect(page.getByRole("status").filter({ hasText: "1 comercio" })).toBeVisible();
  const row = page.getByRole("row", { name: /Ñandú/ });
  for (const text of ["Chile", "pro", "Activo", "0 de 1"]) await expect(row).toContainText(text);
  await expectAccessible(page);

  // The address alone brings the same page back, and going back undoes the filter.
  await page.reload();
  await expect(rows(page)).toHaveText(["Filtro Pizzería Ñandú"]);
  await expect(page.getByLabel("País")).toHaveValue("CL");
  await page.goBack();
  await expect(rows(page)).toHaveCount(3);
  await expect(page.getByLabel("País")).toHaveValue("");

  await page.getByLabel("Nombre").fill("pizzeria ñandu");
  await page.getByRole("button", { name: "Buscar" }).click();
  await expect(rows(page)).toHaveText(["Filtro Pizzería Ñandú"]);
  await page.getByLabel("Nombre").fill("%");
  await page.getByRole("button", { name: "Buscar" }).click();
  await expect(page.getByText("Ningún comercio coincide")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("link", { name: "Quitar los filtros" }).click();
  await expect(page).toHaveURL("/tenants");
  await expect(page.getByLabel("Nombre")).toHaveValue("");
});

test("a platform without tenants, and one that does not answer", async ({ page, enter }) => {
  await enter("read");
  const empty = { items: [], page: 1, page_size: 25, total: 0 };
  await page.route("**/api/admin/tenants?*", (route) => route.fulfill({ json: empty }));
  await page.goto("/tenants");
  await expect(page.getByText("Todavía no hay comercios")).toBeVisible();
  await expectAccessible(page);

  await page.unrouteAll();
  await page.route("**/api/admin/tenants?*", (route) =>
    route.fulfill(unavailable("SERVICE_UNAVAILABLE")),
  );
  await page.route("**/api/admin/plans", (route) =>
    route.fulfill(unavailable("LICENSE_SERVICE_UNAVAILABLE")),
  );
  await page.reload();
  await expect(page.getByText("No se pudieron leer los comercios")).toBeVisible();
  await expect(page.getByText("ref-1")).toBeVisible();
  await expect(page.getByText("Todavía no hay comercios")).toBeHidden();
  await expect(page.getByLabel("Plan")).toHaveAccessibleDescription(/Keygate no respondió/);
  await expectAccessible(page);
  await page.unrouteAll();
  await page.getByRole("button", { name: "Reintentar" }).click();
  await expect(page.getByText("No se pudieron leer los comercios")).toBeHidden();
  await page.getByRole("button", { name: "Volver a pedir los planes" }).click();
  await expect(page.getByLabel("Plan")).toContainText("starter");
});

test("one section down does not hide the others", async ({ page, enter }) => {
  await enter("admin");
  const id = await createTenant(page, {
    name: "Detalle Sur",
    channels: ["rappi", "pedidosya"],
    users: [{ email: "duenia@example.com", role: "admin" }],
  });
  const secret = await page.request.put(
    `/api/admin/tenants/${id}/channels/rappi/source-config`,
    { headers: { Origin: PANEL_URL }, data: { hmac_secret: "test-only-secret" } },
  );
  expect(secret.status(), await secret.text()).toBe(200);

  await page.route("**/license", (route) =>
    route.fulfill(unavailable("LICENSE_SERVICE_UNAVAILABLE")),
  );
  await page.goto(`/tenants/${id}`);
  await expect(page.getByRole("heading", { level: 1, name: "Detalle Sur" })).toBeVisible();
  const section = (name: string) => page.getByRole("region", { name, exact: true });
  await expect(section("Licencia").getByRole("alert")).toContainText("No se pudo leer la licencia");
  await expect(section("Licencia")).not.toContainText("internal text");
  await expect(section("Datos")).toContainText("detalle-sur");
  await expect(section("Canales").getByRole("row", { name: /Rappi/ })).toContainText("Activo");
  await expect(section("Canales").getByRole("row", { name: /PedidosYa/ })).toContainText(
    "Falta el secreto",
  );
  await expect(section("Altas")).toContainText("Terminó bien");
  await expect(section("Referencias en cada servicio")).toContainText("medusa-backend-detalle-sur");
  await expect(section("Salud").getByText("Funciona")).toHaveCount(4);
  await expectAccessible(page);
  await page.unrouteAll();
  await section("Licencia").getByRole("button", { name: "Reintentar" }).click();
  await expect(section("Licencia")).toContainText("2 de 2");
  await expect(section("Licencia")).toContainText("Activa");

  await page.route("**/users", (route) =>
    route.fulfill(unavailable("TENANT_INSTANCE_UNAVAILABLE")),
  );
  await page.getByRole("link", { name: "Usuarios" }).click();
  await expect(page.getByText("No se pudieron leer los usuarios")).toBeVisible();
  await expect(page.getByText("El comercio no tiene usuarios")).toBeHidden();
  await expect(page.getByText(/usuarios en uso/)).toBeHidden();
  await page.unrouteAll();
  await page.getByRole("button", { name: "Reintentar" }).click();
  await expect(page.getByRole("row", { name: /duenia@example.com/ })).toContainText("Administrador");
  await expect(page.getByText("1 de 3 usuarios")).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("link", { name: "Estados de pedido" }).click();
  await expect(page.getByRole("table", { name: "Estados de pedido" })).toContainText("CREATED");
  await expectAccessible(page);
});

test("a reader checks the health", async ({ page, enter }) => {
  await enter("admin");
  const id = await createTenant(page, { name: "Salud Sur" });
  await page.context().clearCookies();
  await enter("read");
  await page.goto(`/tenants/${id}`);
  const health = page.getByRole("region", { name: "Salud" });
  await health.getByRole("button", { name: "Comprobar ahora" }).click();
  await expect(health.getByText("todos los componentes funcionan")).toBeVisible();

  const now = new Date().toISOString();
  await page.route("**/health-checks", (route) =>
    route.fulfill({
      json: {
        items: ["keygate", "convoy", "n8n", "medusa"].map((component) => ({
          component,
          status: component === "convoy" ? "unhealthy" : "healthy",
          checked_at: now,
          latency_ms: 7,
          error_code: component === "convoy" ? "CONVOY_UNAVAILABLE" : null,
        })),
      },
    }),
  );
  await health.getByRole("button", { name: "Comprobar ahora" }).click();
  await expect(health.getByText(/Con fallas: Convoy/)).toBeVisible();
  await expect(health.getByRole("row", { name: /Convoy/ })).toContainText("Con fallas");
  await expectAccessible(page);
});

test("an address that is not of a tenant", async ({ page, enter }) => {
  await enter("read");
  for (const id of ["6a0f4b3e-4a43-4c39-9d0e-0b7a3b1f0c11", "otro"]) {
    await page.goto(`/tenants/${id}`);
    await expect(page.getByRole("heading", { name: "No se encontró el comercio" })).toBeVisible();
  }
  await expectAccessible(page);
  await page.getByRole("link", { name: "Volver a los comercios" }).click();
  await expect(page).toHaveURL("/tenants");
});
