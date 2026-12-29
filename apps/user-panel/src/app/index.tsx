import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { LoginScreen } from "@/components/access/login-screen";
import { homeOf, isTenant } from "@/lib/routes";
import { loadTenant } from "@/lib/storage";

/** Straight to the merchant of the last time, which asks to enter only if it is needed. */
export default function Index() {
  const router = useRouter();
  const [unknown, setUnknown] = useState(false);
  useEffect(() => {
    loadTenant()
      .catch(() => null)
      .then((tenant) => {
        if (tenant && isTenant(tenant)) router.replace(homeOf(tenant));
        else setUnknown(true);
      });
  }, [router]);
  return unknown ? <LoginScreen /> : null;
}
