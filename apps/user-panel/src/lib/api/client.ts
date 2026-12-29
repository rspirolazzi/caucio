import { apiUrl } from "@/lib/config";
import { deleteToken, loadToken } from "@/lib/storage";
import { noteRead } from "./connection";
import { ApiError } from "./errors";
import type { paths } from "./schema";

type Method = "get" | "post" | "put" | "patch" | "delete";
type Operation = { responses: Record<number, unknown> };

/** The paths of the API that accept a method. */
export type PathOf<M extends Method> = {
  [P in keyof paths]: paths[P] extends { [K in M]: Operation } ? P : never;
}[keyof paths];

type OperationOf<M extends Method, P extends PathOf<M>> = paths[P] extends {
  [K in M]: infer O;
}
  ? O
  : never;

type Json<T> = T extends { content: { "application/json": infer Body } } ? Body : undefined;
type Answers<O> = O extends { responses: infer R } ? R : never;

/** What the API answers when it accepts the request. */
export type Result<M extends Method, P extends PathOf<M>> = {
  [S in keyof Answers<OperationOf<M, P>>]: S extends 200 | 201 | 202 | 204
    ? Json<Answers<OperationOf<M, P>>[S]>
    : never;
}[keyof Answers<OperationOf<M, P>>];

type Part<O, K extends "path" | "query" | "header"> = O extends { parameters: { [N in K]: infer T } }
  ? { [N in K]: T }
  : O extends { parameters: { [N in K]?: infer T } }
    ? { [N in K]?: T }
    : unknown;
type Body<O> = O extends { requestBody: { content: { "application/json": infer B } } }
  ? { body: B }
  : O extends { requestBody?: infer R }
    ? OptionalBody<NonNullable<R>>
    : unknown;
/** Most operations have no body at all, and their type is `never`. */
type OptionalBody<R> = [R] extends [never]
  ? unknown
  : R extends { content: { "application/json": infer B } }
    ? { body?: B }
    : unknown;

export type RequestOptions<M extends Method, P extends PathOf<M>> = Part<
  OperationOf<M, P>,
  "path"
> &
  Part<OperationOf<M, P>, "query"> &
  Part<OperationOf<M, P>, "header"> &
  Body<OperationOf<M, P>> & {
    /** Repeated by the screen and not asked by the person: it does not keep the session open. */
    background?: boolean;
    /** What a read answered before. If it has not changed, the same object is returned. */
    previous?: Result<M, P>;
  };

type Value = string | number | boolean;
type LooseOptions = {
  path?: Record<string, string>;
  query?: Record<string, Value | Value[] | null | undefined>;
  /** Encoded: a header only accepts some characters. */
  header?: Record<string, string | undefined>;
  body?: unknown;
  background?: boolean;
  previous?: object;
};

const TIMEOUT_MS = 15_000;

function address(
  tenant: string,
  path: string,
  { path: values = {}, query = {} }: LooseOptions,
): string {
  const filled = path.replace(/\{(\w+)\}/g, (_, name: string) =>
    encodeURIComponent(values[name] ?? ""),
  );
  const search = Object.entries(query)
    .flatMap(([name, value]) => (Array.isArray(value) ? value : [value]).map((one) => [name, one]))
    .filter(([, value]) => value !== undefined && value !== null && value !== "")
    .map((pair) => pair.map((part) => encodeURIComponent(String(part))).join("="))
    .join("&");
  return `${apiUrl}/api/${encodeURIComponent(tenant)}${filled}${search && `?${search}`}`;
}

/** Traefik answers by itself, without a code, when it limits requests or the server is down. */
function codeWithoutBody(status: number): string {
  if (status === 429) return "TOO_MANY_REQUESTS";
  return status >= 502 && status <= 504 ? "SERVICE_UNAVAILABLE" : `HTTP_${status}`;
}

/** Why a session cannot go on, whatever the person was doing. */
const ACCESS_CODES = ["UNAUTHORIZED", "PASSWORD_CHANGE_REQUIRED", "TENANT_SUSPENDED"] as const;
export type AccessCode = (typeof ACCESS_CODES)[number];

const accessListeners = new Set<(tenant: string, code: AccessCode) => void>();

/** Returns how to stop listening. */
export function onAccessLost(listener: (tenant: string, code: AccessCode) => void): () => void {
  accessListeners.add(listener);
  return () => void accessListeners.delete(listener);
}

async function toError(response: Response): Promise<ApiError> {
  let code: unknown;
  try {
    code = (await response.json())?.code;
  } catch {
    // Not from the API.
  }
  return new ApiError(
    response.status,
    typeof code === "string" ? code : codeWithoutBody(response.status),
    response.headers.get("X-Correlation-ID"),
  );
}

/** The version of each answer, for as long as somebody keeps the answer. */
const versions = new WeakMap<object, string>();

async function send(tenant: string, method: string, path: string, options: LooseOptions) {
  const token = await loadToken(tenant);
  const version = options.previous && versions.get(options.previous);
  const headers: Record<string, string> = { Accept: "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  for (const [name, value] of Object.entries(options.header ?? {})) {
    if (value) headers[name] = encodeURIComponent(value);
  }
  if (options.background) headers["X-Background-Request"] = "1";
  if (version) {
    headers["If-None-Match"] = version;
    // Otherwise the browser sends `no-cache`, and the server never answers "not modified".
    headers["Cache-Control"] = "max-age=0";
  }

  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), TIMEOUT_MS);
  try {
    const response = await fetch(address(tenant, path, options), {
      method: method.toUpperCase(),
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: abort.signal,
      cache: "no-store",
    });
    if (version && response.status === 304) return options.previous;
    if (!response.ok) {
      const error = await toError(response);
      const lost = ACCESS_CODES.find((code) => code === error.code);
      if (lost === "UNAUTHORIZED" && token) await deleteToken(tenant, token);
      if (lost) for (const listener of accessListeners) listener(tenant, lost);
      throw error;
    }
    if (response.status === 204) return undefined;
    const data = await response.json();
    const received = response.headers.get("ETag");
    if (received && method === "get") versions.set(data, received);
    return data;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    // There was no answer, it was cut in the middle, or something else answered.
    throw new ApiError(0, "NETWORK_ERROR");
  } finally {
    clearTimeout(timer);
  }
}

/** Every failure is an `ApiError`. */
export async function request<M extends Method, P extends PathOf<M>>(
  tenant: string,
  method: M,
  path: P,
  options: RequestOptions<M, P>,
): Promise<Result<M, P>> {
  try {
    const data = await send(tenant, method, path as string, options as LooseOptions);
    if (method === "get") noteRead();
    return data;
  } catch (error) {
    if (method === "get") noteRead(error as ApiError);
    throw error;
  }
}
