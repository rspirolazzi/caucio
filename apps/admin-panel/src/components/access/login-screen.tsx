"use client";

import { useRouter } from "next/navigation";
import { useSWRConfig } from "swr";
import { t } from "@/i18n";
import { safeDestination } from "@/lib/session";
import { LoginForm } from "./login-form";

export function LoginScreen({ next }: { next?: string }) {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  return (
    <>
      <h1>{t("login.title")}</h1>
      <LoginForm
        onLogin={async (session) => {
          // Nothing kept from before the login is still true.
          await mutate(() => true, undefined, { revalidate: false });
          router.replace(
            session.stage === "setup" ? "/setup" : safeDestination(next, window.location.origin),
          );
        }}
      />
    </>
  );
}
