import { randomUUID } from "node:crypto";
import type { Page } from "@playwright/test";
import type { components } from "../src/lib/api/schema";
import { expect, expectAccessible, order, test } from "./fixtures";

type Schemas = components["schemas"];
const screen = "settings/channels";
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const inDialog = (page: Page, name: string) => page.getByRole("dialog").getByRole("button", { name, exact: true });
const card = (page: Page, name: string) =>
  page.getByRole("list", { name: "Avisos a compradores" }).getByRole("listitem").filter({ hasText: name });

const configured = (channel: Schemas["Channel"]["channel"]): Schemas["Channel"] => ({
  channel, is_configured: true, is_enabled: true, sender: "tienda@x.test", updated_at: "2026-05-10T12:00:00.000Z",
});
const delivery = (changes: Partial<Schemas["BuyerDelivery"]> = {}): Schemas["BuyerDelivery"] => ({
  id: randomUUID(), event_type: "order.status_changed", order_id: "o1", order_reference: "R-1",
  destination_masked: "a***@x.test", channel: "email", status: "delivered", attempts: 1, reason: null,
  occurred_at: "2026-05-10T12:00:00.000Z", updated_at: "2026-05-10T12:00:00.000Z", ...changes,
});

const FORMS = [
  {
    channel: "email", name: "Correo", sender: "tienda@x.test", secret: "Contraseña del correo",
    fields: {
      "Servidor de salida": "smtp.x.test", "Puerto": "587", "Usuario del correo": "tienda",
      "Contraseña del correo": "muy-secreta", "Correo que ven los compradores": "tienda@x.test",
      "Nombre que ven los compradores": "Pizzería Demo",
    },
    sent: {
      host: "smtp.x.test", port: 587, secure: false, username: "tienda", password: "muy-secreta",
      from_email: "tienda@x.test", from_name: "Pizzería Demo",
    },
  },
  {
    channel: "sms", name: "SMS", sender: "+15005550006", secret: "Auth Token",
    fields: { "Account SID": "AC123", "Auth Token": "muy-secreta", "Número que envía": "+1 500 555-0006" },
    sent: { account_sid: "AC123", auth_token: "muy-secreta", from_number: "+15005550006" },
  },
  {
    channel: "telegram", name: "Telegram", sender: null, secret: "Token del bot",
    fields: { "Token del bot": "muy-secreta" }, sent: { bot_token: "muy-secreta" },
  },
] as const;

for (const { channel, name, sender, secret, fields, sent } of FORMS) {
  test(`loads the data of ${name}, which is not seen again`, async ({ page, enter, setMerchant }) => {
    const { merchant } = await enter({}, { screen });
    await expect(card(page, name)).toContainText("Sin configurar");
    await button(page, `Cargar datos: ${name}`).click();
    await inDialog(page, "Guardar datos").click();
    await expect(page.getByLabel(secret, { exact: true })).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByLabel(secret, { exact: true })).toHaveAttribute("type", "password");
    // With all of it in sight: axe does not see the label of a field that is only scrolled away.
    await page.setViewportSize({ width: 1280, height: 1400 });
    await expectAccessible(page);
    for (const [label, value] of Object.entries(fields)) await page.getByLabel(label, { exact: true }).fill(value);
    await inDialog(page, "Guardar datos").click();
    await expect(page.getByText(`Datos de ${name} guardados.`)).toBeVisible();
    await expect(card(page, name)).toContainText(sender ? `Activo · sale desde ${sender}` : "Activo");
    expect((await setMerchant({ slug: merchant.slug })).credentials[channel]).toEqual(sent);

    await button(page, `Reemplazar datos: ${name}`).click();
    await expect(page.getByText("Los anteriores no se pueden ver")).toBeVisible();
    await expect(page.getByLabel(secret, { exact: true })).toHaveValue("");
    expect(await page.content()).not.toContain("muy-secreta");
    // Nothing was written, so there is nothing to lose.
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
  });
}

test("asks before losing what was written", async ({ page, enter }) => {
  await enter({}, { screen });
  await button(page, "Cargar datos: Telegram").click();
  await page.getByLabel("Token del bot").fill("123:abc");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "¿Descartar lo que escribiste?" })).toBeVisible();
  await inDialog(page, "Seguir completando").click();
  await expect(page.getByLabel("Token del bot")).toHaveValue("123:abc");
  await inDialog(page, "Cancelar").click();
  await inDialog(page, "Descartar").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await button(page, "Cargar datos: Telegram").click();
  await expect(page.getByLabel("Token del bot")).toHaveValue("");
});

test("tests, pauses and removes a channel", async ({ page, enter, setMerchant }) => {
  const { merchant: { slug }, me } = await enter({}, { screen, merchant: { channels: { email: configured("email") } } });
  await button(page, "Enviar prueba: Correo").click();
  await expect(page.getByLabel("Correo que recibe la prueba")).toHaveValue(me.email);
  await page.getByLabel("Correo que recibe la prueba").fill("nadie");
  await inDialog(page, "Enviar prueba").click();
  await expect(page.getByText("Escribí un correo, por ejemplo ana@comercio.com.")).toBeVisible();
  await page.getByLabel("Correo que recibe la prueba").fill("ana@x.test");
  await inDialog(page, "Enviar prueba").click();
  await expect(page.getByText("La prueba salió bien")).toBeVisible();
  await expectAccessible(page);

  await setMerchant({ slug, testResult: { status: "failed", reason: "CREDENTIALS_REJECTED" } });
  await inDialog(page, "Enviar otra").click();
  await expect(page.getByText("La prueba no llegó")).toBeVisible();
  await expect(page.getByText("El proveedor rechazó tus datos.")).toBeVisible();
  await expect(page.getByText("La prueba salió bien")).toHaveCount(0);
  await setMerchant({ slug, testResult: { status: "sent", reason: null } });
  await inDialog(page, "Enviar otra").click();
  await expect(page.getByText("La prueba salió, pero falta la confirmación")).toBeVisible();
  await inDialog(page, "Cerrar").click();

  await button(page, "Pausar: Correo").click();
  await expect(page.getByText("Correo quedó en pausa")).toBeVisible();
  await expect(card(page, "Correo")).toContainText("En pausa: no salen avisos");
  await button(page, "Reanudar: Correo").click();
  await expect(page.getByText("Correo vuelve a enviar avisos")).toBeVisible();

  await button(page, "Eliminar: Correo").click();
  await expect(page.getByRole("dialog")).toContainText("Dejan de salir avisos por Correo.");
  await inDialog(page, "Eliminar").click();
  await expect(card(page, "Correo")).toContainText("Sin configurar");
});

test("a lost answer says what to look at", async ({ page, enter }) => {
  await enter({}, { screen, merchant: { channels: { email: configured("email") } } });
  await page.route("**/credentials", async (route) => {
    await route.fetch();
    await route.abort();
  });
  await button(page, "Eliminar: Correo").click();
  await inDialog(page, "Eliminar").click();
  await expect(page.getByRole("dialog")).toContainText("Puede que el cambio se haya hecho igual.");
  await inDialog(page, "Cancelar").click();
  await expect(card(page, "Correo")).toContainText("Sin configurar");
});

test("finds what did not arrive", async ({ page, enter, setMerchant }) => {
  const first = order({ id: "o1", reference: "R-1" });
  const deliveries = [
    delivery({ id: randomUUID(), order_id: "o2", order_reference: "R-2", status: "failed", reason: "INVALID_RECIPIENT", channel: "sms", destination_masked: "***00" }),
    delivery({ order_id: "o2", order_reference: "R-2", channel: "none", status: "unavailable", reason: "NO_CHANNEL_AVAILABLE", destination_masked: null }),
    delivery(),
  ];
  const { merchant: { slug } } = await enter({}, { screen, merchant: { orders: [first], deliveries } });
  const rows = page.getByRole("list", { name: "Avisos enviados" }).getByRole("listitem");
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toContainText("Cambio de estado · SMS a ***00");
  await expect(rows.first()).toContainText("El destino no es válido o ya no recibe mensajes.");
  await expect(rows.nth(1)).not.toContainText("Ningún medio");
  await expectAccessible(page);
  await page.getByRole("radio", { name: "No llegaron" }).click();
  await expect(rows).toHaveCount(2);
  await page.getByRole("radio", { name: "En camino" }).click();
  await expect(page.getByText("No hay avisos en esa situación.")).toBeVisible();
  // It arrives without loading the page again.
  await setMerchant({ slug, deliveries: [delivery({ status: "sent" }), ...deliveries] });
  await expect(rows).toHaveCount(1);

  await page.getByRole("radio", { name: "Entregados" }).click();
  await rows.getByRole("link", { name: "Pedido R-1" }).click();
  await expect(page).toHaveURL(`/${slug}/orders/o1`);
  await page.getByRole("link", { name: "Ver sus avisos" }).click();
  await expect(page.getByText("Solo los del pedido R-1.")).toBeVisible();
  await expect(rows).toHaveCount(2);
  await button(page, "Ver los de todos").click();
  await expect(rows).toHaveCount(4);
});

test("copies, shares and revokes the link of an order", async ({ page, context, enter }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.addInitScript(() => {
    const shared = window as unknown as { shared: unknown[] };
    shared.shared = [];
    navigator.share = async (data) => void shared.shared.push(data);
  });
  const one = order({ id: "o1", reference: "R-1" });
  const { merchant: { slug } } = await enter({ role: "write" }, { screen: "orders/o1", merchant: { orders: [one] } });
  const url = (version: number) => `http://track.localhost/${slug}#o1.${version}`;
  await expect(page.getByRole("link", { name: "Ver sus avisos" })).toHaveCount(0);
  await button(page, "Obtener enlace").click();
  await expect(page.getByText(url(1))).toBeVisible();
  await expectAccessible(page);
  await button(page, "Copiar enlace de seguimiento").click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(url(1));
  await button(page, "Compartir").click();
  await expect.poll(() => page.evaluate(() => (window as unknown as { shared: unknown[] }).shared)).toEqual([
    expect.objectContaining({ url: url(1), text: "Pizzería Demo: seguí tu pedido R-1." }),
  ]);

  await button(page, "Anular enlace").click();
  await expect(page.getByRole("dialog")).toContainText("Quien lo tenga deja de ver el pedido.");
  await inDialog(page, "Anular enlace").click();
  await expect(page.getByText("Enlace anulado.")).toBeVisible();
  await expect(page.getByText(url(1))).toHaveCount(0);
  await button(page, "Obtener enlace").click();
  await expect(page.getByText(url(2))).toBeVisible();
});

test("without anything to share with, it is only copied", async ({ page, enter }) => {
  await page.addInitScript(() => {
    Object.defineProperty(Navigator.prototype, "share", { value: undefined, configurable: true });
  });
  await enter({}, { screen: "orders/o1", merchant: { orders: [order({ id: "o1" })] } });
  await button(page, "Obtener enlace").click();
  await expect(button(page, "Anular enlace")).toBeVisible();
  await expect(button(page, "Compartir")).toHaveCount(0);
});

test("who only reads has neither the link nor the section", async ({ page, enter }) => {
  await enter({ role: "read" }, { screen: "orders/o1", merchant: { orders: [order({ id: "o1" })] } });
  await expect(page.getByRole("heading", { name: "Historial" })).toBeVisible();
  await expect(button(page, "Obtener enlace")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Avisos a compradores" })).toHaveCount(0);
});
