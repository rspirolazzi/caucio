import "@fontsource-variable/inter/wght.css";
import "@fontsource-variable/jetbrains-mono/wght.css";
import "@fontsource-variable/space-grotesk/wght.css";
import "./tokens.css";
import "./globals.css";
import type { Metadata } from "next";
import { connection } from "next/server";
import type { ReactNode } from "react";
import { t } from "@/i18n";

export const metadata: Metadata = {
  title: { default: t("app.title"), template: `%s · ${t("app.title")}` },
  robots: { index: false, follow: false },
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  // Pages made at build time could not carry the nonce that `proxy.ts` gives to each response.
  await connection();
  return (
    <html lang="es-AR">
      <body>{children}</body>
    </html>
  );
}
