import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { TenantFrame } from "@/components/tenants/tenant-frame";
import { TenantUsers } from "@/components/tenants/users";
import { OperatorProvider } from "@/lib/session";

vi.mock("next/navigation", () => ({ usePathname: () => "/tenants/1/users" }));

/** What the API answers to each operation. The last one repeats. */
let answers: Record<string, [number, unknown][]>;
const calls: { operation: string; body: unknown }[] = [];
const sent = (operation: string) => calls.filter((call) => call.operation === operation);

const TENANT = "GET /admin/tenants/1";
const USERS = `${TENANT}/users`;
const CREATE = "POST /admin/tenants/1/users";
const ROLE = "PATCH /admin/tenants/1/users/ana";
const REVOKE = "DELETE /admin/tenants/1/users/ana";
const RESET = "POST /admin/tenants/1/users/ana/temporary-password";

const user = (id: string, role = "write", status = "active") => ({
  id,
  email: `${id}@x.test`,
  role,
  status,
  password_expires_at: null,
  created_at: "2026-01-02T12:00:00Z",
  revoked_at: null,
});
const list = (...items: unknown[]) => {
  answers[USERS] = [[200, { limit: 3, items }]];
};
const inStatus = (status: string) => {
  answers[TENANT] = [[200, { tenant_id: "1", name: "Pizzería Sur", status, channels: [] }]];
};
const issued = (id: string) => ({
  user: user(id, "write", "pending"),
  temporary_password: "Tmp-shown-once",
  expires_at: "2026-01-09T12:00:00Z",
});

beforeEach(() => {
  calls.length = 0;
  answers = {};
  inStatus("active");
  list(user("ana", "admin"), user("bea"));
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const name = `${init.method} ${url.replace("/api", "")}`;
      calls.push({ operation: name, body: init.body && JSON.parse(String(init.body)) });
      const queue = answers[name] ?? [[500, {}]];
      const [status, body] = (queue.length > 1 ? queue.shift() : queue[0]) as [number, unknown];
      return new Response(status === 204 ? null : JSON.stringify(body), { status });
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

const person = userEvent.setup();
const button = (name: string) => screen.findByRole("button", { name });
const dialog = (name: string | RegExp) => screen.findByRole("dialog", { name });
const open = (role: "admin" | "read" = "admin") =>
  render(
    <OperatorProvider value={{ id: "1", email: "op@x.test", role }}>
      <SWRConfig value={{ provider: () => new Map() }}>
        <TenantFrame id="1">
          <TenantUsers />
        </TenantFrame>
      </SWRConfig>
    </OperatorProvider>,
  );

it("creates a user and shows its password once", async () => {
  answers[CREATE] = [[201, issued("carla")]];
  open();
  const opener = await button("Agregar usuario");
  await person.click(opener);
  const form = within(await dialog("Agregar un usuario a Pizzería Sur"));
  await person.click(form.getByRole("button", { name: "Crear usuario" }));
  expect(form.getByLabelText("Correo")).toHaveFocus();
  expect(form.getByLabelText("Correo")).toHaveAccessibleDescription(/no es válido/);
  expect(form.getByLabelText("Rol")).toHaveAccessibleDescription(/Elegí el rol/);
  expect(sent(CREATE)).toEqual([]);
  await person.type(form.getByLabelText("Correo"), " carla@x.test ");
  await person.selectOptions(form.getByLabelText("Rol"), "Escritura");
  list(user("ana", "admin"), user("bea"), user("carla", "write", "pending"));
  await person.click(form.getByRole("button", { name: "Crear usuario" }));
  expect(await dialog("Contraseña temporal de carla@x.test")).toHaveTextContent("Tmp-shown-once");
  expect(screen.getAllByRole("dialog")).toHaveLength(1);
  expect(sent(CREATE).map((call) => call.body)).toEqual([{ email: "carla@x.test", role: "write" }]);
  const reload = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(reload);
  expect(reload.defaultPrevented).toBe(true);

  await person.click(await button("Cerrar"));
  await person.click(await button("Volver a verla"));
  expect(screen.getByText("Tmp-shown-once")).toBeInTheDocument();
  await person.click(await button("Cerrar"));
  await person.click(await button("Ya la guardé"));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByText("Tmp-shown-once")).toBeNull();
  expect(opener).toHaveFocus();
  // There is no room for more.
  await waitFor(() => expect(opener).toHaveAccessibleDescription(/máximo de usuarios/));
  await person.click(opener);
  expect(screen.queryByRole("dialog")).toBeNull();
});

it.each([
  [422, { code: "VALIDATION_ERROR", errors: [{ field: "email", message: "x" }] }, /no es válido/],
  [422, { code: "MAX_USERS_REACHED" }, /llegó al máximo/],
  [409, { code: "USER_ALREADY_EXISTS" }, /generale una nueva/],
])("says why it did not create the user (%s %j)", async (status, body, text) => {
  answers[CREATE] = [[status, body]];
  open();
  await person.click(await button("Agregar usuario"));
  const form = within(await dialog(/Agregar un usuario/));
  await person.type(form.getByLabelText("Correo"), "carla@x.test");
  await person.selectOptions(form.getByLabelText("Rol"), "Lectura");
  await person.click(form.getByRole("button", { name: "Crear usuario" }));
  expect(await form.findByText(text)).toBeInTheDocument();
  expect(form.getByLabelText("Correo")).toHaveValue("carla@x.test");
  await waitFor(() => expect(sent(USERS)).toHaveLength(2));
});

it("changes a role from the one that the person sees", async () => {
  answers[ROLE] = [
    [409, { code: "STALE_DATA" }],
    [200, user("ana", "write")],
  ];
  open();
  await person.click(await button("Cambiar rol de ana@x.test"));
  const form = within(await dialog("Cambiar el rol de ana@x.test"));
  const submit = form.getByRole("button", { name: "Cambiar rol" });
  await person.click(submit);
  expect(form.getByLabelText("Rol nuevo")).toHaveAccessibleDescription(/distinto del actual/);
  expect(form.queryByText(/único administrador/)).toBeNull();
  await person.selectOptions(form.getByLabelText("Rol nuevo"), "Escritura");
  expect(form.getByText(/único administrador/)).toBeInTheDocument();
  list(user("ana", "read"), user("bea"));
  await person.click(submit);
  expect(await form.findByText("Rol actual: Lectura.")).toBeInTheDocument();
  expect(await form.findByText(/Los datos cambiaron/)).toBeInTheDocument();
  await person.click(submit);
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(sent(ROLE).map((call) => call.body)).toEqual([
    { role: "write", expected_role: "admin" },
    { role: "write", expected_role: "read" },
  ]);
});

it("revokes, with a warning if nobody else can manage the tenant", async () => {
  answers[REVOKE] = [[204, null]];
  list(user("ana", "admin"), user("bea", "admin", "revoked"), user("carla"));
  open();
  await person.click(await button("Revocar carla@x.test"));
  expect(await dialog(/Revocar a carla/)).not.toHaveTextContent(/único administrador/);
  await person.click(await button("Cancelar"));
  await person.click(await button("Revocar ana@x.test"));
  const confirm = await dialog("Revocar a ana@x.test en Pizzería Sur");
  expect(confirm).toHaveTextContent(/único administrador/);
  expect(sent(REVOKE)).toEqual([]);
  list(user("ana", "admin", "revoked"), user("carla"));
  await person.click(within(confirm).getByRole("button", { name: "Revocar usuario" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.getByRole("row", { name: /ana@x.test/ })).toHaveTextContent("Revocado");
  expect(screen.queryByRole("button", { name: "Revocar ana@x.test" })).toBeNull();
});

it("makes another password, and keeps it if the list fails", async () => {
  answers[RESET] = [[200, issued("ana")]];
  open();
  await person.click(await button("Nueva contraseña temporal para ana@x.test"));
  const form = within(await dialog("Generar una contraseña temporal para ana@x.test"));
  answers[USERS] = [[503, { code: "TENANT_INSTANCE_UNAVAILABLE" }]];
  await person.click(form.getByRole("button", { name: "Generar contraseña" }));
  expect(await screen.findByText("No se pudieron leer los usuarios")).toBeInTheDocument();
  expect(await dialog(/^Contraseña temporal/)).toHaveTextContent("Tmp-shown-once");
});

it.each([
  ["suspended", /Reactivalo para cambiar/],
  ["reactivating", /operación de licencia sin terminar/],
])("changes nothing while the tenant is %s", async (status, text) => {
  inStatus(status);
  open();
  for (const name of ["Agregar usuario", "Cambiar rol de bea@x.test", "Revocar bea@x.test"]) {
    const action = await button(name);
    expect(action).toHaveAttribute("aria-disabled", "true");
    expect(action).toHaveAccessibleDescription(text);
    await person.click(action);
    expect(screen.queryByRole("dialog")).toBeNull();
  }
});

it("has no actions for who can only read", async () => {
  open("read");
  expect(await screen.findByRole("row", { name: /ana@x.test/ })).toBeInTheDocument();
  expect(screen.queryAllByRole("button")).toEqual([]);
  expect(screen.queryByRole("columnheader", { name: "Acciones" })).toBeNull();
});
