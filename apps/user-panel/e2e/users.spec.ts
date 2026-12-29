import type { Page } from "@playwright/test";
import { expect, expectAccessible, fillLogin, person, test } from "./fixtures";
import type { Person } from "./server";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const inDialog = (page: Page, name: string) => page.getByRole("dialog").getByRole("button", { name, exact: true });
const card = (page: Page, { email }: Pick<Person, "email">) => page.getByRole("listitem").filter({ hasText: email });

test("adds a person, whose password is seen only once", async ({ page, enter, browser }) => {
  const { merchant } = await enter({}, { screen: "settings/users" });
  await expect(page.getByText("1 de 3 cuentas en uso.")).toBeVisible();
  await expectAccessible(page);
  await button(page, "Agregar persona").click();
  await inDialog(page, "Agregar persona").click();
  await expect(page.getByText("Escribí un correo, por ejemplo ana@comercio.com.")).toBeVisible();
  await page.getByLabel("Correo").fill("ana@comercio.test");
  await page.getByRole("radio", { name: "Solo lectura" }).click();
  await expectAccessible(page);
  await inDialog(page, "Agregar persona").click();

  const issued = page.getByRole("dialog", { name: "Contraseña temporal de ana@comercio.test" });
  await expect(issued).toBeVisible();
  await expect(issued).toContainText(merchant.slug);
  const password = await issued.getByText(/^temporal-/).innerText();
  await expectAccessible(page);
  // Escape does not lose it without asking.
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "¿Cerrar sin volver a verla?" })).toBeVisible();
  await inDialog(page, "Volver a verla").click();
  await expect(issued.getByText(password)).toBeVisible();
  await inDialog(page, "Ya la copié").click();
  await inDialog(page, "Cerrar").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText(password)).toHaveCount(0);
  await expect(card(page, { email: "ana@comercio.test" })).toContainText("Todavía no eligió su contraseña.");
  await expect(card(page, { email: "ana@comercio.test" })).toContainText("Solo lectura");

  const other = await (await browser.newContext()).newPage();
  await other.goto(`/${merchant.slug}/login`);
  await fillLogin(other, person({ email: "ana@comercio.test", password }));
  await expect(other.getByRole("heading", { name: "Elegí tu contraseña" })).toBeVisible();
  await other.context().close();
});

test("the limit, and who comes back", async ({ page, setMerchant }) => {
  const [boss, ana, bea] = [person(), person({ role: "write" }), person({ role: "read" })];
  const { slug } = await setMerchant({ people: [boss, ana, bea] });
  await page.goto(`/${slug}/login?next=${encodeURIComponent(`/${slug}/settings/users`)}`);
  await fillLogin(page, boss);
  await expect(page.getByText("El comercio llegó al máximo de cuentas.")).toBeVisible();
  await expect(button(page, "Agregar persona")).toHaveCount(0);

  await button(page, `Quitar: ${ana.email}`).click();
  await expect(page.getByRole("dialog")).toContainText("Pierde el acceso en el momento");
  await expectAccessible(page);
  await inDialog(page, "Cancelar").click();
  await expect(page.getByText("3 de 3 cuentas en uso.")).toBeVisible();
  await button(page, `Quitar: ${ana.email}`).click();
  await inDialog(page, "Quitar").click();
  await expect(page.getByText(`${ana.email} ya no tiene acceso`)).toBeVisible();
  await expect(page.getByRole("list", { name: "Cuentas quitadas" })).toContainText(ana.email);

  // Somebody else takes the place while the dialog is open.
  await button(page, `Volver a agregar: ${ana.email}`).click();
  await expect(page.getByLabel("Correo")).toHaveCount(0);
  const { people } = await setMerchant({ slug });
  const extra = person();
  await setMerchant({ slug, people: [...people, extra] });
  await inDialog(page, "Agregar persona").click();
  await expect(page.getByRole("dialog")).toContainText("El comercio llegó al máximo de cuentas.");
  await setMerchant({ slug, people });
  await inDialog(page, "Agregar persona").click();
  await expect(page.getByRole("dialog", { name: `Contraseña temporal de ${ana.email}` })).toBeVisible();
});

test("changes a role from the one that was seen", async ({ page, setMerchant }) => {
  const [boss, ana] = [person(), person({ role: "read" })];
  const { slug } = await setMerchant({ people: [boss, ana] });
  await page.goto(`/${slug}/login?next=${encodeURIComponent(`/${slug}/settings/users`)}`);
  await fillLogin(page, boss);
  await button(page, `Cambiar rol: ${ana.email}`).click();
  await expect(page.getByRole("radio", { name: "Solo lectura" })).toBeChecked();
  await page.getByRole("radio", { name: "Gestión de pedidos" }).click();
  await inDialog(page, "Guardar rol").click();
  await expect(page.getByText(`El rol de ${ana.email} ahora es Gestión de pedidos`)).toBeVisible();

  await button(page, `Cambiar rol: ${ana.email}`).click();
  await page.getByRole("radio", { name: "Solo lectura" }).click();
  await setMerchant({ slug, people: [boss, { ...ana, role: "admin" }] });
  // The list behind already has it, and it still was not what the person decided about.
  await page.waitForTimeout(3500);
  await inDialog(page, "Guardar rol").click();
  await expect(page.getByRole("dialog")).toContainText("Los datos cambiaron mientras los veías.");
});

test("the only administrator cannot leave, and with another one can", async ({ page, enter, setMerchant }) => {
  const { merchant, me } = await enter({}, { screen: "settings/users" });
  await expect(card(page, me)).toContainText("tu cuenta");
  await expect(card(page, me)).toContainText("Es la única cuenta de administración activa.");
  await expect(card(page, me).getByRole("button")).toHaveCount(0);
  const pending = person({ must_change_password: true });
  await setMerchant({ slug: merchant.slug, people: [me, pending] });
  await expect(card(page, pending)).toBeVisible();
  await expect(card(page, me).getByRole("button")).toHaveCount(0);
  // As soon as the other one enters, without loading the page again.
  await setMerchant({ slug: merchant.slug, people: [me, { ...pending, must_change_password: false }] });
  await expect(card(page, me).getByRole("button")).toHaveCount(2);
  await button(page, `Cambiar rol: ${me.email}`).click();
  await page.getByRole("radio", { name: "Gestión de pedidos" }).click();
  await expect(page.getByText("Es tu cuenta: vas a dejar de ver esta sección.")).toBeVisible();
  await inDialog(page, "Guardar rol").click();
  await expect(page).toHaveURL(`/${merchant.slug}/orders`);
  await expect(page.getByRole("link", { name: "Equipo" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Pedidos" })).toBeVisible();
});

test("who removes the own account goes out", async ({ page, setMerchant }) => {
  const [boss, ana] = [person(), person()];
  const { slug } = await setMerchant({ people: [boss, ana] });
  await page.goto(`/${slug}/login?next=${encodeURIComponent(`/${slug}/settings/users`)}`);
  await fillLogin(page, boss);
  await button(page, `Quitar: ${boss.email}`).click();
  await expect(page.getByRole("dialog")).toContainText("vas a perder el acceso en el momento");
  await inDialog(page, "Quitar").click();
  await expect(page).toHaveURL(`/${slug}/login`);
  await expect(page.getByLabel("Correo")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("a lost answer says what to do", async ({ page, setMerchant }) => {
  const [boss, ana] = [person(), person({ role: "write" })];
  const { slug } = await setMerchant({ people: [boss, ana] });
  await page.goto(`/${slug}/login?next=${encodeURIComponent(`/${slug}/settings/users`)}`);
  await fillLogin(page, boss);
  await page.route("**/temporary-password", async (route) => {
    await route.fetch();
    await route.abort();
  });
  await button(page, `Generar contraseña: ${ana.email}`).click();
  await inDialog(page, "Generar contraseña").click();
  await expect(page.getByRole("dialog")).toContainText("Puede que el cambio se haya hecho igual.");
  await inDialog(page, "Cancelar").click();
  await expect(card(page, ana)).toContainText("Todavía no eligió su contraseña.");
  await page.unroute("**/temporary-password");
  await button(page, `Generar contraseña: ${ana.email}`).click();
  await inDialog(page, "Generar contraseña").click();
  await expect(page.getByText(/^temporal-/)).toBeVisible();
});

for (const role of ["write", "read"] as const) {
  test(`"${role}" does not have the section`, async ({ page, enter }) => {
    const asked: string[] = [];
    page.on("request", (request) => request.url().includes("/users") && request.url().includes("/api/") && asked.push(request.url()));
    const { merchant } = await enter({ role });
    await expect(page.getByRole("link", { name: "Mi cuenta" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Equipo" })).toHaveCount(0);
    await page.goto(`/${merchant.slug}/settings/users`);
    await expect(page).toHaveURL(`/${merchant.slug}/orders`);
    await expect(page.getByRole("heading", { name: "Pedidos" })).toBeVisible();
    expect(asked).toEqual([]);
  });
}

test.describe("in a phone", () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test("it is inside of Más", async ({ page, enter }) => {
    await enter({}, { screen: "orders" });
    const links = page.getByRole("navigation").getByRole("link");
    await expect(links).toHaveText(["Pedidos", "Compradores", "Avisos", "Más"]);
    await links.last().click();
    await expectAccessible(page);
    await page.getByRole("main").getByRole("link", { name: "Equipo" }).click();
    await expect(page.getByRole("heading", { name: "Equipo" })).toBeVisible();
    await expect(links.last()).toHaveAttribute("aria-current", "page");
    await expectAccessible(page);
  });

  test("who only has the account there goes straight to it", async ({ page, enter }) => {
    await enter({ role: "read" }, { screen: "orders" });
    await expect(page.getByRole("navigation").getByRole("link")).toHaveText(["Pedidos", "Compradores", "Mi cuenta"]);
  });
});
