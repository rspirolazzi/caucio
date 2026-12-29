import { Slot, useGlobalSearchParams, useLocalSearchParams, useSegments } from "expo-router";
import { useState } from "react";
import { Shell } from "@/components/access/shell";
import { TenantProvider } from "@/lib/api/provider";
import { AfterLoginContext, destinationOf, isTenant } from "@/lib/routes";
import NotFound from "../+not-found";

export default function TenantLayout() {
  const { tenant } = useLocalSearchParams<{ tenant: string }>();
  const { next } = useGlobalSearchParams<{ next?: string }>();
  const segments = useSegments();
  const [person, setPerson] = useState(0);
  const inLogin = (segments as string[]).at(-1) === "login";
  // The key below also discards where the login went, and the index has to continue from here.
  const [wanted, setWanted] = useState<string>();
  if (inLogin && next !== wanted) setWanted(next);
  if (!isTenant(tenant)) return <NotFound />;
  function startAgain() {
    setWanted(undefined);
    setPerson((value) => value + 1);
  }
  // Another key discards all the data in memory: what is seen after a login was asked by it.
  return (
    <AfterLoginContext value={destinationOf(tenant, wanted)}>
      <TenantProvider key={`${tenant} ${inLogin} ${person}`} tenant={tenant}>
        {inLogin ? <Slot /> : <Shell onReset={startAgain} />}
      </TenantProvider>
    </AfterLoginContext>
  );
}
