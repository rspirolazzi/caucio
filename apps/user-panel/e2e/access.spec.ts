import { expect, expectAccessible, fillLogin, person, test } from "./fixtures";

const PASSWORD = "una frase larga y propia";

test("first login, with a temporary password", async ({ page, setMerchant }) => {
  const ana = person({ must_change_password: true, role: "read" });
  const { slug } = await setMerchant({ people: [ana] });
  await page.goto("/");
  await expect(page.getByLabel("Comercio")).toBeVisible();
  await expectAccessible(page);
  await fillLogin(page, ana, ` ${slug.toUpperCase()} `);
  await expect(page.getByRole("heading", { name: "Elegí tu contraseña" })).toBeVisible();
  await expect(page).toHaveTitle("Elegí tu contraseña · Caucio");
  await expectAccessible(page);
  // Nothing else can be seen before.
  await page.goto(`/${slug}/account`);
  await expect(page).toHaveURL(`/${slug}/password`);
  await expect(page.getByRole("navigation")).toHaveCount(0);

  const fill = async (current: string, next: string, repeated = next) => {
    await page.getByLabel("Contraseña temporal").fill(current);
    await page.getByLabel("Contraseña nueva", { exact: true }).fill(next);
    await page.getByLabel("Repetí la contraseña nueva").fill(repeated);
    await page.keyboard.press("Enter");
  };
  await fill(ana.password, "corta");
  await expect(page.getByText("Tiene que tener entre 12 y 128 caracteres.")).toBeVisible();
  await expect(page.getByLabel("Contraseña nueva", { exact: true })).toHaveAttribute("aria-invalid", "true");
  await fill(ana.password, ana.email);
  await expect(page.getByText("No puede ser tu correo.")).toBeVisible();
  await fill(ana.password, PASSWORD, "otra cosa");
  await expect(page.getByText("No coincide con la contraseña nueva.")).toBeVisible();
  await expectAccessible(page);
  await fill("equivocada", PASSWORD);
  await expect(page.getByText("No se pudo cambiar la contraseña")).toBeVisible();
  await fill(ana.password, PASSWORD);
  await expect(page.getByRole("heading", { name: "Pedidos" })).toBeVisible();
  await page.getByRole("link", { name: "Mi cuenta" }).click();
  await expect(page.getByText(ana.email)).toBeVisible();
  await expect(page.getByText("Solo lectura")).toBeVisible();
  await expectAccessible(page);

  // The address of the temporary password has no use any more.
  await page.goto(`/${slug}/password`);
  await expect(page).toHaveURL(`/${slug}/orders`);
});

test("remembers the merchant, and nothing else", async ({ page, enter, setMerchant }) => {
  const { merchant, me } = await enter();
  await page.goto("/");
  await expect(page).toHaveURL(`/${merchant.slug}/orders`);
  const stored = await page.evaluate(() => [{ ...localStorage }, { ...sessionStorage }]);
  expect(stored).toEqual([{ "caucio.tenant": merchant.slug }, {}]);
  await page.context().clearCookies();
  await page.goto("/");
  await expect(page.getByLabel("Comercio")).toHaveValue(merchant.slug);
  await expect(page.getByText(me.email)).toHaveCount(0);

  const bea = person({ merchant_name: "Otro Comercio" });
  const other = await setMerchant({ people: [bea] });
  await fillLogin(page, bea, other.slug);
  await expect(page).toHaveURL(`/${other.slug}/orders`);
  await page.getByRole("link", { name: "Mi cuenta" }).click();
  await expect(page.getByText(bea.email)).toBeVisible();
});

test("a rejected login does not say why", async ({ page, setMerchant }) => {
  const ana = person();
  const { slug } = await setMerchant({ people: [ana] });
  await page.goto("/");
  await page.getByRole("button", { name: "Ingresar" }).click();
  await expect(page.getByText("Escribí el identificador del comercio")).toBeVisible();
  const texts = [];
  for (const [who, where] of [
    [{ ...ana, password: "otra" }, slug],
    [{ ...ana, email: "nadie@example.com" }, slug],
    [ana, "no-existe"],
  ] as const) {
    await page.goto("/");
    await fillLogin(page, who, where);
    const alert = page.getByRole("alert");
    await expect(alert).toContainText("No se pudo ingresar");
    texts.push((await alert.innerText()).split("Referencia")[0]);
  }
  expect(new Set(texts).size).toBe(1);
  await expectAccessible(page);
});

test("an expired session keeps what was written", async ({ page, enter, setMerchant }) => {
  const { merchant, me } = await enter();
  const written = page.getByLabel("Contraseña nueva", { exact: true });
  await written.fill("una frase a medio esc");
  await setMerchant({ slug: merchant.slug, sessions: {} });
  const overlay = page.getByRole("dialog", { name: "La sesión terminó" });
  await expect(overlay).toBeVisible();
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(overlay).toBeVisible();
  await expect(overlay.getByLabel("Correo")).toHaveValue(me.email);
  await expect(overlay.getByLabel("Comercio")).toHaveCount(0);
  await overlay.getByLabel("Contraseña").fill(me.password);
  await page.keyboard.press("Enter");
  await expect(overlay).toBeHidden();
  await expect(written).toHaveValue("una frase a medio esc");
  // It stays: the session is open again.
  await page.waitForTimeout(3500);
  await expect(overlay).toBeHidden();
});

test("another person after an expired session sees nothing of the first", async ({ page, setMerchant }) => {
  const [ana, bea] = [person(), person({ role: "read" })];
  const { slug } = await setMerchant({ people: [ana, bea] });
  await page.goto(`/${slug}/login?next=/${slug}/account`);
  await fillLogin(page, ana);
  await page.getByLabel("Contraseña nueva", { exact: true }).fill("una frase a medio esc");
  await setMerchant({ slug, sessions: {} });
  const overlay = page.getByRole("dialog");
  await overlay.getByLabel("Correo").fill(bea.email);
  await overlay.getByLabel("Contraseña").fill(bea.password);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(`/${slug}/orders`);
  await page.getByRole("link", { name: "Mi cuenta" }).click();
  await expect(page.getByText(bea.email)).toBeVisible();
  await expect(page.getByText(ana.email)).toHaveCount(0);
  await expect(page.getByLabel("Contraseña nueva", { exact: true })).toHaveValue("");
});

test("without a session it asks to enter, and comes back", async ({ page, setMerchant }) => {
  const ana = person();
  const { slug } = await setMerchant({ people: [ana] });
  await page.goto(`/${slug}/account`);
  await expect(page).toHaveURL(`/${slug}/login?next=${encodeURIComponent(`/${slug}/account`)}`);
  await fillLogin(page, ana);
  await expect(page).toHaveURL(`/${slug}/account`);
  await page.context().clearCookies();
  // An address of somebody else cannot lead out of the merchant.
  for (const next of ["https://evil.test", "//evil.test", "/otro/orders", `/${slug}//evil.test`]) {
    await page.goto(`/${slug}/login?next=${encodeURIComponent(next)}`);
    await fillLogin(page, ana);
    await expect(page).toHaveURL(`/${slug}/orders`);
    await page.context().clearCookies();
  }
});

test("a suspended merchant sees whom to call, and no data", async ({ page, enter, setMerchant }) => {
  const { merchant, me } = await enter();
  const { slug } = merchant;
  await setMerchant({ slug, suspended: true });
  await expect(page.getByRole("heading", { name: "Servicio suspendido" })).toBeVisible();
  await expect(page.getByText("soporte@caucio.test")).toBeVisible();
  await expect(page.getByText(me.email)).toHaveCount(0);
  await expectAccessible(page);
  const answer = page.waitForResponse(/\/me$/);
  await page.getByRole("button", { name: "Reintentar" }).click();
  await answer;
  // Not even until the next refresh.
  await page.waitForTimeout(300);
  await expect(page.getByRole("heading", { name: "Servicio suspendido" })).toBeVisible({ timeout: 1 });
  await page.context().clearCookies();
  await page.goto(`/${slug}/login`);
  await fillLogin(page, me);
  await expect(page.getByText("soporte@caucio.test")).toBeVisible();
  await setMerchant({ slug, suspended: false });
  await page.getByRole("button", { name: "Reintentar" }).click();
  await fillLogin(page, me);
  await expect(page.getByRole("heading", { name: "Pedidos" })).toBeVisible();
});

test("a role has effect without entering again", async ({ page, enter, setMerchant }) => {
  const { merchant, me } = await enter({ role: "read" });
  await expect(page.getByText("Solo lectura")).toBeVisible();
  await setMerchant({ slug: merchant.slug, people: [{ ...me, role: "write" }] });
  await expect(page.getByText("Gestión de pedidos")).toBeVisible();
});

test("without connection it warns, stops the actions and comes back alone", async ({ page, enter, setMerchant }) => {
  const { merchant } = await enter();
  const { slug } = merchant;
  await setMerchant({ slug, down: true });
  await expect(page.getByText(/Sin conexión\. Actualizado a las \d\d:\d\d/)).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole("button", { name: "Cerrar sesión" })).toBeDisabled();
  await expectAccessible(page);
  await setMerchant({ slug, down: false });
  await expect(page.getByText(/Sin conexión/)).toBeHidden();
  await expect(page.getByRole("button", { name: "Cerrar sesión" })).toBeEnabled();
});

test("changing the password and closing the sessions", async ({ page, enter, setMerchant }) => {
  const { merchant, me } = await enter();
  await page.getByLabel("Contraseña actual").fill(me.password);
  await page.getByLabel("Contraseña nueva", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Repetí la contraseña nueva").fill(PASSWORD);
  await page.getByRole("button", { name: "Guardar contraseña" }).click();
  await expect(page.getByText("Contraseña cambiada.")).toBeVisible();
  await expect(page.getByLabel("Contraseña actual")).toHaveValue("");

  await page.getByRole("button", { name: "Cerrar sesión" }).click();
  await expect(page).toHaveURL(`/${merchant.slug}/login`);
  expect(await page.context().cookies()).toEqual([]);
  await page.goBack();
  await expect(page.getByText(me.email)).toHaveCount(0);
  await page.goto(`/${merchant.slug}/login?next=/${merchant.slug}/account`);
  await fillLogin(page, { ...me, password: PASSWORD });

  await page.getByRole("button", { name: "Cerrar todas las sesiones" }).click();
  const dialog = page.getByRole("dialog", { name: "¿Cerrar todas tus sesiones?" });
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await page.getByRole("button", { name: "Cerrar todas las sesiones" }).click();
  await dialog.getByRole("button", { name: "Cerrar todas las sesiones" }).click();
  await expect(page).toHaveURL(`/${merchant.slug}/login`);
  expect((await setMerchant({ slug: merchant.slug })).sessions).toEqual({});
});

test("the navigation goes below in a narrow screen", async ({ page, enter }) => {
  await enter();
  const place = async () => (await page.getByRole("navigation").boundingBox()) ?? { x: 0, y: 0, width: 0, height: 0 };
  expect(await place()).toMatchObject({ x: 0, y: 0, width: 220 });
  const link = page.getByRole("navigation").getByRole("link", { name: "Mi cuenta" });
  expect((await link.boundingBox())?.height).toBeLessThan(60);
  await page.setViewportSize({ width: 390, height: 700 });
  await expect.poll(async () => (await place()).y).toBeGreaterThan(600);
  expect((await place()).width).toBe(390);
  await expectAccessible(page);
});
