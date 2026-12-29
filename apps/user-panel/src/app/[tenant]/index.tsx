import { Redirect } from "expo-router";
import { useContext } from "react";
import { canOpen } from "@/components/access/sections";
import { useTenant } from "@/lib/api/provider";
import { useMe } from "@/lib/me";
import { AfterLoginContext, homeOf } from "@/lib/routes";

export default function TenantIndex() {
  const tenant = useTenant();
  const me = useMe();
  const wanted = useContext(AfterLoginContext);
  // The role may have changed since, and the shell would bring it back here for ever.
  const open = wanted && canOpen(me, tenant, String(wanted));
  return <Redirect href={open ? wanted : homeOf(tenant)} />;
}
