import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { act, renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import messages from "@/i18n/es-AR.json";
import { request } from "@/lib/api/client";
import { ApiError, errorText } from "@/lib/api/errors";
import { useResource } from "@/lib/api/use-resource";

const TENANT = "/admin/tenants/{tenant_id}";
const fetchMock = vi.fn<typeof fetch>();

const json = (body: unknown, status = 200, headers = {}) =>
  new Response(JSON.stringify(body), { status, headers });

const headersOf = (call: number) =>
  fetchMock.mock.calls[call]?.[1]?.headers as Record<string, string>;

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("contract with the API", () => {
  it("has the current types", { timeout: 60_000 }, () => {
    const folder = mkdtempSync(path.join(tmpdir(), "api-types-"));
    try {
      const generated = path.join(folder, "schema.d.ts");
      execFileSync(process.execPath, ["scripts/generate-api-types.mjs", generated]);
      const read = (file: string) => readFileSync(file, "utf-8").replaceAll("\r\n", "\n");
      expect(read("src/lib/api/schema.d.ts") === read(generated), "run `npm run api:types`").toBe(
        true,
      );
    } finally {
      rmSync(folder, { recursive: true });
    }
  });

  it("has a text for every error code", () => {
    const source = readFileSync("../admin-api/src/admin_api/core/errors.py", "utf-8");
    const codes = [...source.matchAll(/^ {4}([A-Z_]+) = "\1"/gm)].map((match) => match[1]);
    expect(codes.length).toBeGreaterThan(50);
    expect(codes.filter((code) => !(`error.${code}` in messages))).toEqual([]);
  });
});

describe("request", () => {
  it("fills the address and sends JSON", async () => {
    fetchMock.mockResolvedValueOnce(json({ status: "queued" }, 202));
    await request("post", "/admin/tenants/{tenant_id}/suspend", {
      path: { tenant_id: "a/../b" },
      body: { reason: "Falta de pago" },
    });
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/admin/tenants/a%2F..%2Fb/suspend");
    expect(init).toMatchObject({ method: "POST", body: '{"reason":"Falta de pago"}' });
    expect(headersOf(0)).toEqual({
      Accept: "application/json",
      "Content-Type": "application/json",
    });
  });

  it("leaves out the filters without a value", async () => {
    fetchMock.mockResolvedValueOnce(json({ items: [] }));
    await request("get", "/admin/tenants/{tenant_id}/license-audit", {
      path: { tenant_id: "1" },
      query: { limit: 20, cursor: undefined },
    });
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/admin/tenants/1/license-audit?limit=20");
  });

  const failure = async () => {
    try {
      await request("get", TENANT, { path: { tenant_id: "1" } });
    } catch (error) {
      if (error instanceof ApiError) return error;
    }
    throw new Error("It should have failed");
  };

  it("keeps the code, the reference and the fields, and never the text of the API", async () => {
    const errors = [{ field: "name", message: "too long" }];
    fetchMock.mockResolvedValueOnce(
      json({ code: "TENANT_NOT_FOUND", detail: "Tenant 1 was not found", errors }, 404, {
        "X-Correlation-ID": "ref-1",
      }),
    );
    const error = await failure();
    expect(error).toMatchObject({ status: 404, code: "TENANT_NOT_FOUND", reference: "ref-1" });
    expect(error.fields).toEqual(errors);
    expect(errorText(error)).toBe(messages["error.TENANT_NOT_FOUND"]);
  });

  it("explains the answers that are not from the API", async () => {
    for (const [answer, code] of [
      [new Response("Too Many Requests", { status: 429 }), "TOO_MANY_REQUESTS"],
      [new Response("Bad Gateway", { status: 502 }), "SERVICE_UNAVAILABLE"],
      [new Response("<html>", { status: 200 }), "NETWORK_ERROR"],
    ] as const) {
      fetchMock.mockResolvedValueOnce(answer);
      expect((await failure()).code).toBe(code);
    }
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    expect((await failure()).code).toBe("NETWORK_ERROR");
    expect(errorText(new ApiError(418, "SOMETHING_NEW"))).toBe(messages["error.unknown"]);
  });
});

describe("useResource", () => {
  let visibility: DocumentVisibilityState;

  beforeEach(() => {
    vi.useFakeTimers();
    visibility = "visible";
    vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
  });

  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(SWRConfig, { value: { provider: () => new Map() } }, children);
  const open = (path: "a" | null = "a") =>
    renderHook(
      () => {
        const { data, error } = useResource(TENANT, path && { path: { tenant_id: path } }, {
          inProgress: (tenant) => tenant.status === "provisioning",
        });
        // SWR only renders again for what was read.
        return { data, error };
      },
      { wrapper },
    );
  const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
  const answers = (...statuses: string[]) => {
    for (const status of statuses) fetchMock.mockResolvedValueOnce(json({ status }));
  };

  it("asks every two seconds until it ends", async () => {
    answers("provisioning", "provisioning", "active");
    const { result } = open();
    await wait(0);
    expect(result.current.data?.status).toBe("provisioning");
    await wait(1900);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await wait(200);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await wait(2100);
    expect(result.current.data?.status).toBe("active");
    await wait(20_000);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    // Only the first one was asked by the person.
    expect([0, 1, 2].map((call) => headersOf(call)["X-Background-Request"])).toEqual([
      undefined,
      "1",
      "1",
    ]);
  });

  it("stops while the tab is hidden, and asks at once when it is shown", async () => {
    answers("provisioning", "active");
    open();
    await wait(0);
    visibility = "hidden";
    await wait(20_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    visibility = "visible";
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    await wait(10);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("goes on after a short failure, with the last data", async () => {
    answers("provisioning");
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    answers("active");
    const { result } = open();
    await wait(2100);
    expect(result.current.error?.code).toBe("NETWORK_ERROR");
    expect(result.current.data?.status).toBe("provisioning");
    await wait(20_000);
    expect(result.current.error).toBeUndefined();
    expect(result.current.data?.status).toBe("active");
    expect(headersOf(2)["X-Background-Request"]).toBe("1");
  });

  it("does not retry the first load by itself, nor asks without options", async () => {
    fetchMock.mockImplementation(async () => new Response("", { status: 503 }));
    const { result } = open();
    await wait(20_000);
    expect(result.current.error?.code).toBe("SERVICE_UNAVAILABLE");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    open(null);
    await wait(100);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
