import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { TenantChannels } from "@/components/tenants/channels-screen";
import { TenantFrame } from "@/components/tenants/tenant-frame";
import { OperatorProvider } from "@/lib/session";

vi.mock("next/navigation", () => ({ usePathname: () => "/tenants/1/channels" }));

/** What the API answers to each operation. The last one repeats. */
let answers: Record<string, [number, unknown][]>;
const calls: { operation: string; body: unknown }[] = [];
const sent = (operation: string) => calls.filter((call) => call.operation === operation);

const TENANT = "GET /admin/tenants/1";
const LICENSE = `${TENANT}/license`;
const CHANGES = `${TENANT}/channel-changes`;
const CONFIG = `${TENANT}/channels/rappi/source-config`;
const IMPACT = `${TENANT}/channels/rappi/removal-impact`;
const ADD = "POST /admin/tenants/1/channels";
const REMOVE = "DELETE /admin/tenants/1/channels/rappi";
const SECRET = "PUT /admin/tenants/1/channels/rappi/source-config";
const ENABLE = "POST /admin/tenants/1/channels/rappi/source-config/enable";
const DISABLE = "POST /admin/tenants/1/channels/rappi/source-config/disable";

const channel = (name: string, status: string | null = "configured", changes = {}) => ({
  channel: name,
  credential_status: status === "pending_credentials" || !status ? "pending_credentials" : "configured",
  ingestion_status: status,
  webhook_url: status && `https://hooks.test/webhooks/sur/${name}`,
  template_version: status && "abc123",
  connection: null,
  ...changes,
});
const change = (action: string, status: string, changes = {}) => ({
  id: "c1",
  tenant_id: "1",
  channel: "rappi",
  action,
  status,
  failed_step: null,
  error_code: null,
  requested_by: "ana@x.test",
  last_requested_by: "ana@x.test",
  created_at: "2026-01-02T12:00:00Z",
  finished_at: null,
  ...changes,
});

function state(channels: unknown[], changes: unknown[] = [], status = "active") {
  answers[TENANT] = [[200, { tenant_id: "1", name: "Pizzería Sur", status, channels }]];
  answers[CHANGES] = [[200, { items: changes }]];
}
function usage(used: number, limit: number | null = 5) {
  answers[LICENSE] = [
    [200, { plan_code: "pro", enabled_sources: used, max_sources: limit, current_operation: null }],
  ];
}

beforeEach(() => {
  calls.length = 0;
  answers = {
    [CONFIG]: [[200, { configured_at: "2026-01-02T12:00:00Z" }]],
    [IMPACT]: [[200, { pending_deliveries: 0 }]],
  };
  state([channel("rappi"), channel("glovo")]);
  usage(2);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const name = `${init.method} ${url.replace("/api", "")}`;
      calls.push({ operation: name, body: init.body && JSON.parse(String(init.body)) });
      const queue = answers[name] ?? [[500, {}]];
      const answer = queue.length > 1 ? queue.shift() : queue[0];
      return new Response(JSON.stringify(answer?.[1]), { status: answer?.[0] });
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

const user = userEvent.setup();
const button = (name: string | RegExp) => screen.findByRole("button", { name });
const card = (name: string) => screen.findByRole("article", { name });
const open = (role: "admin" | "read" = "admin") =>
  render(
    <OperatorProvider value={{ id: "1", email: "ana@x.test", role }}>
      <SWRConfig value={{ provider: () => new Map() }}>
        <TenantFrame id="1">
          <TenantChannels />
        </TenantFrame>
      </SWRConfig>
    </OperatorProvider>,
  );

it("shows the address, the template and the status of each channel", async () => {
  state([channel("rappi"), channel("glovo", "pending_credentials", { template_version: null })]);
  open();
  const rappi = within(await card("Rappi"));
  expect(rappi.getByText("Activo")).toBeInTheDocument();
  expect(rappi.getByText("https://hooks.test/webhooks/sur/rappi")).toBeInTheDocument();
  expect(rappi.getByText("abc123")).toBeInTheDocument();
  const glovo = within(await card("Glovo"));
  expect(glovo.getByText("Falta el secreto")).toBeInTheDocument();
  expect(glovo.getByText(/Registrá la dirección en Glovo/)).toBeInTheDocument();
  expect(glovo.getByText(/Todavía sin dato/)).toBeInTheDocument();
});

it("adds a channel that the tenant does not have, and says when it is ready", async () => {
  answers[ADD] = [[202, change("add", "queued", { channel: "cabify" })]];
  open();
  await user.click(await button("Agregar canal"));
  const dialog = within(screen.getByRole("dialog"));
  await user.click(dialog.getByRole("button", { name: "Agregar canal" }));
  const field = dialog.getByLabelText("Canal");
  expect(field).toHaveAccessibleDescription(/Elegí el canal/);
  expect(field).toHaveFocus();
  expect(sent(ADD)).toEqual([]);
  expect(dialog.queryByRole("option", { name: "Rappi" })).toBeNull();
  await user.selectOptions(field, "Cabify");
  const both = [channel("rappi"), channel("glovo")];
  state([...both, channel("cabify", null)], [change("add", "running", { channel: "cabify" })]);
  await user.click(dialog.getByRole("button", { name: "Agregar canal" }));
  const cabify = within(await card("Cabify"));
  expect(cabify.getByText("En preparación")).toBeInTheDocument();
  expect(cabify.queryByRole("button")).toBeNull();
  expect(sent(ADD).map((call) => call.body)).toEqual([{ channel: "cabify" }]);

  state(
    [...both, channel("cabify", "pending_credentials")],
    [change("add", "succeeded", { channel: "cabify" })],
  );
  expect(await screen.findByText(/Cabify se agregó/, {}, { timeout: 4000 })).toBeInTheDocument();
  expect(await button("Cargar secreto de Cabify")).toBeInTheDocument();
});

it("says the limit of the plan, and that it was exceeded meanwhile", async () => {
  usage(2, 5);
  answers[ADD] = [[409, { code: "PLAN_SOURCE_LIMIT_EXCEEDED" }]];
  open();
  await user.click(await button("Agregar canal"));
  const dialog = within(screen.getByRole("dialog"));
  await user.selectOptions(dialog.getByLabelText("Canal"), "Cabify");
  usage(2, 2);
  await user.click(dialog.getByRole("button", { name: "Agregar canal" }));
  expect(await dialog.findByText(/El plan no alcanza/)).toBeInTheDocument();
  await user.click(dialog.getByRole("button", { name: "Cancelar" }));
  const add = await button("Agregar canal");
  await waitFor(() => expect(add).toHaveAccessibleDescription(/pro permite 2 canales/));
  await user.click(add);
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("saves a secret with the date that the person saw, and forgets it", async () => {
  answers[SECRET] = [
    [409, { code: "STALE_DATA" }],
    [200, {}],
  ];
  open();
  await user.click(await button("Cambiar secreto de Rappi"));
  const dialog = within(screen.getByRole("dialog"));
  expect(await dialog.findByText(/El secreto actual se cargó/)).toBeInTheDocument();
  await user.click(dialog.getByRole("button", { name: "Guardar secreto" }));
  const field = dialog.getByLabelText("Secreto nuevo");
  expect(field).toHaveAccessibleDescription(/Escribí el secreto/);
  expect(field).toHaveAttribute("type", "password");
  expect(sent(SECRET)).toEqual([]);
  await user.type(field, " top-secret ");
  answers[CONFIG] = [[200, { configured_at: "2026-03-04T12:00:00Z" }]];
  await user.click(dialog.getByRole("button", { name: "Guardar secreto" }));
  expect(await dialog.findByText(/Los datos cambiaron/)).toBeInTheDocument();
  await waitFor(() =>
    expect(dialog.getByRole("button", { name: "Guardar secreto" })).not.toHaveAttribute("aria-disabled"),
  );
  await user.click(dialog.getByRole("button", { name: "Guardar secreto" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent(SECRET).map((call) => call.body)).toEqual([
    { hmac_secret: "top-secret", expected_configured_at: "2026-01-02T12:00:00Z" },
    { hmac_secret: "top-secret", expected_configured_at: "2026-03-04T12:00:00Z" },
  ]);
  await user.click(await button("Cambiar secreto de Rappi"));
  expect(screen.getByLabelText("Secreto nuevo")).toHaveValue("");
});

it("disables with a confirmation, and enables again", async () => {
  answers[DISABLE] = [[200, {}]];
  answers[ENABLE] = [
    [409, { code: "PLAN_SOURCE_LIMIT_EXCEEDED" }],
    [200, {}],
  ];
  open();
  await user.click(await button("Desactivar Rappi"));
  const dialog = within(screen.getByRole("dialog", { name: "Desactivar Rappi en Pizzería Sur" }));
  expect(dialog.getByText(/deja de recibir pedidos/)).toBeInTheDocument();
  state([channel("rappi", "disabled"), channel("glovo")]);
  await user.click(dialog.getByRole("button", { name: "Desactivar Rappi" }));
  const enable = await button("Activar Rappi");
  expect(enable).toHaveFocus();
  await user.click(enable);
  expect(await screen.findByText("No se activó el canal")).toBeInTheDocument();
  state([channel("rappi"), channel("glovo")]);
  await user.click(enable);
  expect(await button("Desactivar Rappi")).toBeInTheDocument();
  expect(sent(DISABLE)).toHaveLength(1);
  expect(screen.queryByText("No se activó el canal")).toBeNull();
});

it.each([
  [0, /No hay pedidos sin entregar/],
  [1, /Hay 1 pedido sin entregar/],
  [7, /Hay 7 pedidos sin entregar/],
  [1000, /Hay 1000 o más pedidos sin entregar/],
  [null, /No se pudo comprobar/],
])("says what is lost before removing (%s)", async (pending, text) => {
  answers[IMPACT] = [[200, { pending_deliveries: pending }]];
  open();
  await user.click(await button("Quitar Rappi"));
  expect(await within(screen.getByRole("dialog")).findByText(text)).toBeInTheDocument();
});

it("removes a channel, and retries what was left", async () => {
  answers[IMPACT] = [[503, {}]];
  answers[REMOVE] = [[202, change("remove", "queued")]];
  const retry = "POST /admin/tenants/1/channel-changes/c1/retry";
  answers[retry] = [[202, change("remove", "queued")]];
  open();
  await user.click(await button("Quitar Rappi"));
  const dialog = within(screen.getByRole("dialog", { name: "Quitar Rappi de Pizzería Sur" }));
  expect(await dialog.findByText(/No se pudo comprobar/)).toBeInTheDocument();
  state(
    [channel("glovo")],
    [change("remove", "incomplete", { failed_step: "convoy_objects", error_code: "CONVOY_UNAVAILABLE" })],
  );
  await user.click(dialog.getByRole("button", { name: "Quitar Rappi" }));
  const rappi = within(await card("Rappi"));
  expect(rappi.getByText("Sin terminar de quitar")).toBeInTheDocument();
  expect(rappi.getByText(/borrar la entrada de pedidos en Convoy/)).toBeInTheDocument();
  expect(rappi.getByText(/Convoy no respondió/)).toBeInTheDocument();
  expect(sent(REMOVE)).toHaveLength(1);

  const again = rappi.getByRole("button", { name: "Reintentar quitar Rappi" });
  state([channel("glovo")], [change("remove", "succeeded")]);
  await user.click(again);
  expect(await screen.findByText("Rappi se quitó.")).toBeInTheDocument();
  expect(sent(retry)).toHaveLength(1);
  expect(screen.queryByRole("article", { name: "Rappi" })).toBeNull();
  expect(screen.getByRole("cell", { name: "Terminó bien" })).toBeInTheDocument();
});

it("lets a channel that was not completely added be retried or removed", async () => {
  state(
    [channel("rappi", null), channel("glovo")],
    [change("add", "incomplete", { failed_step: null, error_code: "TENANT_NOT_ACTIVE" })],
  );
  open();
  const rappi = within(await card("Rappi"));
  expect(rappi.getByText("El canal no se terminó de agregar")).toBeInTheDocument();
  expect(rappi.getByText(/El comercio no estaba activo/)).toBeInTheDocument();
  expect(rappi.getAllByRole("button").map((item) => item.getAttribute("aria-label"))).toEqual([
    "Reintentar agregar Rappi",
    "Quitar Rappi",
  ]);
});

it("offers to disable the only channel instead of removing it", async () => {
  state([channel("rappi")]);
  open();
  await user.click(await button("Quitar Rappi"));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText(/es el único canal/)).toBeInTheDocument();
  expect(dialog.queryByRole("button", { name: "Quitar Rappi" })).toBeNull();
  await user.click(dialog.getByRole("button", { name: "Desactivar Rappi" }));
  expect(screen.getByRole("dialog", { name: /^Desactivar Rappi/ })).toBeInTheDocument();
  expect(sent(IMPACT)).toEqual([]);
});

it("finds out that it became the only channel", async () => {
  answers[REMOVE] = [[409, { code: "LAST_CHANNEL" }]];
  open();
  await user.click(await button("Quitar Rappi"));
  await screen.findByText(/No hay pedidos sin entregar/);
  state([channel("rappi")]);
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Quitar Rappi" }));
  expect(await screen.findByText(/es el único canal/)).toBeInTheDocument();
});

it.each([
  ["suspended", /Reactivalo para cambiar/],
  ["suspending", /operación de licencia sin terminar/],
  ["provisioning_failed", /cuando el alta termina bien/],
])("changes nothing while the tenant is %s", async (status, text) => {
  state([channel("rappi"), channel("glovo")], [], status);
  open();
  for (const name of ["Agregar canal", "Cambiar secreto de Rappi", "Quitar Rappi"]) {
    const action = await button(name);
    expect(action).toHaveAttribute("aria-disabled", "true");
    expect(action).toHaveAccessibleDescription(text);
    await user.click(action);
    expect(screen.queryByRole("dialog")).toBeNull();
  }
});

it("has no actions for who can only read", async () => {
  state([channel("rappi")], [change("remove", "incomplete", { channel: "glovo" })]);
  open("read");
  expect(await card("Glovo")).toBeInTheDocument();
  expect(screen.getAllByRole("button").map((item) => item.textContent)).toEqual(["Copiar"]);
});

const CONNECTED = { environment: "sandbox", status: "connected", error_code: null };
const CONNECTION = "/admin/tenants/1/channels/rappi/connection";

it("disconnects after a confirmation if the orders cannot be counted", async () => {
  state([channel("rappi", "configured", { connection: CONNECTED })]);
  answers[`DELETE ${CONNECTION}?confirm_open_orders=false`] = [
    [409, { code: "TENANT_INSTANCE_OUTDATED" }],
  ];
  const accepted = `DELETE ${CONNECTION}?confirm_open_orders=true`;
  answers[accepted] = [[202, change("disconnect", "queued")]];
  open();
  await user.click(await button("Desconectar Rappi"));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.queryByRole("checkbox")).toBeNull();
  await user.click(dialog.getByRole("button", { name: "Desconectar Rappi" }));
  await user.click(await dialog.findByRole("checkbox"));
  await user.click(dialog.getByRole("button", { name: "Desconectar Rappi" }));
  await waitFor(() => expect(sent(accepted)).toHaveLength(1));
});

it("sends the date that the person saw, and forgets the keys after an error", async () => {
  state([channel("rappi", "configured", { connection: CONNECTED })]);
  answers[`GET ${CONNECTION}`] = [
    [
      200,
      {
        channel: "rappi", webhook_url: "https://hooks.test/x", countries: ["AR", "CL"],
        status: "connected", environment: "sandbox", country: "CL", store_id: "31",
        chain_id: null, error_code: null, checked_at: null, change: null,
        configured_at: "2026-01-02T12:00:00Z",
      },
    ],
  ];
  answers[`PUT ${CONNECTION}`] = [[409, { code: "STALE_DATA" }]];
  open();
  await user.click(await button("Reemplazar conexión de Rappi"));
  const dialog = within(screen.getByRole("dialog"));
  await waitFor(() => expect(dialog.getByLabelText("Local")).toHaveValue("31"));
  await user.type(dialog.getByLabelText("Usuario de la integración"), "client");
  await user.type(dialog.getByLabelText("Clave de la integración"), "key");
  await user.click(dialog.getByRole("button", { name: "Reemplazar conexión de Rappi" }));
  expect(await dialog.findByText(/Los datos cambiaron/)).toBeInTheDocument();
  expect(sent(`PUT ${CONNECTION}`)[0]?.body).toEqual({
    environment: "sandbox", country: "CL", store_id: "31", client_id: "client",
    client_secret: "key", chain_id: null, webhook_secret: null,
    expected_configured_at: "2026-01-02T12:00:00Z",
  });
  expect(dialog.getByLabelText("Clave de la integración")).toHaveValue("");
  expect(dialog.getByLabelText("Usuario de la integración")).toHaveValue("client");
});
