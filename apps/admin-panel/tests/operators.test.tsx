import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Operators } from "@/components/operators/operators";
import { OperatorProvider } from "@/lib/session";

/** What the API answers to each operation. The last one repeats. */
let answers: Record<string, [number, unknown][]>;
const calls: { operation: string; body: unknown }[] = [];
const sent = (operation: string) => calls.filter((call) => call.operation === operation);

const LIST = "GET /admin/operators";
const CREATE = "POST /admin/operators";
const UPDATE = "PATCH /admin/operators/bea";
const RESET = "POST /admin/operators/bea/reset-access";

const operator = (id: string, changes = {}) => ({
  id,
  email: `${id}@x.test`,
  role: "admin",
  status: "active",
  setup_pending: false,
  locked: false,
  last_login_at: null,
  created_at: "2026-01-02T12:00:00Z",
  ...changes,
});
const list = (...items: unknown[]) => {
  answers[LIST] = [[200, { items }]];
};
const issued = (id: string) => ({
  operator: operator(id, { setup_pending: true }),
  temporary_password: "Tmp-shown-once",
  expires_at: "2026-01-09T12:00:00Z",
});

beforeEach(() => {
  calls.length = 0;
  answers = {};
  list(operator("me"), operator("bea"));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const name = `${init.method} ${url.replace("/api", "")}`;
      calls.push({ operation: name, body: init.body && JSON.parse(String(init.body)) });
      const queue = answers[name] ?? [[500, {}]];
      const [status, body] = (queue.length > 1 ? queue.shift() : queue[0]) as [number, unknown];
      return new Response(JSON.stringify(body), { status });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const person = userEvent.setup();
const button = (name: string) => screen.findByRole("button", { name });
const dialog = (name: string | RegExp) => screen.findByRole("dialog", { name });
const row = (id: string) => screen.getByRole("row", { name: new RegExp(`${id}@x.test`) });
const open = (role: "admin" | "read" = "admin") =>
  render(
    <OperatorProvider value={{ id: "me", email: "me@x.test", role }}>
      <SWRConfig value={{ provider: () => new Map() }}>
        <Operators />
      </SWRConfig>
    </OperatorProvider>,
  );

it("creates an operator and shows the password once", async () => {
  answers[CREATE] = [
    [409, { code: "OPERATOR_ALREADY_EXISTS" }],
    [201, issued("carla")],
  ];
  open();
  await person.click(await button("Agregar operador"));
  const form = within(await dialog("Agregar un operador"));
  const submit = form.getByRole("button", { name: "Crear operador" });
  await person.click(submit);
  expect(form.getByLabelText("Correo")).toHaveFocus();
  expect(form.getByLabelText("Rol")).toHaveAccessibleDescription(/Elegí el rol/);
  expect(sent(CREATE)).toEqual([]);
  await person.type(form.getByLabelText("Correo"), " carla@x.test ");
  await person.selectOptions(form.getByLabelText("Rol"), "Lectura");
  await person.click(submit);
  expect(await form.findByText(/Ya hay un operador/)).toBeInTheDocument();
  await person.click(submit);
  expect(await dialog("Contraseña temporal de carla@x.test")).toHaveTextContent("Tmp-shown-once");
  expect(sent(CREATE).at(-1)?.body).toEqual({ email: "carla@x.test", role: "read" });
  await person.click(await button("Cerrar"));
  await person.click(await button("Ya la guardé"));
  expect(screen.queryByText("Tmp-shown-once")).toBeNull();
});

it("changes a role from what the person sees", async () => {
  answers[UPDATE] = [
    [409, { code: "STALE_DATA" }],
    [200, operator("bea", { role: "read" })],
  ];
  open();
  await person.click(await button("Cambiar rol de bea@x.test"));
  const form = within(await dialog("Cambiar el rol de bea@x.test"));
  const submit = form.getByRole("button", { name: "Cambiar rol" });
  await person.click(submit);
  expect(form.getByLabelText("Rol nuevo")).toHaveAccessibleDescription(/distinto del actual/);
  await person.selectOptions(form.getByLabelText("Rol nuevo"), "Lectura");
  // Meanwhile, somebody else locked the account out.
  list(operator("me"), operator("bea", { status: "disabled" }));
  await person.click(submit);
  expect(await form.findByText(/Los datos cambiaron/)).toBeInTheDocument();
  await person.click(submit);
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent(UPDATE).map((call) => call.body)).toEqual([
    { role: "read", status: "active", expected_role: "admin", expected_status: "active" },
    { role: "read", status: "disabled", expected_role: "admin", expected_status: "disabled" },
  ]);
});

it("disables an account, and activates it again", async () => {
  answers[UPDATE] = [[200, {}]];
  open();
  await person.click(await button("Desactivar a bea@x.test"));
  const confirm = await dialog("Desactivar a bea@x.test");
  expect(confirm).toHaveTextContent(/Se cierran sus sesiones/);
  expect(confirm).not.toHaveTextContent(/tu propia cuenta/);
  list(operator("me"), operator("bea", { status: "disabled" }));
  await person.click(within(confirm).getByRole("button", { name: "Desactivar operador" }));
  await person.click(await button("Volver a activar a bea@x.test"));
  expect(row("bea")).toHaveTextContent("Desactivado");
  expect(within(row("bea")).getAllByRole("button")).toHaveLength(1);
  await person.click(await button("Activar operador"));
  await waitFor(() => expect(sent(UPDATE)).toHaveLength(2));
  expect(sent(UPDATE).map((call) => call.body)).toEqual([
    { role: "admin", status: "disabled", expected_role: "admin", expected_status: "active" },
    { role: "admin", status: "active", expected_role: "admin", expected_status: "disabled" },
  ]);
});

it("resets the access of another one, and not the own one", async () => {
  answers[RESET] = [[200, issued("bea")]];
  open();
  const own = await button("Restablecer acceso de me@x.test");
  expect(own).toHaveAccessibleDescription(/Pedíselo a otro administrador/);
  await person.click(own);
  expect(screen.queryByRole("dialog")).toBeNull();
  await person.click(await button("Restablecer acceso de bea@x.test"));
  const confirm = await dialog("Restablecer el acceso de bea@x.test");
  await person.click(within(confirm).getByRole("button", { name: "Restablecer acceso" }));
  expect(await dialog(/^Contraseña temporal de bea/)).toHaveTextContent("Tmp-shown-once");
});

it("leaves the panel after changing the own account", async () => {
  const replace = vi.fn();
  vi.stubGlobal("location", { ...window.location, replace });
  answers["PATCH /admin/operators/me"] = [[200, {}]];
  open();
  await person.click(await button("Desactivar a me@x.test"));
  expect(await dialog("Desactivar a me@x.test")).toHaveTextContent(/Tu sesión se va a cerrar/);
  await person.click(await button("Desactivar operador"));
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
  expect(sent(LIST)).toHaveLength(1);
});

it("does not let the only administrator go", async () => {
  list(operator("me"), operator("bea", { status: "disabled" }), operator("carla", { role: "read" }));
  open();
  for (const name of ["Cambiar rol de", "Restablecer acceso de", "Desactivar a"]) {
    const action = await button(`${name} me@x.test`);
    expect(action).toHaveAccessibleDescription(/único administrador activo/);
    await person.click(action);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await button(`${name} carla@x.test`)).not.toHaveAttribute("aria-disabled");
  }
});

it("tells how each account is, also to who only reads", async () => {
  list(
    operator("me", { last_login_at: "2026-01-03T12:00:00Z" }),
    operator("bea", { setup_pending: true }),
    operator("carla", { locked: true, setup_pending: true }),
  );
  open("read");
  expect(await screen.findByRole("row", { name: /tu cuenta/ })).toHaveTextContent(/Activo.*3 ene/);
  expect(row("bea")).toHaveTextContent(/Falta configurar el acceso.*Nunca/);
  expect(row("carla")).toHaveTextContent("Bloqueado por intentos fallidos");
  expect(screen.queryAllByRole("button")).toEqual([]);
});
