import type { Page } from "@playwright/test";
import { createTenant, expect, expectAccessible, test } from "./fixtures";

const section = (page: Page, name: string) => page.getByRole("region", { name, exact: true });
const action = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

async function suspend(page: Page, tenant: string, reason: string) {
  await action(page, "Suspender").click();
  await page.getByLabel("Motivo").fill(reason);
  await page.getByLabel(/^Para confirmar/).fill(tenant);
  await action(page, "Suspender comercio").click();
}

test("suspend and reactivate, without reloading", async ({ page, enter }) => {
  const account = await enter();
  const id = await createTenant(page, { name: "Licencia lento" });
  await page.goto(`/tenants/${id}`);
  await page.getByRole("link", { name: "Licencia" }).click();
  await action(page, "Suspender").click();
  await expectAccessible(page);
  await action(page, "Suspender comercio").click();
  await expect(page.getByText("Escribí al menos 3 caracteres.")).toBeVisible();
  await expect(page.getByText(/No coincide con el nombre/)).toBeVisible();
  await action(page, "Cancelar").click();
  await expect(page.getByText("Activo", { exact: true })).toBeVisible();

  await suspend(page, "Licencia lento", "Falta de pago");
  const progress = section(page, "Avance de la operación");
  // It may wait for what another test asked: the API does one task at a time.
  await expect(progress.getByRole("status").first()).toContainText(/En curso: [1-4] de 5/, {
    timeout: 15_000,
  });
  await expect(page.getByText("Suspendiendo", { exact: true })).toBeVisible();
  await expect(action(page, "Suspender")).toHaveAttribute("aria-disabled", "true");
  await expect(progress).toContainText("La suspensión terminó bien", { timeout: 15_000 });
  await expect(page.getByText("Suspendido", { exact: true })).toBeVisible();
  await expect(section(page, "Licencia")).toContainText("Suspendida");
  const history = section(page, "Historial");
  const last = history.getByRole("row").nth(1);
  await expect(last).toContainText("Terminó bien");
  await expect(last).toContainText("Falta de pago");
  await expect(last).toContainText(account.email);
  await expectAccessible(page);

  await action(page, "Reactivar").click();
  await expectAccessible(page);
  await action(page, "Reactivar comercio").click();
  await expect(progress).toContainText("La reactivación terminó bien", { timeout: 15_000 });
  await expect(progress.getByRole("listitem")).toHaveCount(6);
  await expect(page.getByText("Activo", { exact: true })).toBeVisible();
  await expect(action(page, "Suspender")).not.toHaveAttribute("aria-disabled");
  await expect(history.getByRole("row", { name: /Reactivación/ })).toHaveCount(2);
});

test("an operation that ends incomplete can be retried", async ({ page, enter }) => {
  await enter();
  const id = await createTenant(page, { name: "Licencia incompleto" });
  await page.goto(`/tenants/${id}/license`);
  await suspend(page, "Licencia incompleto", "Falta de pago");
  const progress = section(page, "Avance de la operación");
  await expect(progress).toContainText("La suspensión quedó incompleta", { timeout: 15_000 });
  const failed = progress.getByRole("listitem").filter({ hasText: "Falló" });
  await expect(failed).toHaveCount(1);
  await expect(failed).toContainText("n8n no respondió");
  await expect(progress).not.toContainText("internal text");
  await expect(page.getByText(/Hay una operación sin terminar/)).toBeVisible();
  await expectAccessible(page);

  await page.reload();
  await action(page, "Reintentar lo que falta").click();
  await expect(progress).toContainText("La suspensión terminó bien", { timeout: 15_000 });
  await expect(section(page, "Historial")).toContainText("Falló: Desactivar los flujos en n8n");
  await expect(action(page, "Reactivar")).toBeVisible();
});

test("a plan that is too small changes nothing", async ({ page, enter }) => {
  await enter();
  const channels = ["rappi", "glovo", "cabify", "pedidosya"];
  const id = await createTenant(page, { name: "Plan grande", plan: "pro", channels });
  await page.goto(`/tenants/${id}/license`);
  await action(page, "Cambiar plan").click();
  await page.getByLabel("Plan nuevo").selectOption("starter");
  await expect(page.getByText(/permite 2 y el comercio usa 4. Hay que desactivar 2/)).toBeVisible();
  await action(page, "Guardar plan").click();
  await expectAccessible(page);
  await action(page, "Cancelar").click();
  await expect(section(page, "Licencia")).toContainText("4 de 5");

  const other = await createTenant(page, { name: "Plan chico" });
  await page.goto(`/tenants/${other}/license`);
  await action(page, "Cambiar plan").click();
  await page.getByLabel("Plan nuevo").selectOption("pro");
  await action(page, "Guardar plan").click();
  await expect(section(page, "Licencia")).toContainText("1 de 5");
  await expect(action(page, "Cambiar plan")).toBeFocused();
  await expect(section(page, "Historial")).toContainText("De starter a pro");
});

test("differences with Keygate, and a provisioning that did not end", async ({ page, enter }) => {
  await enter();
  const id = await createTenant(page, { name: "Con diferencias" });
  await page.route(`**/api/admin/tenants/${id}/license`, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.license.status = "revoked";
    body.mismatches = ["license_status"];
    await route.fulfill({ response, json: body });
  });
  await page.goto(`/tenants/${id}/license`);
  await expect(page.getByText("Hay diferencias con Keygate")).toBeVisible();
  await expect(section(page, "Licencia")).toContainText("Revocada");
  await expectAccessible(page);

  const response = await page.request.post("/api/admin/tenants", {
    headers: { Origin: new URL(page.url()).origin, "Idempotency-Key": crypto.randomUUID() },
    data: { name: "Licencia con falla", country_code: "AR", plan_code: "starter", channels: ["rappi"] },
  });
  const { tenant_id: failed } = await response.json();
  await page.goto(`/tenants/${failed}/license`);
  await expect(page.getByText(/cuando el alta termina bien/)).toBeVisible();
  await expect(action(page, "Suspender")).toBeHidden();
});

test("who can only read sees the license without the actions", async ({ page, enter }) => {
  await enter();
  const id = await createTenant(page, { name: "Licencia leída" });
  await page.context().clearCookies();
  await enter("read");
  await page.goto(`/tenants/${id}/license`);
  await expect(section(page, "Historial")).toContainText("Emisión");
  await expect(section(page, "Licencia")).toContainText("1 de 2");
  await expect(action(page, "Suspender")).toBeHidden();
  await expectAccessible(page);
});
