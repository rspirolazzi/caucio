import { createContext, type ReactNode, useContext } from "react";
import { AppState, Platform } from "react-native";
import { SWRConfig, type SWRConfiguration } from "swr";

const TenantContext = createContext<string | null>(null);

/** SWR only knows whether a browser tab is visible. */
const PHONE: SWRConfiguration & { initFocus: (focus: () => void) => () => void } = {
  isVisible: () => AppState.currentState !== "background",
  initFocus: (focus) => {
    let previous = AppState.currentState;
    const subscription = AppState.addEventListener("change", (state) => {
      if (previous !== "active" && state === "active") focus();
      previous = state;
    });
    return () => subscription.remove();
  },
};

/** The data of a merchant only lives in memory, and while this is mounted. */
export function TenantProvider({ tenant, children }: { tenant: string; children: ReactNode }) {
  return (
    <TenantContext value={tenant}>
      <SWRConfig
        key={tenant}
        value={{
          provider: () => new Map(),
          // What a browser says is only a guess. Each read tells whether there is connection.
          isOnline: () => true,
          ...(Platform.OS === "web" ? {} : PHONE),
        }}
      >
        {children}
      </SWRConfig>
    </TenantContext>
  );
}

export function useTenant(): string {
  const tenant = useContext(TenantContext);
  if (!tenant) throw new Error("There is no TenantProvider");
  return tenant;
}
