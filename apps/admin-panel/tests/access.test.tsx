import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LoginForm } from "@/components/access/login-form";
import { PanelShell } from "@/components/access/panel-shell";
import { SetupScreen } from "@/components/access/setup-screen";
import { Button } from "@/components/button";
import { request } from "@/lib/api/client";
import { AdminOnly, safeDestination } from "@/lib/session";

const replace = vi.fn();
const router = { replace };
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/" }));

const session = (changes = {}) => ({
  stage: "active",
  pending: [],
  operator: { id: "1", email: "ana@example.com", role: "admin" },
  expires_at: "2027-01-01T00:00:00Z",
  ...changes,
});

/** What the API answers to each operation. A list is used in order, and its last one stays. */
let answers: Record<string, [number, unknown][]>;
const calls: { operation: string; body: unknown }[] = [];

beforeEach(() => {
  replace.mockReset();
  calls.length = 0;
  answers = {};
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const operation = `${init.method} ${url.replace("/api", "")}`;
      calls.push({ operation, body: init.body && JSON.parse(String(init.body)) });
      const list = answers[operation] ?? [];
      const [status, body] = (list.length > 1 ? list.shift() : list[0]) ?? [500, {}];
      return new Response(status === 204 ? null : JSON.stringify(body), { status });
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

const open = (content: React.ReactNode) =>
  render(<SWRConfig value={{ provider: () => new Map() }}>{content}</SWRConfig>);
const type = (label: string, text: string) => userEvent.type(screen.getByLabelText(label), text);
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));
const LOST: [number, unknown] = [401, { code: "UNAUTHORIZED" }];

describe("login", () => {
  it("sends the code only when there is one, and clears it after a rejection", async () => {
    answers["POST /auth/login"] = [
      [401, { code: "INVALID_CREDENTIALS" }],
      [200, session()],
    ];
    const onLogin = vi.fn();
    open(<LoginForm onLogin={onLogin} />);
    await type("Correo", "ana@example.com");
    await type("Contraseña", "secreta");
    await type("Código", "123456");
    await press("Ingresar");
    expect(await screen.findByRole("alert")).toHaveTextContent("bloqueado por unos minutos");
    expect(screen.getByLabelText("Código")).toHaveValue("");
    expect(screen.getByLabelText("Contraseña")).toHaveValue("secreta");
    await press("Ingresar");
    await waitFor(() => expect(onLogin).toHaveBeenCalledWith(session()));
    expect(calls.map((call) => call.body)).toEqual([
      { email: "ana@example.com", password: "secreta", code: "123456" },
      { email: "ana@example.com", password: "secreta" },
    ]);
  });

  it("only goes back to the panel itself", () => {
    const origin = "https://panel.example.com";
    expect(safeDestination("/tenants?status=active", origin)).toBe("/tenants?status=active");
    for (const other of [undefined, "https://evil.example", "//evil.example", "/\\evil.example",
      "javascript:alert(1)", "http://["]) {
      expect(safeDestination(other, origin)).toBe("/");
    }
  });
});

describe("setup", () => {
  it("checks the password before sending it", async () => {
    answers["GET /auth/session"] = [[200, session({ stage: "setup", pending: ["password", "mfa"] })]];
    open(<SetupScreen />);
    await screen.findByLabelText("Contraseña nueva");
    await type("Contraseña nueva", "corta");
    await press("Cambiar contraseña");
    expect(screen.getByLabelText("Contraseña nueva")).toHaveFocus();
    expect(screen.getByLabelText("Contraseña nueva")).toBeInvalid();
    await type("Contraseña nueva", " pero ahora larga");
    await press("Cambiar contraseña");
    expect(screen.getByLabelText("Repetí la contraseña")).toBeInvalid();
    expect(calls.every((call) => call.operation.startsWith("GET"))).toBe(true);
  });

  it("shows the codes until the person says that they were kept", async () => {
    answers["GET /auth/session"] = [[200, session({ stage: "setup", pending: ["mfa"] })]];
    answers["POST /auth/setup/mfa"] = [[200, { secret: "ABCD", otpauth_uri: "otpauth://totp/x" }]];
    answers["POST /auth/setup/mfa/confirm"] = [
      [200, { session: session(), recovery_codes: ["aaaa-bbbb", "cccc-dddd"] }],
    ];
    open(<SetupScreen />);
    await userEvent.click(await screen.findByRole("button", { name: "Mostrar código QR" }));
    expect(await screen.findByRole("img", { name: /QR/ })).toBeInTheDocument();
    expect(screen.getByText("ABCD")).toBeInTheDocument();
    await type("Código de 6 números que muestra la app", "123 456");
    await press("Confirmar código");
    expect(await screen.findByText(/aaaa-bbbb/)).toHaveTextContent("cccc-dddd");
    expect(calls.at(-1)?.body).toEqual({ code: "123456" });
    await press("Entrar al panel");
    await press("Volver a los códigos");
    expect(screen.getByText(/aaaa-bbbb/)).toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
    await press("Entrar al panel");
    await press("Ya los guardé, entrar");
    expect(replace).toHaveBeenCalledWith("/");
  });

  it("goes back to the login when its session ends", async () => {
    answers["GET /auth/session"] = [LOST];
    open(<SetupScreen />);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
  });
});

describe("panel", () => {
  const page = (
    <PanelShell>
      <input aria-label="Motivo" />
      <Button onClick={() => void act().catch(() => {})}>Suspender</Button>
      <AdminOnly>Solo administradores</AdminOnly>
    </PanelShell>
  );
  const act = () =>
    request("post", "/admin/tenants/{tenant_id}/reactivate", {
      path: { tenant_id: "1" },
    } as Parameters<typeof request<"post", "/admin/tenants/{tenant_id}/reactivate">>[2]);

  it("shows nothing without a session, and returns to the same page", async () => {
    window.history.replaceState(null, "", "/tenants?status=active");
    answers["GET /auth/session"] = [LOST];
    open(page);
    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith("/login?next=%2Ftenants%3Fstatus%3Dactive"),
    );
    expect(screen.queryByLabelText("Motivo")).toBeNull();
    window.history.replaceState(null, "", "/");
  });

  it("shows nothing until the setup is complete", async () => {
    answers["GET /auth/session"] = [[200, session({ stage: "setup", pending: ["mfa"] })]];
    open(page);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/setup"));
    expect(screen.queryByLabelText("Motivo")).toBeNull();
  });

  it("hides the actions from the read role", async () => {
    answers["GET /auth/session"] = [[200, session()]];
    const { unmount } = open(page);
    expect(await screen.findByText("Solo administradores")).toBeInTheDocument();
    unmount();
    const operator = { id: "2", email: "leo@example.com", role: "read" };
    answers["GET /auth/session"] = [[200, session({ operator })]];
    open(page);
    expect(await screen.findByText("Lectura")).toBeInTheDocument();
    expect(screen.queryByText("Solo administradores")).toBeNull();
  });

  it("logs in over the page: keeps what was typed and does not repeat the action", async () => {
    answers["GET /auth/session"] = [[200, session()]];
    answers["POST /admin/tenants/1/reactivate"] = [LOST];
    answers["POST /auth/login"] = [[200, session()]];
    open(page);
    await userEvent.type(await screen.findByLabelText("Motivo"), "Falta de pago");
    await press("Suspender");
    expect(await screen.findByRole("dialog", { name: "La sesión terminó" })).toBeInTheDocument();
    expect(screen.getByLabelText("Correo")).toHaveValue("ana@example.com");
    // Escape does not leave the page without a session.
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await type("Contraseña", "secreta");
    await press("Ingresar");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByLabelText("Motivo")).toHaveValue("Falta de pago");
    expect(calls.filter((call) => call.operation.endsWith("reactivate"))).toHaveLength(1);
  });

  it("says when it could not log out", async () => {
    answers["GET /auth/session"] = [[200, session()]];
    answers["POST /auth/logout"] = [[503, { code: "SERVICE_UNAVAILABLE" }]];
    open(page);
    await userEvent.click(await screen.findByRole("button", { name: "Cerrar sesión" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo cerrar la sesión");
  });
});
