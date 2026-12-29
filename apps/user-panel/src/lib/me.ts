import { createContext, useContext } from "react";
import type { components } from "./api/schema";

export type Me = components["schemas"]["Me"];

export const MeContext = createContext<Me | null>(null);

/** Who is using the application. Only inside the screens that need a session. */
export function useMe(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error("There is no session");
  return me;
}
