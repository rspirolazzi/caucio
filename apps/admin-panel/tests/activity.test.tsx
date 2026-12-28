import { readFileSync } from "node:fs";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Activity } from "@/components/activity";
import messages from "@/i18n/es-AR.json";

let search = "";
const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(search),
}));

type Answer = [number, unknown];
let answers: Record<string, Answer | ((query: URLSearchParams) => Answer)>;
const calls: { path: string; query: Record<string, string> }[] = [];
const asked = (path: string) => calls.filter((call) => call.path === path);

const LIST = "/admin/activity";
const TENANTS = "/admin/tenants";
const ID = "7f0c1c1e-0000-4000-8000-000000000001";
const OTHER = "7f0c1c1e-0000-4000-8000-000000000002";

const entry = (id: string, changes = {}) => ({
  id,
  occurred_at: "2026-01-02T12:00:00Z",
  actor: "ana@x.test",
  action: "suspendTenant",
  tenant_id: ID,
  tenant_name: "Pizzería Sur",
  target_type: null,
  target_id: null,
  outcome: "succeeded",
  operation_status: null,
  error_code: null,
  correlation_id: `ref-${id}`,
  ...changes,
});
const page = (items: unknown[], next_cursor: string | null = null): Answer => [
  200,
  { items, next_cursor },
];
const tenants = (...found: [id: string, name: string, slug: string][]): Answer => [
  200,
  { items: found.map(([tenant_id, name, slug]) => ({ tenant_id, name, slug })), total: found.length },
];

beforeEach(() => {
  search = "";
  calls.length = 0;
  push.mockReset();
  answers = {
    [LIST]: page([entry("1")]),
    "/admin/operators": [200, { items: [{ id: "op-1", email: "ana@x.test" }] }],
    [`${TENANTS}/${ID}`]: [200, { tenant_id: ID, name: "Pizzería Sur" }],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (address: string) => {
      const url = new URL(address, "http://x.test");
      const path = url.pathname.replace("/api", "");
      calls.push({ path, query: Object.fromEntries(url.searchParams) });
      const answer = answers[path] ?? [500, {}];
      const [status, body] = typeof answer === "function" ? answer(url.searchParams) : answer;
      return new Response(JSON.stringify(body), { status });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const person = userEvent.setup();
const row = (id: string) => screen.findByRole("row", { name: new RegExp(`ref-${id}$`) });
const open = () =>
  render(
    <SWRConfig value={{ provider: () => new Map() }}>
      <Activity />
    </SWRConfig>,
  );

it("tells who did what, on what and how it ended", async () => {
  answers[LIST] = page([
    entry("1"),
    entry("2", { action: "addChannel", target_type: "channel", target_id: "rappi", outcome: "accepted", operation_status: "incomplete" }),
    entry("3", { action: "updateOperator", tenant_id: null, tenant_name: null, target_type: "operator", target_id: "op-1", outcome: "rejected", error_code: "LAST_ADMIN" }),
    entry("4", { action: "login", actor: null, tenant_id: null, outcome: "rejected", error_code: "NEW_CODE" }),
    entry("5", { actor: "server", action: "newAction", outcome: null }),
    entry("6", { action: "createTenant", operation_status: "failed" }),
    entry("7", { outcome: "accepted" }),
    entry("8", { action: "createTenantUser", target_type: "panel_user", target_id: "user-1", outcome: "failed", error_code: "INTERNAL_ERROR" }),
  ]);
  open();
  expect(await row("1")).toHaveTextContent(/ana@x.test.*Suspender el comercio.*Pizzería Sur.*—.*Hecha/);
  expect(screen.getAllByRole("link", { name: "Pizzería Sur" })[0]).toHaveAttribute("href", `/tenants/${ID}`);
  expect(await row("2")).toHaveTextContent(/Agregar un canal.*Rappi.*Quedó incompleta/);
  await waitFor(async () => expect(await row("3")).toHaveTextContent(/operador.*ana@x.test.*Rechazada.*único administrador/));
  expect(await row("4")).toHaveTextContent(/Cuenta no reconocida.*Ingresar.*Rechazada.*NEW_CODE/);
  expect(await row("5")).toHaveTextContent(/Comandos del servidor.*newAction.*Sin confirmar/);
  expect(screen.getByText(/se cortó antes de guardar/)).toBeInTheDocument();
  expect(await row("6")).toHaveTextContent(/Dar de alta el comercio.*Falló/);
  expect(await row("7")).toHaveTextContent("Aceptada");
  expect(await row("8")).toHaveTextContent(/Usuario user-1.*Falló/);
});

it("sends the filters of the address, with whole days", async () => {
  search = `tenant_id=${ID}&actor=ana@x.test&from=2026-01-02&to=2026-01-03`;
  open();
  await row("1");
  expect(asked(LIST)[0]?.query).toEqual({
    tenant_id: ID,
    actor: "ana@x.test",
    from: new Date(2026, 0, 2).toISOString(),
    to: new Date(2026, 0, 4).toISOString(),
  });
  await waitFor(() => expect(screen.getByLabelText("Comercio")).toHaveValue("Pizzería Sur"));
  expect(screen.getByLabelText("Autor")).toHaveValue("ana@x.test");
  // The tenant stays without looking for it again.
  await person.click(screen.getByRole("button", { name: "Buscar" }));
  expect(new URLSearchParams(push.mock.calls[0]?.[0].split("?")[1]).get("tenant_id")).toBe(ID);
  expect(asked(TENANTS)).toEqual([]);
});

it("leaves out what is not valid in the address", async () => {
  search = "tenant_id=other&from=ayer&to=2026-13-40";
  open();
  await row("1");
  expect(asked(LIST)[0]?.query).toEqual({});
});

it("finds the tenant by what the person writes", async () => {
  answers[TENANTS] = (query) => {
    const text = query.get("search") ?? "";
    if (text === "nada") return tenants();
    return tenants([OTHER, "Pizzería Sur 2", "pizzeria-sur-2"], [ID, "Pizzería Sur", "pizzeria-sur"]);
  };
  open();
  const field = screen.getByLabelText("Comercio");
  const submit = screen.getByRole("button", { name: "Buscar" });
  await person.type(field, "nada{Enter}");
  await waitFor(() => expect(field).toHaveAccessibleDescription(/Ningún comercio coincide/));
  await person.clear(field);
  await person.type(field, "pizz");
  await person.click(submit);
  await waitFor(() => expect(field).toHaveAccessibleDescription(/Pizzería Sur 2 \(pizzeria-sur-2\), Pizz/));
  expect(push).not.toHaveBeenCalled();
  for (const text of ["pizzería sur", "pizzeria-sur"]) {
    push.mockReset();
    await person.clear(field);
    await person.type(field, text);
    await person.click(submit);
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/activity?tenant_id=${ID}`));
  }
  answers[TENANTS] = [503, { code: "SERVICE_UNAVAILABLE" }];
  await person.type(field, "x{Enter}");
  await waitFor(() => expect(field).toHaveAccessibleDescription(/no está disponible/));
});

it("does not search a period that ends before it starts", async () => {
  search = "from=2026-01-05&to=2026-01-05";
  open();
  await row("1");
  const from = screen.getByLabelText("Desde el día");
  await person.clear(from);
  await person.type(from, "2026-01-06");
  await person.click(screen.getByRole("button", { name: "Buscar" }));
  expect(from).toHaveAccessibleDescription(/posterior al último día/);
  expect(push).not.toHaveBeenCalled();
});

it("moves between pages", async () => {
  answers[LIST] = (query) =>
    query.get("cursor") === "1" ? page([entry("2")]) : page([entry("1")], "1");
  open();
  await row("1");
  await person.click(screen.getByRole("button", { name: "Siguiente" }));
  await row("2");
  expect(screen.queryByRole("button", { name: "Siguiente" })).toBeNull();
  await person.click(screen.getByRole("button", { name: "Anterior" }));
  await row("1");
});

it("says that it could not be read, and not that there is nothing", async () => {
  answers[LIST] = [503, { code: "SERVICE_UNAVAILABLE" }];
  open();
  expect(await screen.findByText("No se pudo leer la actividad")).toBeInTheDocument();
  expect(screen.queryByText(/No hay actividad/)).toBeNull();
});

it("has a name for every action that the panel can record", () => {
  const paths = readFileSync("src/lib/api/schema.d.ts", "utf-8").split(/^ {4}"(?=\/)/m);
  const actions = paths
    .filter((path) => /^\/(admin|auth)\//.test(path))
    .flatMap((path) => [...path.matchAll(/^ {8}(?:post|put|patch|delete): operations\["(\w+)"\]/gm)])
    .map((match) => match[1]);
  expect(actions.length).toBeGreaterThan(25);
  const nameless = [...actions, "lockAccount"].filter((name) => !(`activityAction.${name}` in messages));
  expect(nameless).toEqual([]);
});
