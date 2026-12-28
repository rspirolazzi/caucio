"use client";

import { createContext, type ReactNode, useContext } from "react";
import type { Result } from "./api/client";

export type Session = Result<"get", "/auth/session">;
export type Operator = Session["operator"];

const OperatorContext = createContext<Operator | null>(null);

export const OperatorProvider = OperatorContext.Provider;

export function useOperator(): Operator {
  const operator = useContext(OperatorContext);
  if (operator === null) throw new Error("It is only available inside the panel");
  return operator;
}

/** Hides what the read role cannot do. The API rejects it anyway. */
export function AdminOnly({ children }: { children: ReactNode }) {
  return useOperator().role === "admin" ? children : null;
}

/** Only an address of the panel itself: the value comes from the address bar. */
export function safeDestination(next: string | undefined, origin: string): string {
  try {
    const url = new URL(next ?? "/", origin);
    return url.origin === origin ? `${url.pathname}${url.search}${url.hash}` : "/";
  } catch {
    return "/";
  }
}
