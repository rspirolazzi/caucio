import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { act, renderHook } from "@testing-library/react-native";
import type { ReactNode } from "react";
import { AppState } from "react-native";
import messages from "@/i18n/es-AR.json";
import { onAccessLost, request } from "@/lib/api/client";
import { useConnection } from "@/lib/api/connection";
import { ApiError, errorText } from "@/lib/api/errors";
import { TenantProvider } from "@/lib/api/provider";
import { useResource } from "@/lib/api/use-resource";
import { loadToken, saveToken } from "@/lib/storage";

const mockStore = new Map<string, string>();
jest.mock("expo-secure-store", () => ({
  getItemAsync: async (key: string) => mockStore.get(key) ?? null,
  setItemAsync: async (key: string, value: string) => void mockStore.set(key, value),
  deleteItemAsync: async (key: string) => void mockStore.delete(key),
}));

const fetchMock = jest.fn<Promise<Response>, [string, RequestInit]>();
const realFetch = globalThis.fetch;

/** Only what the client reads of an answer. */
const answer = (status: number, body?: unknown, headers: Record<string, string> = {}) =>
  ({
    status,
    ok: status >= 200 && status < 300,
    headers: { get: (name: string) => headers[name] ?? null },
    json: async () => {
      if (body === undefined) throw new SyntaxError("Unexpected end of JSON input");
      return structuredClone(body);
    },
  }) as unknown as Response;

const headersOf = (call: number) => fetchMock.mock.calls[call]?.[1].headers as Record<string, string>;

beforeEach(() => {
  mockStore.clear();
  fetchMock.mockReset();
  globalThis.fetch = fetchMock as unknown as typeof fetch;
});

afterEach(() => {
  jest.useRealTimers();
  globalThis.fetch = realFetch;
});

describe("contract with the API", () => {
  it("has the current types", () => {
    const folder = mkdtempSync(path.join(tmpdir(), "api-types-"));
    try {
      const generated = path.join(folder, "schema.d.ts");
      execFileSync(process.execPath, ["scripts/generate-api-types.mjs", generated]);
      const read = (file: string) => readFileSync(file, "utf-8").replaceAll("\r\n", "\n");
      // To fail with one line instead of the whole file. Run `npm run api:types`.
      expect(read("src/lib/api/schema.d.ts") === read(generated)).toBe(true);
    } finally {
      rmSync(folder, { recursive: true });
    }
  }, 60_000);

  it("has a text for every error code of /panel", () => {
    const source = path.join("..", "medusa-tenant", "src");
    const filesOf = (folder: string) =>
      existsSync(path.join(source, folder))
        ? readdirSync(path.join(source, folder), { recursive: true, encoding: "utf-8" })
            .filter((file) => file.endsWith(".ts"))
            .map((file) => path.join(folder, file))
        : [];
    const files = [
      ...filesOf("lib").filter((file) => /panel-|tenant-access/.test(file)),
      ...filesOf("services").filter((file) =>
        /[\\/](panel|notifications)[\\/]|order-state-/.test(file),
      ),
      ...filesOf(path.join("api", "panel")),
    ];
    const text = files.map((file) => readFileSync(path.join(source, file), "utf-8")).join("\n");
    const contract = path.join("..", "..", "specs", "007-user-panel", "contracts");
    const declared = readFileSync(path.join(contract, "user-panel.openapi.yaml"), "utf-8")
      .split("\n  responses:")[1]
      ?.split("\n  schemas:")[0];
    const codes = new Set([
      ...[...text.matchAll(/Error\(\s*\d{3},\s*"([A-Z_]+)"|\bcode: "([A-Z_]+)"/g)].map(
        (match) => match[1] ?? match[2],
      ),
      ...(declared?.match(/\b[A-Z]+(_[A-Z]+)+\b/g) ?? []),
    ]);
    expect(codes.size).toBeGreaterThan(30);
    expect([...codes].filter((code) => !(`error.${code}` in messages))).toEqual([]);
  });
});

describe("request", () => {
  it("fills the address of the merchant and sends JSON", async () => {
    fetchMock.mockResolvedValueOnce(answer(200, { id: "1" }));
    await request("pizza", "post", "/orders/{order_id}/transitions", {
      path: { order_id: "a/../b" },
      body: { from_status: "CREATED", to_status: "READY", idempotency_key: "k" },
    });
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/pizza/orders/a%2F..%2Fb/transitions");
    expect(init).toMatchObject({ method: "POST", cache: "no-store" });
    expect(headersOf(0)).toEqual({ Accept: "application/json", "Content-Type": "application/json" });
  });

  it("repeats the filters with several values and leaves out the empty ones", async () => {
    fetchMock.mockResolvedValueOnce(answer(200, { items: [], next_cursor: null }));
    await request("pizza", "get", "/orders", {
      query: { status: ["CREATED", "READY"], channel: [], cursor: undefined },
      header: { "X-Search": "ñ &" },
    });
    // The search can be a person, and the servers log the addresses.
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/pizza/orders?status=CREATED&status=READY");
    expect(headersOf(0)["X-Search"]).toBe("%C3%B1%20%26");
  });

  it("keeps the code and the reference, and explains the answers that are not from the API", async () => {
    for (const [response, code, reference] of [
      [answer(404, { code: "ORDER_NOT_FOUND", message: "x" }, { "X-Correlation-ID": "r" }), "ORDER_NOT_FOUND", "r"],
      [answer(429), "TOO_MANY_REQUESTS", null],
      [answer(502), "SERVICE_UNAVAILABLE", null],
      [answer(200), "NETWORK_ERROR", null],
      [answer(418, { code: 5 }), "HTTP_418", null],
    ] as const) {
      fetchMock.mockResolvedValueOnce(response);
      await expect(request("pizza", "get", "/me", {})).rejects.toMatchObject({ code, reference });
    }
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(request("pizza", "get", "/me", {})).rejects.toMatchObject({ status: 0 });
    expect(errorText(new ApiError(418, "SOMETHING_NEW"))).toBe(messages["error.unknown"]);
  });

  it("does not wait forever", async () => {
    jest.useFakeTimers();
    fetchMock.mockImplementationOnce(
      (_url, { signal }) =>
        new Promise((_resolve, reject) => {
          signal?.addEventListener("abort", () => reject(new Error("aborted")));
        }),
    );
    const result = expect(request("pizza", "get", "/me", {})).rejects.toMatchObject({
      code: "NETWORK_ERROR",
    });
    await jest.advanceTimersByTimeAsync(15_000);
    await result;
  });

  it("sends the session of the phone, and deletes it only if it is the one that ended", async () => {
    await saveToken("pizza", "old");
    const lost: unknown[] = [];
    const stop = onAccessLost((...what) => lost.push(what));
    const ended = answer(401, { code: "UNAUTHORIZED" });
    fetchMock.mockImplementationOnce(async () => {
      await saveToken("pizza", "new");
      return ended;
    });
    await expect(request("pizza", "get", "/me", {})).rejects.toThrow();
    expect(headersOf(0).Authorization).toBe("Bearer old");
    expect(await loadToken("pizza")).toBe("new");
    fetchMock.mockResolvedValueOnce(ended);
    await expect(request("pizza", "get", "/me", {})).rejects.toThrow();
    expect(await loadToken("pizza")).toBeNull();
    fetchMock.mockResolvedValueOnce(answer(403, { code: "TENANT_SUSPENDED" }));
    await expect(request("pizza", "get", "/me", {})).rejects.toThrow();
    fetchMock.mockResolvedValueOnce(answer(403, { code: "FORBIDDEN" }));
    await expect(request("pizza", "get", "/me", {})).rejects.toThrow();
    stop();
    expect(lost).toEqual([
      ["pizza", "UNAUTHORIZED"],
      ["pizza", "UNAUTHORIZED"],
      ["pizza", "TENANT_SUSPENDED"],
    ]);
  });
});

describe("useResource", () => {
  beforeEach(() => {
    jest.useFakeTimers();
    AppState.currentState = "active";
  });

  const wrapper = ({ children }: { children: ReactNode }) => (
    <TenantProvider tenant="pizza">{children}</TenantProvider>
  );
  const open = (options: object | null = {}, live = true) =>
    renderHook(
      () => {
        const { data, error } = useResource("/me", options, { live });
        // SWR only renders again for what was read.
        return { data, error, connection: useConnection() };
      },
      { wrapper },
    );
  const wait = (ms: number) => act(() => jest.advanceTimersByTimeAsync(ms));
  const me = (merchant_name: string) => ({ id: "1", merchant_name });

  it("asks every three seconds, and only receives what changed", async () => {
    fetchMock
      .mockResolvedValueOnce(answer(200, me("Uno"), { ETag: 'W/"1"' }))
      .mockResolvedValueOnce(answer(304))
      .mockResolvedValue(answer(200, me("Dos"), { ETag: 'W/"2"' }));
    const { result } = await open();
    await wait(0);
    const first = result.current.data;
    expect(first?.merchant_name).toBe("Uno");
    await wait(2900);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await wait(200);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current.data).toBe(first);
    await wait(3100);
    expect(result.current.data?.merchant_name).toBe("Dos");
    await wait(3100);
    // Only the first one was asked by the person.
    expect([0, 1, 2, 3].map((call) => headersOf(call)["X-Background-Request"])).toEqual([
      undefined, "1", "1", "1",
    ]);
    expect([0, 1, 2, 3].map((call) => headersOf(call)["If-None-Match"])).toEqual([
      undefined, 'W/"1"', 'W/"1"', 'W/"2"',
    ]);
  });

  it("stops in the background of the phone, and asks at once when it comes back", async () => {
    const changes: ((state: string) => void)[] = [];
    jest.spyOn(AppState, "addEventListener").mockImplementation((_type, listener) => {
      changes.push(listener as (state: string) => void);
      return { remove: jest.fn() } as never;
    });
    const go = (state: "active" | "background") =>
      act(async () => {
        AppState.currentState = state;
        for (const change of changes) change(state);
      });
    fetchMock.mockImplementation(async () => answer(200, me("Uno")));
    await open();
    await wait(6100);
    await go("background");
    const before = fetchMock.mock.calls.length;
    await wait(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(before);
    await go("active");
    await wait(10);
    expect(fetchMock).toHaveBeenCalledTimes(before + 1);
  });

  it("tells that there is no connection after two failures, and goes on by itself", async () => {
    fetchMock.mockResolvedValueOnce(answer(200, me("Uno")));
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    const { result } = await open();
    await wait(3100);
    expect(result.current.connection.offline).toBe(false);
    await wait(3100);
    expect(result.current.connection.offline).toBe(true);
    expect(result.current.connection.updatedAt).toBeInstanceOf(Date);
    expect(result.current.data?.merchant_name).toBe("Uno");
    // A long cut does not make it wait more each time.
    await wait(300_000);
    fetchMock.mockImplementation(async () => answer(200, me("Dos")));
    await wait(3100);
    expect(result.current.connection.offline).toBe(false);
    expect(result.current.data?.merchant_name).toBe("Dos");
    expect(result.current.error).toBeUndefined();
  });

  it("does not repeat a rejected request, nor asks without options", async () => {
    fetchMock.mockImplementation(async () => answer(403, { code: "FORBIDDEN" }));
    const { result } = await open();
    await wait(20_000);
    expect(result.current.error?.code).toBe("FORBIDDEN");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await open(null);
    await wait(20_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
