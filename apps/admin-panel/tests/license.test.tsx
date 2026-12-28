import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { TenantLicense } from "@/components/tenants/license-screen";
import { TenantFrame } from "@/components/tenants/tenant-frame";
import { auditDetails, licenseStepName } from "@/lib/licensing";
import { OperatorProvider } from "@/lib/session";

vi.mock("next/navigation", () => ({ usePathname: () => "/tenants/1/license" }));

type Answer = [number, unknown] | "lost";
/** What the API answers to each operation. The last one repeats. */
let answers: Record<string, Answer[]>;
const calls: { operation: string; body: unknown }[] = [];
const sent = (operation: string) => calls.filter((call) => call.operation === operation);

const TENANT = "GET /admin/tenants/1";
const LICENSE = `${TENANT}/license`;
const HISTORY = `${TENANT}/license-audit?limit=20`;
const OPERATION = `${TENANT}/license-operations/op`;
const SUSPEND = "POST /admin/tenants/1/suspend";
const PLAN = "PUT /admin/tenants/1/plan";

const tenant = (status = "active", name = "Pizzería  Sur") => ({ tenant_id: "1", name, status });
const license = (changes = {}) => ({
  tenant_id: "1",
  tenant_status: "active",
  plan_code: "pro",
  max_sources: 5,
  enabled_sources: 3,
  license: { status: "active", plan_code: "pro", checked_at: "2026-01-02T12:00:00Z" },
  mismatches: [],
  current_operation: null,
  ...changes,
});
const step = (step_key: string, status: string, error_code: string | null = null) => ({
  step_key,
  status,
  error_code,
  attempts: 1,
});
const operation = (status: string, changes = {}) => ({
  operation_id: "op",
  tenant_id: "1",
  action: "suspend",
  status,
  requested_by: "ana@x.test",
  created_at: "2026-01-02T12:00:00Z",
  steps: [step("keygate_license", "succeeded"), step("n8n_workflows", "pending")],
  ...changes,
});
const entry = (id: string, changes = {}) => ({
  id,
  action: "suspend",
  outcome: "requested",
  actor: "ana@x.test",
  reason: "Falta de pago",
  occurred_at: "2026-01-02T12:00:00Z",
  details: {},
  ...changes,
});

/** The tenant and its license, as they are read together. */
function state(status: string, current: unknown = null, changes = {}) {
  answers[TENANT] = [[200, tenant(status)]];
  answers[LICENSE] = [[200, license({ tenant_status: status, current_operation: current, ...changes })]];
}

beforeEach(() => {
  calls.length = 0;
  const plans = [
    { code: "starter", max_sources: 2 },
    { code: "pro", max_sources: 5 },
  ];
  answers = {
    "GET /admin/plans": [[200, { items: plans }]],
    [HISTORY]: [[200, { items: [], next_cursor: null }]],
  };
  state("active");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const name = `${init.method} ${url.replace("/api", "")}`;
      calls.push({ operation: name, body: init.body && JSON.parse(String(init.body)) });
      const queue = answers[name] ?? [[500, {}]];
      const answer = queue.length > 1 ? queue.shift() : queue[0];
      if (!answer || answer === "lost") throw new TypeError("Failed to fetch");
      return new Response(JSON.stringify(answer[1]), { status: answer[0] });
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

const user = userEvent.setup();
const button = (name: string) => screen.findByRole("button", { name });
const open = (role: "admin" | "read" = "admin") =>
  render(
    <OperatorProvider value={{ id: "1", email: "ana@x.test", role }}>
      <SWRConfig value={{ provider: () => new Map() }}>
        <TenantFrame id="1">
          <TenantLicense />
        </TenantFrame>
      </SWRConfig>
    </OperatorProvider>,
  );

it("suspends only with a reason and the name of the tenant", async () => {
  open();
  await user.click(await button("Suspender"));
  const dialog = screen.getByRole("dialog", { name: /^Suspender Pizzería/ });
  expect(dialog).toHaveTextContent("No recibe pedidos de ningún canal");
  const submit = within(dialog).getByRole("button", { name: "Suspender comercio" });
  const reason = within(dialog).getByLabelText("Motivo");
  const name = within(dialog).getByLabelText(/^Para confirmar/);
  await user.click(submit);
  expect(reason).toHaveAccessibleDescription(/al menos 3 caracteres/);
  expect(name).toHaveAccessibleDescription(/No coincide/);
  expect(reason).toHaveFocus();
  await user.type(reason, "  ab  ");
  await user.type(name, "pizzería sur");
  await user.click(submit);
  expect(reason).toHaveAccessibleDescription(/al menos 3 caracteres/);
  expect(name).toHaveAccessibleDescription(/No coincide/);
  expect(sent(SUSPEND)).toEqual([]);

  await user.type(reason, "c ");
  await user.clear(name);
  // The page shows the two spaces of the name as one.
  await user.type(name, "Pizzería Sur");
  answers[SUSPEND] = [[202, operation("queued")]];
  answers[OPERATION] = [[200, operation("queued")]];
  state("suspending", operation("queued"));
  await user.click(submit);
  expect(await screen.findByText("En espera. Todavía no empezó.")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(sent(SUSPEND)[0]?.body).toEqual({ reason: "ab  c" });
  const waiting = await button("Suspender");
  expect(waiting).toHaveAccessibleDescription(/operación sin terminar/);
  await user.click(waiting);
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("follows the operation until the end, and the rest of the page with it", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    state("suspending", operation("running"));
    answers[OPERATION] = [
      [200, operation("running")],
      [200, operation("running")],
      [200, operation("succeeded", { steps: [step("keygate_license", "succeeded")] })],
    ];
    open();
    expect(await screen.findByText("En curso: 1 de 2 pasos listos.")).toBeInTheDocument();
    state("suspended");
    answers[HISTORY] = [[200, { items: [entry("1", { outcome: "succeeded" })], next_cursor: null }]];
    await act(() => vi.advanceTimersByTimeAsync(6500));
    expect(screen.getByText(/La suspensión terminó bien/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reactivar" })).not.toHaveAttribute("aria-disabled");
    expect(screen.getByRole("cell", { name: "Falta de pago" })).toBeInTheDocument();
    const before = calls.length;
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(calls).toHaveLength(before);
  } finally {
    vi.useRealTimers();
  }
});

it("shows an operation that was accepted although the answer was a failure", async () => {
  open();
  await user.click(await button("Suspender"));
  await user.type(screen.getByLabelText("Motivo"), "Falta de pago");
  await user.type(screen.getByLabelText(/^Para confirmar/), "Pizzería Sur");
  answers[SUSPEND] = [[503, { code: "SERVICE_UNAVAILABLE" }]];
  answers[OPERATION] = [[200, operation("queued")]];
  state("suspending", operation("queued"));
  await user.click(screen.getByRole("button", { name: "Suspender comercio" }));
  expect(await screen.findByText("En espera. Todavía no empezó.")).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

it("says which step failed, and retries it", async () => {
  const steps = [step("keygate_license", "succeeded"), step("n8n_workflows", "failed", "N8N_UNHEALTHY")];
  state("suspending", operation("incomplete", { steps }));
  answers[OPERATION] = [[200, operation("incomplete", { steps })]];
  const retry = "POST /admin/tenants/1/license-operations/op/retry";
  answers[retry] = ["lost", [202, operation("queued")]];
  open();
  expect(await screen.findByText("La suspensión quedó incompleta")).toBeInTheDocument();
  expect(screen.getByText(/n8n no respondió/)).toHaveTextContent("N8N_UNHEALTHY");
  expect(screen.getByText("Suspender la licencia en Keygate")).toBeInTheDocument();
  await user.click(await button("Reintentar lo que falta"));
  expect(await screen.findByText(/No hubo respuesta/)).toBeInTheDocument();
  answers[OPERATION] = [[200, operation("queued")]];
  await user.click(await button("Reintentar lo que falta"));
  expect(await screen.findByText("En espera. Todavía no empezó.")).toBeInTheDocument();
  expect(sent(retry)).toHaveLength(2);
});

it("reactivates with an optional reason", async () => {
  state("suspended");
  const reactivate = "POST /admin/tenants/1/reactivate";
  answers[reactivate] = [[409, { code: "LICENSE_REVOKED" }], [200, license()]];
  open();
  await user.click(await button("Reactivar"));
  const submit = screen.getByRole("button", { name: "Reactivar comercio" });
  await user.type(screen.getByLabelText("Motivo (opcional)"), "x");
  await user.click(submit);
  expect(sent(reactivate)).toEqual([]);
  await user.clear(screen.getByLabelText("Motivo (opcional)"));
  await user.click(submit);
  expect(await screen.findByText(/La licencia está revocada/)).toBeInTheDocument();
  state("active");
  await user.click(submit);
  expect(await button("Suspender")).toBeInTheDocument();
  expect(sent(reactivate).map((call) => call.body)).toEqual([{ reason: null }, { reason: null }]);
});

it("says how many channels are too many for a plan, and does not send it", async () => {
  open();
  await user.click(await button("Cambiar plan"));
  const plan = await screen.findByLabelText("Plan nuevo");
  await screen.findByRole("option", { name: /starter/ });
  await user.click(screen.getByRole("button", { name: "Guardar plan" }));
  expect(plan).toHaveAccessibleDescription(/Elegí el plan/);
  await user.selectOptions(plan, "pro");
  expect(plan).toHaveAccessibleDescription(/Ya tiene este plan/);
  await user.selectOptions(plan, "starter");
  expect(plan).toHaveAccessibleDescription(/permite 2 y el comercio usa 3. Hay que desactivar 1 canal/);
  await user.click(screen.getByRole("button", { name: "Guardar plan" }));
  expect(sent(PLAN)).toEqual([]);
});

it("reads the channels again when the API says that they are too many", async () => {
  state("active", null, { enabled_sources: 2 });
  answers[PLAN] = [[409, { code: "PLAN_SOURCE_LIMIT_EXCEEDED" }]];
  open();
  await user.click(await button("Cambiar plan"));
  await screen.findByRole("option", { name: /starter/ });
  await user.selectOptions(screen.getByLabelText("Plan nuevo"), "starter");
  state("active", null, { enabled_sources: 4 });
  await user.click(screen.getByRole("button", { name: "Guardar plan" }));
  expect(await screen.findByText(/Hay que desactivar 2 canales/)).toBeInTheDocument();
  expect(screen.getByText("No se cambió el plan")).toBeInTheDocument();
});

it("does not overwrite a plan that somebody else changed", async () => {
  state("active", null, { enabled_sources: 1, plan_code: "starter" });
  answers["GET /admin/plans"] = [
    [200, { items: ["starter", "pro", "max"].map((code) => ({ code, max_sources: 5 })) }],
  ];
  answers[PLAN] = [[409, { code: "STALE_DATA" }], [200, license({ plan_code: "max" })]];
  open();
  await user.click(await button("Cambiar plan"));
  const dialog = screen.getByRole("dialog");
  await screen.findByRole("option", { name: /max/ });
  await user.selectOptions(screen.getByLabelText("Plan nuevo"), "max");
  state("active", null, { plan_code: "pro" });
  await user.click(screen.getByRole("button", { name: "Guardar plan" }));
  expect(await within(dialog).findByText(/Los datos cambiaron/)).toBeInTheDocument();
  expect(within(dialog).getByText("pro")).toBeInTheDocument();
  expect(sent(PLAN)).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Guardar plan" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(await button("Cambiar plan")).toHaveFocus();
  expect(sent(PLAN).map((call) => call.body)).toEqual([
    { plan_code: "max", expected_plan_code: "starter" },
    { plan_code: "max", expected_plan_code: "pro" },
  ]);
});

it("lets the current plan be sent again to correct Keygate", async () => {
  state("active", null, { mismatches: ["license_plan"] });
  answers[PLAN] = [[200, license()]];
  open();
  await user.click(await button("Cambiar plan"));
  await screen.findByRole("option", { name: /pro/ });
  await user.selectOptions(screen.getByLabelText("Plan nuevo"), "pro");
  await user.click(screen.getByRole("button", { name: "Guardar plan" }));
  await waitFor(() => expect(sent(PLAN)).toHaveLength(1));
});

it("explains why nothing can be done before the provisioning ends", async () => {
  state("provisioning");
  open();
  expect(await screen.findByText(/cuando el alta termina bien/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Suspender" })).toBeNull();
});

it("shows the history to who can only read, without the actions", async () => {
  state("suspending", operation("incomplete"));
  answers[OPERATION] = [[200, operation("incomplete")]];
  answers[HISTORY] = [[200, { items: [entry("1")], next_cursor: "1" }]];
  answers[`${TENANT}/license-audit?limit=20&cursor=1`] = [
    [200, { items: [entry("0", { reason: "Vieja" })], next_cursor: null }],
  ];
  open("read");
  expect(await screen.findByRole("cell", { name: "Falta de pago" })).toBeInTheDocument();
  expect(await screen.findByText("La suspensión quedó incompleta")).toBeInTheDocument();
  for (const name of [/Reintentar/, "Suspender", "Cambiar plan"])
    expect(screen.queryByRole("button", { name })).toBeNull();
  await user.click(await button("Más viejos"));
  expect(await screen.findByRole("cell", { name: "Vieja" })).toBeInTheDocument();
  expect(await button("Más viejos")).toHaveAttribute("aria-disabled", "true");
  await user.click(await button("Más nuevos"));
  expect(await screen.findByRole("cell", { name: "Falta de pago" })).toBeInTheDocument();
});

it("tells in words what each entry of the history says", () => {
  const details = (action: string, values: object) =>
    auditDetails(entry("1", { action, details: values }) as never);
  expect(
    details("change_plan", {
      from_plan: "pro",
      to_plan: "starter",
      excess_sources: 2,
      error_code: "PLAN_SOURCE_LIMIT_EXCEEDED",
    }),
  ).toEqual(["De pro a starter", "Canales de más: 2", "Código: PLAN_SOURCE_LIMIT_EXCEEDED"]);
  expect(details("reactivate", { failed_steps: ["health_check", "ingress_routes"] })).toEqual([
    "Falló: Comprobar la salud, Abrir las direcciones de pedidos y de seguimiento",
  ]);
  expect(details("suspend", {})).toEqual([]);
  const keys = ["keygate_license", "ingress_routes", "convoy_endpoints", "n8n_workflows", "medusa_access"];
  for (const key of keys)
    for (const action of ["suspend", "reactivate"] as const)
      expect(licenseStepName(action, key as never)).not.toBe(key);
});
