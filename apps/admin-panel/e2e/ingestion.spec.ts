import type { Page } from "@playwright/test";
import { createTenant, expect, expectAccessible, test } from "./fixtures";

const section = (page: Page, name: string) => page.getByRole("region", { name, exact: true });
const update = (page: Page) => page.getByRole("button", { name: "Actualizar" }).click();

test("find the problems of the orders that came in", async ({ page, enter }) => {
  await enter("admin");
  // The API of these tests gives orders to who has this name.
  const id = await createTenant(page, { name: "Con pedidos", channels: ["rappi", "pedidosya"] });
  await page.context().clearCookies();
  await enter("read");
  await page.goto(`/tenants/${id}`);
  await page.getByRole("link", { name: "Entrada de pedidos" }).click();
  const counts = section(page, "Cantidades por canal");
  const rappi = counts.getByRole("row", { name: /Rappi/ });
  await expect(rappi.getByRole("cell")).toHaveText(["55", "52", "1", "1"]);
  const alerts = section(page, "Estados sin reconocer");
  await expect(alerts.getByRole("row", { name: /en_camino_al_local/ })).toHaveCount(2);
  const list = section(page, "Entregas");
  await expect(list.getByRole("row")).toHaveCount(51);
  await expectAccessible(page);
  await expect(page.locator("body")).not.toContainText("ana@example.com");
  await expect(page.locator("body")).not.toContainText("internal text");

  for (const rows of [51, 11]) {
    await list.getByRole("button", { name: "Siguiente" }).click();
    await expect(list.getByRole("row")).toHaveCount(rows);
  }
  await expect(list.getByRole("button", { name: "Siguiente" })).toBeHidden();

  await page.getByLabel("Período").selectOption({ label: "Últimos 7 días" });
  await page.getByLabel("Canal", { exact: true }).selectOption({ label: "Rappi" });
  await page.getByLabel("Resultado", { exact: true }).selectOption({ label: "Fallido" });
  await update(page);
  await expect(page).toHaveURL(/period=week&channel=rappi&status=failed/);
  await expect(rappi.getByRole("cell")).toHaveText(["56", "53", "1", "1"]);
  await expect(counts.getByRole("row", { name: /PedidosYa/ })).toBeHidden();
  await expect(list.getByRole("row")).toHaveCount(2);
  await expect(list.getByRole("row", { name: /Fallido/ })).toContainText("5");
  await expect(alerts.getByRole("row", { name: /en_camino_al_local/ })).toHaveCount(1);
  await page.goBack();
  await expect(page.getByLabel("Período")).toHaveValue("day");
  await expect(list.getByRole("row")).toHaveCount(51);
});

test("counts that are not complete, and Convoy down", async ({ page, enter }) => {
  await enter("admin");
  const id = await createTenant(page, { name: "Muchos pedidos" });
  await page.route("**/webhook-metrics?*", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    for (const item of body.items) item.truncated = true;
    await route.fulfill({ response, json: body });
  });
  await page.goto(`/tenants/${id}/ingestion`);
  await expect(page.getByText("Las cantidades están incompletas")).toBeVisible();
  await expect(page.getByRole("cell", { name: "55 o más" })).toBeVisible();
  await expectAccessible(page);

  await page.unrouteAll();
  await page.route("**/webhook-*", (route) =>
    route.fulfill({ status: 503, json: { code: "CONVOY_UNAVAILABLE", detail: "internal text" } }),
  );
  await update(page);
  const counts = section(page, "Cantidades por canal");
  await expect(counts.getByText(/Convoy no respondió/)).toBeVisible();
  await expect(counts.getByRole("table")).toBeHidden();
  await expect(section(page, "Entregas").getByRole("table")).toBeHidden();
  await expect(page.getByText("en_camino_al_local")).toBeVisible();
  await expectAccessible(page);
  await page.unrouteAll();
  await counts.getByRole("button", { name: "Reintentar" }).click();
  await expect(counts.getByRole("row", { name: /Rappi/ })).toBeVisible();
});
