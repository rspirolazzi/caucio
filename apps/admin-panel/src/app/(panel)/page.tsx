import type { Metadata } from "next";
import Link from "next/link";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("home.title") };

export default function HomePage() {
  return (
    <>
      <h1>{t("home.title")}</h1>
      <p>{t("home.text")}</p>
      <Link href="/tenants">{t("home.tenants")}</Link>
    </>
  );
}
