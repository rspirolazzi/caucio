import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { TenantIngestion } from "@/components/tenants/ingestion";
import { TenantFrame } from "@/components/tenants/tenant-frame";
import { OperatorProvider } from "@/lib/session";

let search = "";
const push = vi.fn();
vi.mock("next/navigation", () => ({
  usePathname: () => "/tenants/1/ingestion",
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(search),
}));

type Answer = [number, unknown];
/** What the API answers to the end of each address. */
let answers: Record<string, Answer | ((query: URLSearchParams) => Answer)>;
const calls: { name: string; query: Record<string, string> }[] = [];
const last = (name: string) => calls.filter((call) => call.name === name).at(-1)?.query;

const metric = (changes = {}) => ({
  channel: "rappi",
  received: 9,
  delivered: 5,
  failed: 2,
  discarded: 1,
  retried: 1,
  last_error: "internal ana@x.test",
  truncated: false,
  ...changes,
});
const delivery = (id: string, status = "delivered") => ({
  event_id: `evt-${id}`,
  channel: "rappi",
  delivery_id: id,
  status,
  attempts: 3,
  last_error: "internal ana@x.test",
  received_at: "2026-01-02T12:00:00Z",
  delivered_at: null,
});
const metrics = (...items: unknown[]): Answer => [
  200,
  { tenant_id: "1", from: "2026-01-01T12:00:00Z", to: "2026-01-02T12:00:00Z", items },
];
const deliveries = (items: unknown[], more = {}): Answer => [
  200,
  { items, next_cursor: null, truncated: false, ...more },
];
const alerts = (...items: unknown[]): Answer => [200, { items, next_cursor: null }];

beforeEach(() => {
  search = "";
  calls.length = 0;
  push.mockReset();
  answers = {
    "1": [
      200,
      { tenant_id: "1", name: "Sur", status: "active", channels: [{ channel: "rappi" }] },
    ],
    "webhook-metrics": metrics(metric()),
    "webhook-deliveries": deliveries([delivery("a")]),
    "ingestion-alerts": alerts(),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (address: string) => {
      const url = new URL(address, "http://panel.test");
      const name = url.pathname.split("/").at(-1) as string;
      calls.push({ name, query: Object.fromEntries(url.searchParams) });
      const answer = answers[name] ?? [500, {}];
      const [status, body] = typeof answer === "function" ? answer(url.searchParams) : answer;
      return new Response(JSON.stringify(body), { status });
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

const person = userEvent.setup();
const section = (name: string) => screen.findByRole("region", { name });
const page = () => (
  <OperatorProvider value={{ id: "1", email: "op@x.test", role: "read" }}>
    <SWRConfig value={{ provider: () => new Map() }}>
      <TenantFrame id="1">
        <TenantIngestion />
      </TenantFrame>
    </SWRConfig>
  </OperatorProvider>
);

it("shows the counts, the deliveries and the alerts, without the text of other services", async () => {
  answers["webhook-deliveries"] = deliveries(
    ["delivered", "failed", "discarded", "received"].map((status) => delivery(status, status)),
  );
  answers["ingestion-alerts"] = alerts({
    id: "1",
    channel: "rappi",
    raw_status: "en_viaje",
    external_order_id: "R-1",
    detected_at: "2026-01-02T12:00:00Z",
  });
  const { container } = render(page());
  const counts = within(await section("Cantidades por canal"));
  const row = await counts.findByRole("row", { name: /Rappi/ });
  expect(within(row).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
    "9",
    "5",
    "2",
    "1",
  ]);
  const list = await section("Entregas");
  for (const text of ["Entregado", "Fallido", "Descartado", "En camino"]) {
    expect(await within(list).findByText(text)).toBeInTheDocument();
  }
  const unknown = await section("Estados sin reconocer");
  expect(await within(unknown).findByRole("row", { name: /en_viaje/ })).toHaveTextContent("R-1");
  expect(container).not.toHaveTextContent("ana@x.test");
  expect(last("ingestion-alerts")).toEqual({ resolved: "false" });
});

it("asks for the period and the filters of the address, the same for both", async () => {
  search = "period=week&channel=rappi&status=failed";
  render(page());
  await waitFor(() => expect(last("webhook-deliveries")).toBeDefined());
  const { from, to, ...filters } = last("webhook-deliveries") as Record<string, string>;
  expect(filters).toEqual({ channel: "rappi", status: "failed" });
  expect(Date.parse(to ?? "") - Date.parse(from ?? "")).toBe(7 * 24 * 3_600_000);
  expect(last("webhook-metrics")).toEqual({ from, to, channel: "rappi" });
  expect(last("ingestion-alerts")).toEqual({ channel: "rappi", resolved: "false" });

  await person.selectOptions(screen.getByLabelText("Período"), "Últimos 30 días");
  await person.selectOptions(screen.getByLabelText("Resultado"), "Todos");
  expect(push).not.toHaveBeenCalled();
  await person.click(screen.getByRole("button", { name: "Actualizar" }));
  expect(push).toHaveBeenCalledWith("/tenants/1/ingestion?period=month&channel=rappi");
  // Also what was already seen is asked again.
  await waitFor(() => expect(last("webhook-metrics")?.to).not.toBe(to));
});

it("leaves out of the address what is not an option", async () => {
  search = "period=year&channel=otro&status=x";
  render(page());
  await waitFor(() => expect(last("webhook-deliveries")).toBeDefined());
  expect(Object.keys(last("webhook-deliveries") ?? {}).sort()).toEqual(["from", "to"]);
  expect(await screen.findByLabelText("Período")).toHaveValue("day");
});

it("says that the counts are not complete", async () => {
  answers["webhook-metrics"] = metrics(metric({ truncated: true, received: 1000 }));
  answers["webhook-deliveries"] = deliveries([delivery("a")], { truncated: true });
  render(page());
  expect(await screen.findByText("Las cantidades están incompletas")).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "1000 o más" })).toBeInTheDocument();
  expect(await screen.findByText(/entregas más antiguas que no se muestran/)).toBeInTheDocument();
});

it("shows no zeros nor empty lists for what could not be read", async () => {
  answers["webhook-metrics"] = [503, { code: "CONVOY_UNAVAILABLE" }];
  answers["webhook-deliveries"] = [503, { code: "CONVOY_UNAVAILABLE" }];
  render(page());
  const counts = within(await section("Cantidades por canal"));
  expect(await counts.findByText(/Convoy no respondió/)).toBeInTheDocument();
  expect(counts.queryByRole("table")).toBeNull();
  expect(await screen.findByText("Convoy no mostró las entregas")).toBeInTheDocument();
  expect(screen.queryByText("No hay entregas con estos filtros.")).toBeNull();
  // The rest works.
  expect(await screen.findByText("No hay estados sin reconocer.")).toBeInTheDocument();
  answers["webhook-metrics"] = metrics(metric());
  await person.click(counts.getByRole("button", { name: "Reintentar" }));
  expect(await counts.findByRole("row", { name: /Rappi/ })).toBeInTheDocument();
});

it("goes through the pages of the same period", async () => {
  answers["webhook-deliveries"] = (query) =>
    query.get("cursor") === "50"
      ? deliveries([delivery("old")])
      : deliveries([delivery("new")], { next_cursor: "50" });
  render(page());
  const list = within(await section("Entregas"));
  expect(await list.findByText("evt-new")).toBeInTheDocument();
  const { to } = last("webhook-deliveries") as Record<string, string>;
  await person.click(list.getByRole("button", { name: "Siguiente" }));
  expect(await list.findByText("evt-old")).toBeInTheDocument();
  expect(last("webhook-deliveries")).toMatchObject({ cursor: "50", to });
  expect(list.queryByRole("button", { name: "Siguiente" })).toBeNull();
  await person.click(list.getByRole("button", { name: "Anterior" }));
  expect(await list.findByText("evt-new")).toBeInTheDocument();
  expect(list.queryByRole("button", { name: "Anterior" })).toBeNull();
});
