import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { NewTenantScreen } from "@/components/tenants/new-tenant";
import { Provisioning } from "@/components/tenants/provisioning";
import { Rename } from "@/components/tenants/rename";
import { TenantFrame } from "@/components/tenants/tenant-frame";
import { failureText, stepName } from "@/lib/provisioning";
import { OperatorProvider } from "@/lib/session";

const push = vi.fn();
const router = { push };
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/tenants/1" }));

type Answer = [number, unknown] | "lost";
/** What the API answers to each operation. The last one repeats. */
let answers: Record<string, Answer[]>;
const calls: { operation: string; body: unknown; key?: string }[] = [];
const sent = (operation: string) => calls.filter((call) => call.operation === operation);

beforeEach(() => {
  push.mockReset();
  calls.length = 0;
  const plans = [
    { code: "starter", max_sources: 2 },
    { code: "pro", max_sources: 5 },
    { code: "roto", max_sources: null },
  ];
  answers = { "GET /admin/plans": [[200, { items: plans }]] };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const operation = `${init.method} ${url.replace("/api", "")}`;
      calls.push({
        operation,
        body: init.body && JSON.parse(String(init.body)),
        key: (init.headers as Record<string, string>)["Idempotency-Key"],
      });
      const queue = answers[operation] ?? [[500, {}]];
      const answer = queue.length > 1 ? queue.shift() : queue[0];
      if (!answer || answer === "lost") throw new TypeError("Failed to fetch");
      return new Response(JSON.stringify(answer[1]), { status: answer[0] });
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

const open = (content: React.ReactNode, role: "admin" | "read" = "admin") =>
  render(
    <OperatorProvider value={{ id: "1", email: "ana@x.test", role }}>
      <SWRConfig value={{ provider: () => new Map() }}>{content}</SWRConfig>
    </OperatorProvider>,
  );

const CREATE = "POST /admin/tenants";
const user = userEvent.setup();
const submit = () => user.click(screen.getByRole("button", { name: "Dar de alta" }));

async function fill() {
  await screen.findByRole("option", { name: "starter (hasta 2 canales)" });
  await user.type(screen.getByLabelText("Nombre"), " Pizzería Sur ");
  await user.selectOptions(screen.getByLabelText("País"), "CL");
  await user.selectOptions(screen.getByLabelText("Plan"), "starter");
  await user.click(screen.getByLabelText("Rappi"));
}

it("does not send a form with something missing, and goes to the first problem", async () => {
  open(<NewTenantScreen />);
  await submit();
  for (const text of ["Escribí el nombre.", "Elegí el país.", "Elegí el plan."])
    expect(screen.getByText(text)).toBeInTheDocument();
  expect(screen.getByText("Elegí al menos un canal.")).toBeInTheDocument();
  expect(screen.getByLabelText("Nombre")).toHaveFocus();
  expect(sent(CREATE)).toEqual([]);
});

it("says the limit of the plan at once, and does not send more channels", async () => {
  open(<NewTenantScreen />);
  await fill();
  expect(screen.getByRole("option", { name: /roto/ })).toBeDisabled();
  await user.click(screen.getByLabelText("Glovo"));
  expect(screen.queryByText(/permite 2/)).toBeNull();
  await user.click(screen.getByLabelText("Cabify"));
  expect(screen.getByRole("group", { name: "Canales" })).toHaveAccessibleDescription(
    /El plan starter permite 2 y elegiste 3/,
  );
  await submit();
  expect(sent(CREATE)).toEqual([]);
  await user.selectOptions(screen.getByLabelText("Plan"), "pro");
  expect(screen.queryByText(/permite 2/)).toBeNull();
});

it("accepts up to three users, without repeating them", async () => {
  answers[CREATE] = [
    [422, { code: "VALIDATION_ERROR", errors: [{ field: "initial_users.1.email", message: "x" }] }],
  ];
  open(<NewTenantScreen />);
  await fill();
  const add = screen.getByRole("button", { name: "Agregar usuario" });
  await user.click(add);
  expect(screen.getByLabelText("Correo del usuario 1")).toHaveFocus();
  await user.keyboard("ana@x.test");
  await user.click(add);
  await user.keyboard("Ana@x.test");
  await user.click(add);
  await user.keyboard("mal");
  expect(add).toHaveAttribute("aria-disabled", "true");
  await user.click(add);
  expect(screen.getAllByLabelText(/^Correo/)).toHaveLength(3);
  await submit();
  expect(screen.getByLabelText("Correo del usuario 2")).toHaveAccessibleDescription(/ya está/);
  expect(screen.getByLabelText("Correo del usuario 3")).toHaveAccessibleDescription(/no es válido/);
  expect(sent(CREATE)).toEqual([]);

  await user.click(screen.getByRole("button", { name: "Quitar usuario 2" }));
  expect(add).toHaveFocus();
  await user.clear(screen.getByLabelText("Correo del usuario 2"));
  await user.type(screen.getByLabelText("Correo del usuario 2"), "leo@x.test");
  await user.selectOptions(screen.getByLabelText("Rol del usuario 2"), "read");
  await submit();
  expect(sent(CREATE)[0]?.body).toEqual({
    name: "Pizzería Sur",
    country_code: "CL",
    plan_code: "starter",
    channels: ["rappi"],
    initial_users: [
      { email: "ana@x.test", role: "admin" },
      { email: "leo@x.test", role: "read" },
    ],
  });
  // The API is stricter with the emails, and says which one.
  await waitFor(() => expect(screen.getByLabelText("Correo del usuario 2")).toHaveFocus());
  expect(screen.getByLabelText("Correo del usuario 2")).toHaveAccessibleDescription(/no es válido/);
});

it("repeats the same key until it is known what happened", async () => {
  answers[CREATE] = [
    "lost",
    [503, { code: "SERVICE_UNAVAILABLE" }],
    [409, { code: "IDEMPOTENCY_KEY_REUSED" }],
    [201, { tenant_id: "7" }],
  ];
  open(<NewTenantScreen />);
  await fill();
  for (const text of [/No hubo respuesta/, /no está disponible/, /Un envío anterior sí llegó/]) {
    await submit();
    expect(await screen.findByText(text)).toBeInTheDocument();
  }
  expect(push).not.toHaveBeenCalled();
  await submit();
  await waitFor(() => expect(push).toHaveBeenCalledWith("/tenants/7"));
  const keys = sent(CREATE).map((call) => call.key);
  expect(new Set(keys.slice(0, 3)).size).toBe(1);
  expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
  expect(keys[3]).not.toBe(keys[0]);
});

it("does not show the form to who can only read", () => {
  open(<NewTenantScreen />, "read");
  expect(screen.getByText(/Tu rol no permite/)).toBeInTheDocument();
  expect(screen.queryByRole("textbox")).toBeNull();
});

// --- The progress

const DETAIL = "GET /admin/tenants/1";
const ATTEMPTS = `${DETAIL}/provisioning-attempts`;
const RETRY = "POST /admin/tenants/1/provisioning-attempts";

const tenant = (status: string, attempt = "a", name = "Sur") => ({
  tenant_id: "1",
  name,
  status,
  current_attempt: { attempt_id: attempt },
});
const step = (step_key: string, status: string) => ({ step_key, status, step_order: 1 });
const attempt = (changes = {}) => ({
  attempt_id: "a",
  status: "failed",
  cleanup_status: "succeeded",
  failed_step: "convoy_source:rappi",
  error_code: "CONVOY_UNAVAILABLE",
  error_message: "internal text",
  cleanup: { status: "succeeded", retryable: false },
  steps: [step("prepare_secrets", "succeeded"), step("convoy_source:rappi", "failed")],
  ...changes,
});
const follow = (role?: "admin" | "read") =>
  open(
    <TenantFrame id="1">
      <Provisioning />
      <Rename />
    </TenantFrame>,
    role,
  );

it("follows the steps by itself until the end", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    answers[DETAIL] = [[200, tenant("provisioning")], [200, tenant("active")]];
    answers[`${ATTEMPTS}/a`] = [
      [200, attempt({ status: "queued", steps: [] })],
      [200, attempt({
        status: "running",
        steps: [step("prepare_secrets", "succeeded"), step("n8n_workflow:rappi", "running")],
      })],
      [200, attempt({ status: "succeeded", steps: [step("prepare_secrets", "succeeded")] })],
    ];
    follow();
    expect(await screen.findByText("En espera. Todavía no empezó.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cambiar nombre" })).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(screen.getByText("Paso 2 de 2: Crear el flujo en n8n (Rappi).")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(2100));
    // It stays in sight, although the tenant is already active.
    expect(screen.getByText(/El alta terminó bien/)).toBeInTheDocument();
    expect(screen.getByText("Activo")).toBeInTheDocument();
    const before = calls.length;
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(calls).toHaveLength(before);
  } finally {
    vi.useRealTimers();
  }
});

it("offers the cleanup first, and the provisioning after it", async () => {
  answers[DETAIL] = [[200, tenant("provisioning_failed")]];
  const cleanup = (status: string) => ({
    cleanup_status: status,
    cleanup: { status, retryable: status === "failed" },
  });
  answers[`${ATTEMPTS}/a`] = [[200, attempt(cleanup("failed"))]];
  answers[`${RETRY}/a/cleanup-retries`] = [[202, attempt(cleanup("pending"))]];
  follow();
  expect(
    await screen.findByText("El alta falló en el paso: Preparar la entrada de pedidos (Rappi)"),
  ).toBeInTheDocument();
  expect(screen.getByText(/^Convoy no respondió/)).toBeInTheDocument();
  expect(screen.getByText("CONVOY_UNAVAILABLE")).toBeInTheDocument();
  expect(screen.queryByText(/internal text/)).toBeNull();
  expect(screen.queryByRole("button", { name: "Reintentar el alta" })).toBeNull();

  answers[`${ATTEMPTS}/a`] = [[200, attempt(cleanup("succeeded"))]];
  await user.click(screen.getByRole("button", { name: "Reintentar la limpieza" }));
  expect(await screen.findByText(/Se está borrando/)).toBeInTheDocument();
  expect(
    await screen.findByRole("button", { name: "Reintentar el alta" }, { timeout: 4000 }),
  ).toBeInTheDocument();
});

it("retries with one key for each failed attempt", async () => {
  answers[DETAIL] = [[200, tenant("provisioning_failed")]];
  answers[`${ATTEMPTS}/a`] = [[200, attempt()]];
  answers[`${ATTEMPTS}/b`] = [[200, attempt({ attempt_id: "b" })]];
  answers[RETRY] = ["lost", [201, { attempt_id: "b" }], [409, { code: "TENANT_NOT_FAILED" }]];
  follow();
  const button = () => screen.findByRole("button", { name: "Reintentar el alta" });
  await user.click(await button());
  expect(await screen.findByText(/No hubo respuesta/)).toBeInTheDocument();
  answers[DETAIL] = [[200, tenant("provisioning_failed", "b")]];
  await user.click(await button());
  await waitFor(() => expect(sent(`${ATTEMPTS}/b`)).toHaveLength(1));
  await user.click(await button());
  expect(await screen.findByText(/Solo se puede reintentar/)).toBeInTheDocument();
  const keys = sent(RETRY).map((call) => call.key);
  expect(keys[1]).toBe(keys[0]);
  expect(keys[2]).not.toBe(keys[0]);
});

it("explains the failure to who can only read, without the actions", async () => {
  answers[DETAIL] = [[200, tenant("provisioning_failed")]];
  answers[`${ATTEMPTS}/a`] = [[200, attempt()]];
  follow("read");
  expect(await screen.findByText(/^Convoy no respondió/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});

it("has a text for every step of a provisioning, and for any failure", () => {
  expect(stepName("convoy_source:rappi")).toBe("Preparar la entrada de pedidos (Rappi)");
  expect(stepName("newer_step")).toBe("newer_step");
  expect(failureText("KEYGATE_REQUEST_FAILED")).toMatch(/^Keygate no hizo/);
  expect(failureText("REDIS_CAPACITY_EXHAUSTED")).toMatch(/Redis/);
  for (const code of ["", "PROVISIONING_ERROR"]) expect(failureText(code)).toMatch(/algo interno/);
});

// --- The name

it("shows the current name when somebody else changed it, and does not send it again", async () => {
  answers[DETAIL] = [[200, tenant("active")]];
  answers["PATCH /admin/tenants/1"] = [
    [409, { code: "STALE_DATA" }],
    [200, { tenant_id: "1", name: "Mío", slug: "sur" }],
  ];
  follow();
  await user.click(await screen.findByRole("button", { name: "Cambiar nombre" }));
  const dialog = screen.getByRole("dialog");
  const input = within(dialog).getByLabelText("Nombre nuevo");
  const save = within(dialog).getByRole("button", { name: "Guardar nombre" });
  await user.clear(input);
  await user.click(save);
  expect(input).toHaveAccessibleDescription(/Escribí el nombre/);
  await user.type(input, " Mío ");
  answers[DETAIL] = [[200, tenant("active", "a", "De otra persona")]];
  await user.click(save);
  expect(await within(dialog).findByText("De otra persona")).toBeInTheDocument();
  expect(within(dialog).getByText(/Los datos cambiaron/)).toBeInTheDocument();
  expect(input).toHaveValue(" Mío ");
  expect(sent("PATCH /admin/tenants/1")).toHaveLength(1);

  answers[DETAIL] = [[200, tenant("active", "a", "Mío")]];
  await user.click(save);
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.getByRole("heading", { level: 1, name: "Mío" })).toBeInTheDocument();
  expect(sent("PATCH /admin/tenants/1").map((call) => call.body)).toEqual([
    { name: "Mío", expected_name: "Sur" },
    { name: "Mío", expected_name: "De otra persona" },
  ]);
});
