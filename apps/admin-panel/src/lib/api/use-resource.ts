"use client";

import { useRef, useState } from "react";
import useSWR, { type SWRResponse } from "swr";
import { type PathOf, type RequestOptions, type Result, request } from "./client";
import type { ApiError } from "./errors";

export const POLL_INTERVAL_MS = 2000;

type Options<Data> = {
  /** While it is true, the data is asked again every two seconds. */
  inProgress?: (data: Data) => boolean;
};

/**
 * Data of the API in a page. `null` as options waits: nothing is asked.
 *
 * It is not asked while the tab is hidden, and it is asked at once when the tab is shown again.
 */
export function useResource<P extends PathOf<"get">>(
  path: P,
  options: Pick<RequestOptions<"get", P>, keyof RequestOptions<"get", P> & ("path" | "query")> | null,
  { inProgress }: Options<Result<"get", P>> = {},
): SWRResponse<Result<"get", P>, ApiError> {
  const key = options && JSON.stringify([path, options]);
  // What the person already saw. Asking for it again is the page refreshing itself.
  const seen = useRef<string | null>(null);

  const [polling, setPolling] = useState(false);
  const response = useSWR<Result<"get", P>, ApiError>(
    key,
    async () => {
      const data = await request("get", path, {
        ...options,
        background: seen.current === key,
      } as RequestOptions<"get", P>);
      seen.current = key;
      return data;
    },
    {
      // Not a function: a new one on each render starts the wait again, and a page that
      // renders often would never ask.
      refreshInterval: polling ? POLL_INTERVAL_MS : 0,
      dedupingInterval: 500,
      // A failure stops the refresh, so a short one is retried. The first load has a button.
      shouldRetryOnError: (error: ApiError) =>
        seen.current === key && (error.status === 0 || error.status >= 500),
      errorRetryInterval: POLL_INTERVAL_MS,
    },
  );
  const wanted = Boolean(response.data && inProgress?.(response.data));
  if (wanted !== polling) setPolling(wanted);
  return response;
}
