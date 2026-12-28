import { codeFor, createAccount, expect, expectAccessible, fillLogin, test } from "./fixtures";

const PASSWORD = "una frase larga y propia";

test("first login, up to the panel", async ({ page }) => {
  const account = createAccount("admin", "new");
  await page.goto("/");
  await expect(page).toHaveURL("/login?next=%2F");
  await expectAccessible(page);
  await fillLogin(page, account);

  await expect(page).toHaveURL("/setup");
  await expectAccessible(page);
  // The panel shows nothing before the setup ends.
  await page.goto("/");
  await expect(page).toHaveURL("/setup");

  await page.getByLabel("Contraseña nueva").fill(PASSWORD);
  await page.getByLabel("Repetí la contraseña").fill(PASSWORD);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: /Paso 2/ })).toBeFocused();
  await page.getByRole("button", { name: "Mostrar código QR" }).click();
  await expect(page.getByRole("img", { name: /Código QR/ })).toBeVisible();
  await expectAccessible(page);
  const secret = await page.locator("code").innerText();
  await page.getByLabel(/Código de 6/).fill(codeFor(secret));
  await page.getByRole("button", { name: "Confirmar código" }).click();

  await expect(page.getByRole("heading", { name: /Paso 3/ })).toBeFocused();
  const codes = (await page.locator("code").innerText()).split("\n");
  expect(codes).toHaveLength(10);
  await expectAccessible(page);
  await page.getByRole("button", { name: "Entrar al panel" }).click();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Ya los guardé, entrar" }).click();
  await expect(page.getByRole("heading", { name: "Inicio" })).toBeVisible();
  await expect(page.getByText(account.email)).toBeVisible();
  await expect(page).toHaveTitle("Inicio · Caucio · Panel Admin");
  await expectAccessible(page);
  const stored = await page.evaluate(() => localStorage.length + sessionStorage.length);
  expect(stored).toBe(0);

  // The next login, with the new password and one of the recovery codes.
  await page.getByRole("button", { name: "Cerrar sesión" }).click();
  await expect(page).toHaveURL("/login");
  await fillLogin(page, { ...account, password: PASSWORD }, codes[0]);
  await expect(page.getByRole("heading", { name: "Inicio" })).toBeVisible();
});

test("the browser asks before losing the recovery codes", async ({ page }) => {
  const account = createAccount("admin", "new");
  await page.goto("/login");
  await fillLogin(page, account);
  await page.getByLabel("Contraseña nueva").fill(PASSWORD);
  await page.getByLabel("Repetí la contraseña").fill(PASSWORD);
  await page.getByRole("button", { name: "Cambiar contraseña" }).click();
  await page.getByRole("button", { name: "Mostrar código QR" }).click();
  await page.getByLabel(/Código de 6/).fill(codeFor(await page.locator("code").innerText()));
  await page.getByRole("button", { name: "Confirmar código" }).click();
  await expect(page.getByRole("heading", { name: /Paso 3/ })).toBeVisible();
  // Coming back to the tab asks for the session again, which is already active.
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  const asked = page.waitForEvent("dialog");
  void page.close({ runBeforeUnload: true });
  const dialog = await asked;
  expect(dialog.type()).toBe("beforeunload");
  await dialog.dismiss();
  await expect(page.getByRole("heading", { name: /Paso 3/ })).toBeVisible();
});

test("a rejected login does not say why", async ({ page }) => {
  const account = createAccount("read", "configured");
  await page.goto("/login");
  const texts = [];
  for (const wrong of [{ password: "otra" }, { email: "nadie@example.com" }]) {
    await fillLogin(page, { ...account, ...wrong }, codeFor(account.secret ?? ""));
    const alert = page.locator(".notice[role=alert]");
    await expect(alert).toBeVisible();
    texts.push(await alert.locator(".notice__text").innerText());
    await expect(page.getByLabel("Código")).toHaveValue("");
  }
  expect(texts[0]).toBe(texts[1]);
  await expectAccessible(page);
});

test("an expired session asks for the login over the page", async ({ page, context, enter }) => {
  const account = await enter();
  // There are no forms in the panel yet: this field stands for one.
  await page.evaluate(() => {
    const input = document.createElement("input");
    input.setAttribute("aria-label", "Motivo");
    document.querySelector("main")?.append(input);
  });
  await page.getByLabel("Motivo").fill("Falta de pago");
  await context.clearCookies();
  const overlay = page.getByRole("dialog", { name: "La sesión terminó" });
  await expect(async () => {
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(overlay).toBeVisible({ timeout: 500 });
  }).toPass();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(overlay).toBeVisible();

  await overlay.getByLabel("Contraseña").fill(account.password);
  await overlay.getByLabel("Código").fill(account.codes?.[0] ?? "");
  await page.keyboard.press("Enter");
  await expect(overlay).toBeHidden();
  await expect(page.getByLabel("Motivo")).toHaveValue("Falta de pago");
  await expect(page.getByLabel("Motivo")).toBeFocused();
});

test("logging out closes the session everywhere", async ({ page, context, enter }) => {
  await enter("read");
  await expect(page.getByText("Lectura")).toBeVisible();
  await page.goto("/?second-page");
  const [cookie] = await context.cookies();
  expect(cookie).toMatchObject({ name: "caucio_admin_session", httpOnly: true, sameSite: "Strict" });
  await page.getByRole("button", { name: "Cerrar sesión" }).click();
  await expect(page).toHaveURL("/login");
  expect(await context.cookies()).toEqual([]);
  await page.goBack();
  await expect(page).toHaveURL("/login?next=%2F");
  // A copy of the cookie is of no use.
  if (cookie) await context.addCookies([cookie]);
  await page.goto("/");
  await expect(page).toHaveURL("/login?next=%2F");
});
