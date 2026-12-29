import type { Page } from "@playwright/test";
import { expect, expectAccessible, notice, order, test } from "./fixtures";
import type { Merchant } from "./server";

type SetMerchant = (values: Partial<Merchant>) => Promise<Merchant>;

const arrivals = (page: Page) => page.getByRole("status").filter({ has: page.getByRole("button", { name: "Cerrar" }) });
const section = (page: Page, name: string) =>
  page.getByRole("navigation").getByRole("link", { name, exact: true });

/** As if they had just arrived, over the ones that are already there. */
async function arrive(setMerchant: SetMerchant, slug: string, id: string, ...fresh: ReturnType<typeof notice>[]) {
  const { notices } = await setMerchant({ slug });
  await setMerchant({ slug, notices: { ...notices, [id]: [...fresh, ...(notices[id] ?? [])] } });
}

/** Counts the times that it sounds, and still lets the browser decide. */
async function listen(page: Page) {
  await page.addInitScript(() => {
    const play = HTMLMediaElement.prototype.play;
    const heard = window as unknown as { heard: string[] };
    heard.heard = [];
    HTMLMediaElement.prototype.play = function () {
      const result = play.call(this);
      result.then(() => heard.heard.push("ok"), (error) => heard.heard.push(error.name));
      return result;
    };
  });
  return () => page.evaluate(() => (window as unknown as { heard: string[] }).heard);
}

test("a new order is told in any screen, and opens", async ({ page, enter, setMerchant }) => {
  const one = order({ reference: "R-77" });
  const { merchant, me } = await enter({ role: "write" }, { merchant: { orders: [one] } });
  await expect(section(page, "Avisos")).toBeVisible();
  // It was there before the notice, so that a screen reader tells it.
  await expect(page.locator('[role="status"][aria-live="polite"]').last()).toBeAttached();
  await arrive(setMerchant, merchant.slug, me.id, notice({ order_id: one.id, order_reference: "R-77" }));
  await expect(arrivals(page)).toContainText("Pedido nuevo R-77 de Rappi");
  await expect(arrivals(page)).toHaveAttribute("aria-live", "polite");
  await expect(section(page, "Avisos (1)")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Ver pedido" }).click();
  await expect(page).toHaveURL(`/${merchant.slug}/orders/${one.id}`);
  await expect(section(page, "Avisos")).toBeVisible();
  await expect(arrivals(page)).toHaveCount(0);
  expect((await setMerchant({ slug: merchant.slug })).notices[me.id]?.[0]?.read).toBe(true);
});

test("several are only one, and each one stays in the list", async ({ page, enter, setMerchant }) => {
  const { merchant, me } = await enter();
  await expect(section(page, "Avisos")).toBeVisible();
  const many = Array.from({ length: 12 }, (_, n) => notice({ order_id: `o${n}`, order_reference: `R-${n}` }));
  await arrive(setMerchant, merchant.slug, me.id, ...many);
  await expect(arrivals(page)).toContainText("12 avisos nuevos");
  await page.getByRole("button", { name: "Ver avisos" }).click();
  await expect(page.getByRole("listitem")).toHaveCount(12);
  await expect(section(page, "Avisos (12)")).toBeVisible();
  await expect(arrivals(page)).toHaveCount(0);
});

test("what was waiting is only in the counter", async ({ page, enter, setMerchant }) => {
  const heard = await listen(page);
  const { merchant, me } = await enter({ role: "write" });
  await setMerchant({ slug: merchant.slug, preferences: { [me.id]: { email_enabled: false, sound_enabled: true } } });
  await arrive(setMerchant, merchant.slug, me.id, ...Array.from({ length: 120 }, () => notice()));
  await page.reload();
  await expect(section(page, "Avisos (99+)")).toBeVisible();
  await page.waitForTimeout(3500);
  await expect(arrivals(page)).toHaveCount(0);
  expect(await heard()).toEqual([]);
  // One that somebody already read, as the cancellation by the same person.
  await arrive(setMerchant, merchant.slug, me.id, notice({ type: "order.cancelled", read: true }));
  await page.waitForTimeout(3500);
  await expect(arrivals(page)).toHaveCount(0);
  expect(await heard()).toEqual([]);
});

test("the list, page by page", async ({ page, enter, setMerchant }) => {
  const { merchant, me } = await enter({}, { screen: "notices" });
  await expect(page.getByText("Todavía no hay avisos.")).toBeVisible();
  await expectAccessible(page);
  const failure = notice({
    type: "ingestion.failed", order_reference: null, reason: "DELIVERY_EXHAUSTED", count: 4,
  });
  const old = Array.from({ length: 70 }, (_, n) => notice({ order_id: `o${n}`, order_reference: `R-${n}` }));
  await arrive(setMerchant, merchant.slug, me.id, failure, ...old);
  await page.getByRole("button", { name: "Cerrar" }).click();
  const first = page.getByRole("listitem").first();
  await expect(first).toContainText("No pudimos recibir novedades de Rappi");
  await expect(first).toContainText("Pasó con 4 novedades.");
  await expect(first).toContainText("Revisá en Rappi si falta algún pedido");
  await expectAccessible(page);
  await first.getByRole("button", { name: "Marcar como leído" }).click();
  await expect(first.getByRole("button")).toHaveCount(0);
  await expect(section(page, "Avisos (70)")).toBeVisible();
  await page.getByRole("listitem").nth(20).hover();
  await expect(async () => {
    await page.mouse.wheel(0, 4000);
    await expect(page.getByText("Pedido nuevo R-69 de Rappi")).toBeVisible({ timeout: 500 });
  }).toPass();
  await page.getByRole("button", { name: "Marcar todos como leídos" }).click();
  await expect(section(page, "Avisos")).toBeVisible();
  await expect(page.getByText("Sin leer")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Marcar todos como leídos" })).toHaveCount(0);
});

test("the list says when it could not load or change", async ({ page, enter, setMerchant }) => {
  const { merchant, me } = await enter();
  await arrive(setMerchant, merchant.slug, me.id, notice({ type: "ingestion.failed", reason: "OTHER", count: 1 }));
  await page.route("**/notices?*", (route) => route.fulfill({ status: 500, json: { code: "INTERNAL_ERROR", message: "x" } }));
  await page.goto(`/${merchant.slug}/notices`);
  await expect(page.getByText("No se pudieron cargar los avisos")).toBeVisible();
  await expect(page.getByText("Todavía no hay avisos.")).toHaveCount(0);
  await page.unroute("**/notices?*");
  await page.getByRole("button", { name: "Reintentar" }).click();
  await expect(page.getByRole("listitem")).toHaveCount(1);
  await page.route("**/notices/read", (route) => route.fulfill({ status: 500, json: { code: "INTERNAL_ERROR", message: "x" } }));
  await page.getByRole("button", { name: "Marcar como leído" }).click();
  await expect(page.getByText("No se pudo marcar como leído")).toBeVisible();
  await expect(page.getByText("Sin leer")).toBeVisible();
  await page.unroute("**/notices/read");
  await page.getByRole("button", { name: "Reintentar" }).click();
  await expect(page.getByText("Sin leer")).toHaveCount(0);
});

test("it only sounds for who turned it on, also from another tab", async ({ page, enter, setMerchant }) => {
  const heard = await listen(page);
  const { merchant, me } = await enter({ role: "write" });
  const [email, sound] = [page.getByRole("checkbox", { name: /correo/ }), page.getByRole("checkbox", { name: "Que suenen al llegar" })];
  await expect(email).not.toBeChecked();
  await expect(sound).not.toBeChecked();
  await arrive(setMerchant, merchant.slug, me.id, notice());
  await expect(arrivals(page)).toBeVisible();
  expect(await heard()).toEqual([]);
  // Turning it on lets the person hear it.
  await sound.click();
  await expect(sound).toBeChecked();
  await expect.poll(heard).toEqual(["ok"]);
  await page.getByRole("button", { name: "Probar el sonido" }).click();
  await expect.poll(heard).toEqual(["ok", "ok"]);
  await email.click();
  await expect(email).toBeChecked();
  await expectAccessible(page);
  expect((await setMerchant({ slug: merchant.slug })).preferences[me.id]).toEqual({ email_enabled: true, sound_enabled: true });

  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { get: () => "hidden" });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  // Several at the same time sound once.
  await arrive(setMerchant, merchant.slug, me.id, notice(), notice());
  await expect.poll(heard).toEqual(["ok", "ok", "ok"]);
  // A cut while nobody looks does not stop it for ever.
  await setMerchant({ slug: merchant.slug, down: true });
  await page.waitForTimeout(4000);
  await setMerchant({ slug: merchant.slug, down: false });
  await arrive(setMerchant, merchant.slug, me.id, notice());
  await expect.poll(heard, { timeout: 25_000 }).toEqual(["ok", "ok", "ok", "ok"]);
});

test("a preference that was not saved stays as it was", async ({ page, enter }) => {
  await enter();
  const sound = page.getByRole("checkbox", { name: "Que suenen al llegar" });
  await expect(sound).toBeVisible();
  await page.route("**/me/preferences", (route) => route.fulfill({ status: 500, json: { code: "INTERNAL_ERROR", message: "x" } }));
  await sound.click();
  await expect(page.getByText("No se pudo guardar el cambio")).toBeVisible();
  await expect(sound).not.toBeChecked();
});

test("who can only read has none", async ({ page, enter }) => {
  const asked: string[] = [];
  page.on("request", (request) => {
    if (/notices|preferences/.test(request.url()) && request.url().includes("/api/")) asked.push(request.url());
  });
  const { merchant } = await enter({ role: "read" });
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await expect(page.getByRole("navigation").getByRole("link")).toHaveCount(3);
  await page.goto(`/${merchant.slug}/notices`);
  await expect(page).toHaveURL(`/${merchant.slug}/orders`);
  expect(asked).toEqual([]);
});
