import type { Metadata } from "next";
import { SetupScreen } from "@/components/access/setup-screen";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("setup.title") };

export default function SetupPage() {
  return <SetupScreen />;
}
