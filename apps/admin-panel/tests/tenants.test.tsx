import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { TenantListing } from "@/components/tenants/listing";
import { TenantSummary } from "@/components/tenants/summary";
import { TenantFrame } from "@/components/tenants/tenant-frame";
import { TenantUsers } from "@/components/tenants/users";
import { OperatorProvider } from "@/lib/session";

const push = vi.fn();
const router = { push };
let search = "";
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/tenants/1",
  useSearchParams: () => new URLSearchParams(search),
}));

/** What the API answers to each operation. */
let answers: Record<string, [number, unknown]>;
const calls: string[] = [];

beforeEach(() => {
  push.mockReset();
  calls.length = 0;
  search = "";
  answers = { "GET /admin/plans": [200, { items: [{ code: "starter", max_sources: 2 }] }] };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const operation = `${init.method} ${url.replace("/api", "")}`;
      calls.push(operation);
      const [status, body] = answers[operation] ?? [500, {}];
      return new Response(JSON.stringify(body), { status });
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

const open = (content: React.ReactNode) =>
  render(
    <OperatorProvider value={{ id: "1", email: "ana@x.test", role: "admin" }}>
      <SWRConfig value={{ provider: () => new Map() }}>{content}</SWRConfig>
    </OperatorProvider>,
  );
const page = (changes = {}) => ({ items: [], page: 1, page_size: 25, total: 0, ...changes });

const row = (number: number) => ({
  tenant_id: String(number),
  name: `Comercio ${number}`,
  slug: `comercio-${number}`,
  country_code: "AR",
  plan_code: "starter",
  status: "active",
  created_at: "2026-01-02T12:00:00Z",
  channels_active: 1,
  channels_total: 2,
});

const tenant = (changes = {}) => ({
  ...row(1),
  updated_at: "2026-01-02T12:00:00Z",
  current_attempt: null,
  channels: [{ channel: "rappi", credential_status: "pending_credentials" }],
  component_references: { redis_db_index: 0 },
  health: [],
  ...changes,
});

const license = (changes = {}) => ({
  tenant_id: "1",
  tenant_status: "active",
  plan_code: "pro",
  max_sources: 5,
  enabled_sources: 1,
  license: { status: "active", plan_code: "pro", checked_at: "2026-01-02T12:00:00Z" },
  mismatches: [],
  current_operation: null,
  ...changes,
});

function openTenant(content: React.ReactNode) {
  open(<TenantFrame id="1">{content}</TenantFrame>);
}

it("asks for the filters and the page of the address, and leaves out what is not an option", async () => {
  search = "search=sur&country_code=BR&status=active&page=2";
  const address = "GET /admin/tenants?search=sur&status=active&page=2";
  answers[address] = [200, page({ items: [row(26)], page: 2, total: 51 })];
  open(<TenantListing />);
  expect(await screen.findByText("Página 2 de 3")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Siguiente" })).toHaveAttribute(
    "href",
    "/tenants?search=sur&status=active&page=3",
  );
  expect(screen.getByRole("link", { name: "Anterior" })).toHaveAttribute(
    "href",
    "/tenants?search=sur&status=active",
  );
  // Another filter starts again from the first page.
  await userEvent.selectOptions(screen.getByLabelText("País"), "PE");
  await userEvent.click(screen.getByRole("button", { name: "Buscar" }));
  expect(push).toHaveBeenCalledWith("/tenants?search=sur&country_code=PE&status=active");
});

it("tells apart a page that does not exist, no matches and no tenants", async () => {
  for (const [address, total, text] of [
    ["page=9", 3, "Esta página no existe"],
    ["search=x", 0, "Ningún comercio coincide"],
    ["", 0, "Todavía no hay comercios"],
  ] as const) {
    search = address;
    const query = address.startsWith("search") ? "search=x&page=1" : address || "page=1";
    answers[`GET /admin/tenants?${query}`] = [200, page({ total })];
    const { unmount } = open(<TenantListing />);
    expect(await screen.findByText(text)).toBeInTheDocument();
    unmount();
  }
});

it("keeps the chosen plan when the plans cannot be read", async () => {
  search = "plan_code=pro";
  answers["GET /admin/plans"] = [503, { code: "LICENSE_SERVICE_UNAVAILABLE" }];
  answers["GET /admin/tenants?plan_code=pro&page=1"] = [200, page({ items: [row(1)], total: 1 })];
  open(<TenantListing />);
  expect(await screen.findByText(/faltan los planes/)).toBeInTheDocument();
  expect(screen.getByLabelText("Plan")).toHaveValue("pro");
  expect(await screen.findByRole("link", { name: "Comercio 1" })).toBeInTheDocument();
});

it("does not take silence from Keygate as a state, and shows the differences", async () => {
  answers["GET /admin/tenants/1"] = [200, tenant()];
  answers["GET /admin/tenants/1/provisioning-attempts"] = [200, { items: [] }];
  const path = "GET /admin/tenants/1/license";
  answers[path] = [
    200,
    license({ license: { status: "unavailable", plan_code: null, checked_at: "2026-01-02T12:00:00Z" } }),
  ];
  openTenant(<TenantSummary />);
  expect(await screen.findByText("Keygate no respondió")).toBeInTheDocument();
  expect(screen.getByText("1 de 5 (último límite conocido)")).toBeInTheDocument();
  answers[path] = [
    200,
    license({
      license: { status: "suspended", plan_code: "starter", checked_at: "2026-01-02T12:00:00Z" },
      mismatches: ["license_status", "license_plan"],
    }),
  ];
  await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
  expect(
    await screen.findByText(/^El plan es pro en la plataforma y starter en Keygate/),
  ).toBeInTheDocument();
  expect(screen.getByText("Suspendida")).toBeInTheDocument();
  // An index 0 is a reference, not the lack of one.
  const references = screen.getByRole("region", { name: "Referencias en cada servicio" });
  expect(within(references).getByText("0")).toBeInTheDocument();
  expect(within(references).getAllByText("Sin crear")).toHaveLength(6);
});

it("keeps the last health when a new check fails", async () => {
  const check = { component: "convoy", status: "healthy", checked_at: "2026-01-02T12:00:00Z" };
  answers["GET /admin/tenants/1"] = [200, tenant({ health: [check] })];
  answers["POST /admin/tenants/1/health-checks"] = [409, { code: "INVALID_TENANT_STATUS" }];
  openTenant(<TenantSummary />);
  await userEvent.click(await screen.findByRole("button", { name: "Comprobar ahora" }));
  expect(await screen.findByText("No se pudo comprobar la salud")).toBeInTheDocument();
  expect(screen.getByText("Funciona")).toBeInTheDocument();
});

it("does not ask an instance that does not exist yet", async () => {
  answers["GET /admin/tenants/1"] = [200, tenant({ status: "provisioning_failed" })];
  openTenant(<TenantUsers />);
  expect(await screen.findByText("Todavía no está disponible")).toBeInTheDocument();
  expect(screen.getByText("Alta fallida")).toBeInTheDocument();
  expect(calls).toEqual(["GET /admin/tenants/1"]);
});

it("shows the state of each user, and does not count the revoked ones", async () => {
  answers["GET /admin/tenants/1"] = [200, tenant()];
  const user = (email: string, changes = {}) => ({
    id: email,
    email,
    role: "write",
    status: "pending",
    password_expires_at: null,
    created_at: "2026-01-02T12:00:00Z",
    revoked_at: null,
    ...changes,
  });
  answers["GET /admin/tenants/1/users"] = [
    200,
    {
      limit: 3,
      items: [
        user("a@x.test", { status: "active" }),
        user("b@x.test", { password_expires_at: "2999-01-01T00:00:00Z" }),
        user("c@x.test", { password_expires_at: "2020-01-01T00:00:00Z" }),
        user("d@x.test", { status: "revoked", revoked_at: "2026-01-03T00:00:00Z" }),
      ],
    },
  ];
  openTenant(<TenantUsers />);
  expect(await screen.findByText(/^3 de 3 usuarios/)).toBeInTheDocument();
  for (const [email, text] of [
    ["a@x.test", "Activo"],
    ["b@x.test", "Falta cambiar"],
    ["c@x.test", "Venció"],
    ["d@x.test", "Revocado"],
  ] as const) {
    expect(screen.getByRole("row", { name: new RegExp(email) })).toHaveTextContent(text);
  }
  await waitFor(() => expect(calls).toHaveLength(2));
});
