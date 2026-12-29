import { expect, expectAccessible, person, test } from "./fixtures";

test("opens with its fonts and inside its security policy", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Ingresar" })).toBeVisible();
  const fonts = await page.evaluate(async () => {
    await document.fonts.ready;
    return [...document.fonts].filter(({ status }) => status === "loaded").map((f) => f.family);
  });
  expect(fonts).toContain("SpaceGrotesk_700Bold");
  await expect(page.locator("html")).toHaveAttribute("lang", "es-AR");
  await expectAccessible(page);
});

test("an address that does not exist leads to the start", async ({ page }) => {
  for (const address of ["/a/b/c", "/_sitemap"]) {
    await page.goto(address);
    await expect(page.getByRole("heading", { name: "Esta página no existe" })).toBeVisible();
  }
  await expectAccessible(page);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Ingresar" })).toBeVisible();
});

test("the test server keeps each merchant and its session apart", async ({ page, setMerchant }) => {
  const [ana, bea] = [person(), person({ role: "read" })];
  const one = await setMerchant({ people: [ana] });
  const two = await setMerchant({ people: [bea] });
  await page.goto("/");
  const call = (method: string, path: string, body?: object, headers = {}) =>
    page.evaluate(
      async ([method, path, body, headers]) => {
        const response = await fetch(`/api/${path}`, {
          method, headers, cache: "no-store", body: body && JSON.stringify(body),
        });
        const text = await response.text();
        return { status: response.status, etag: response.headers.get("ETag"), body: text && JSON.parse(text) };
      },
      [method, path, body, headers] as const,
    );
  const enter = (slug: string, { email, password }: typeof ana) =>
    call("POST", `${slug}/session`, { email, password, client: "web" });

  expect(await enter(two.slug, ana)).toMatchObject({ body: { code: "INVALID_CREDENTIALS" } });
  expect((await enter(one.slug, ana)).status).toBe(200);
  const me = await call("GET", `${one.slug}/me`);
  expect(me.body.email).toBe(ana.email);
  expect((await call("GET", `${two.slug}/me`)).status).toBe(401);
  // What the client of the application sends when nothing changed.
  const repeated = { "If-None-Match": me.etag, "Cache-Control": "max-age=0" };
  expect((await call("GET", `${one.slug}/me`, undefined, repeated)).status).toBe(304);
  await setMerchant({ slug: one.slug, suspended: true });
  expect((await call("GET", `${one.slug}/me`)).body.code).toBe("TENANT_SUSPENDED");
  await setMerchant({ slug: one.slug, suspended: false, down: true });
  expect((await call("GET", `${one.slug}/me`)).status).toBe(502);
});
