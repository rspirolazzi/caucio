import { ApiError, type FieldError } from "./errors";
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

type Part<O, K extends "path" | "query"> = O extends { parameters: { [N in K]: infer T } }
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
  Body<OperationOf<M, P>> & {
    headers?: Record<string, string>;
    /** Repeated by the page and not asked by the person: it does not keep the session open. */
    background?: boolean;
    signal?: AbortSignal;
  };

type LooseOptions = {
  path?: Record<string, string>;
  query?: Record<string, string | number | boolean | null | undefined>;
  body?: unknown;
  headers?: Record<string, string>;
  background?: boolean;
  signal?: AbortSignal;
};

function address(path: string, { path: values = {}, query = {} }: LooseOptions): string {
  const filled = path.replace(/\{(\w+)\}/g, (_, name: string) =>
    encodeURIComponent(values[name] ?? ""),
  );
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") search.set(name, String(value));
  }
  return `/api${filled}${search.size > 0 ? `?${search}` : ""}`;
}

/** Traefik answers by itself, without a code, when it limits requests or the API is down. */
function codeWithoutBody(status: number): string {
  if (status === 429) return "TOO_MANY_REQUESTS";
  return status >= 502 && status <= 504 ? "SERVICE_UNAVAILABLE" : `HTTP_${status}`;
}

const sessionListeners = new Set<() => void>();

/** Called when the API says that there is no session. Returns how to stop listening. */
export function onSessionLost(listener: () => void): () => void {
  sessionListeners.add(listener);
  return () => void sessionListeners.delete(listener);
}

async function toError(response: Response): Promise<ApiError> {
  let problem: { code?: string; errors?: FieldError[] } | null = null;
  try {
    problem = await response.json();
  } catch {
    // Not from the API.
  }
  return new ApiError(
    response.status,
    problem?.code ?? codeWithoutBody(response.status),
    response.headers.get("X-Correlation-ID"),
    problem?.errors ?? [],
  );
}

/** Every failure is an `ApiError`, except a cancelled request. */
export async function request<M extends Method, P extends PathOf<M>>(
  method: M,
  path: P,
  options: RequestOptions<M, P>,
): Promise<Result<M, P>> {
  const loose = options as LooseOptions;
  const headers: Record<string, string> = { Accept: "application/json", ...loose.headers };
  if (loose.body !== undefined) headers["Content-Type"] = "application/json";
  if (loose.background) headers["X-Background-Request"] = "1";

  let response: Response;
  try {
    response = await fetch(address(path as string, loose), {
      method: method.toUpperCase(),
      headers,
      body: loose.body === undefined ? undefined : JSON.stringify(loose.body),
      signal: loose.signal,
      cache: "no-store",
    });
  } catch (error) {
    if (loose.signal?.aborted) throw error;
    throw new ApiError(0, "NETWORK_ERROR");
  }
  if (!response.ok) {
    const error = await toError(response);
    if (error.code === "UNAUTHORIZED") for (const listener of sessionListeners) listener();
    throw error;
  }
  if (response.status === 204) return undefined as Result<M, P>;
  try {
    return await response.json();
  } catch {
    // The connection was lost in the middle, or something else answered.
    throw new ApiError(0, "NETWORK_ERROR");
  }
}
