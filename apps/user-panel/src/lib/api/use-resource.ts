import { useRef } from "react";
import { Platform } from "react-native";
import useSWR, { type SWRResponse } from "swr";
import { type PathOf, type RequestOptions, type Result, request } from "./client";
import type { ApiError } from "./errors";
import { useTenant } from "./provider";

export const POLL_INTERVAL_MS = 3000;
const HURRY_MS = 1000;

type Options<Data> = {
  /** Asked again every three seconds, except while nobody is looking. */
  live?: boolean;
  /** Also with the tab of the browser hidden, to be able to sound. A phone stops anyway. */
  whenHidden?: boolean;
  /** Every second while it is true, because something is about to change. */
  hurry?: (data: Data) => boolean;
};

/** Data of the merchant in a screen. `null` as options waits: nothing is asked. */
export function useResource<P extends PathOf<"get">>(
  path: P,
  options: Pick<RequestOptions<"get", P>, keyof RequestOptions<"get", P> & ("path" | "query" | "header")> | null,
  { live = false, whenHidden = false, hurry }: Options<Result<"get", P>> = {},
): SWRResponse<Result<"get", P>, ApiError> {
  const tenant = useTenant();
  const hidden = whenHidden && Platform.OS === "web";
  const key = options && JSON.stringify([path, options]);
  // What this screen already received. Asking for it again is the screen refreshing itself.
  const seen = useRef<{ key: string | null; data: Result<"get", P> } | null>(null);

  return useSWR<Result<"get", P>, ApiError>(
    key,
    async () => {
      const previous = seen.current?.key === key ? seen.current.data : undefined;
      const data = await request(tenant, "get", path, {
        ...options,
        previous,
        background: previous !== undefined,
      } as RequestOptions<"get", P>);
      seen.current = { key, data };
      return data;
    },
    {
      refreshInterval: (data) => (live ? (data && hurry?.(data) ? HURRY_MS : POLL_INTERVAL_MS) : 0),
      refreshWhenHidden: hidden,
      // While it is true, SWR does not try again in a hidden tab, and one cut would stop everything.
      revalidateOnFocus: !hidden,
      dedupingInterval: 500,
      // A failure stops the refresh. Another role or a wrong filter would fail the same again.
      shouldRetryOnError: (error: ApiError) =>
        live && (error.status === 0 || error.status === 429 || error.status >= 500),
      // Without the growing waits of SWR: a kitchen cannot wait minutes after a cut.
      onErrorRetry: (_error, _key, _config, revalidate, { retryCount }) => {
        setTimeout(() => void revalidate({ retryCount }), POLL_INTERVAL_MS);
      },
    },
  );
}
