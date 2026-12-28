import type { Metadata } from "next";
import { LoginScreen } from "@/components/access/login-screen";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("login.title") };

export default async function LoginPage({ searchParams }: PageProps<"/login">) {
  const { next } = await searchParams;
  return <LoginScreen next={typeof next === "string" ? next : undefined} />;
}
