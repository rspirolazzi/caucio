import { useSyncExternalStore } from "react";
import type { ApiError } from "./errors";

type Connection = {
  /** Two reads in a row without an answer. A single one is not worth a notice. */
  offline: boolean;
  /** Of the last answer, so that the person knows how old the data is. */
  updatedAt: Date | null;
};

let failures = 0;
let current: Connection = { offline: false, updatedAt: null };
const listeners = new Set<() => void>();

function change(next: Connection) {
  // The time alone changes with every answer, and nothing shows it while there is connection.
  const visible = next.offline !== current.offline;
  current = next;
  if (visible) for (const listener of listeners) listener();
}

/** There was no answer, or Traefik says that the server of the merchant does not. */
export const isUnreachable = ({ status }: ApiError) =>
  status === 0 || (status >= 502 && status <= 504);

/** Called with the result of every read. */
export function noteRead(error?: ApiError): void {
  failures = error && isUnreachable(error) ? failures + 1 : 0;
  change({ offline: failures >= 2, updatedAt: failures ? current.updatedAt : new Date() });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export const useConnection = () => useSyncExternalStore(subscribe, () => current, () => current);
