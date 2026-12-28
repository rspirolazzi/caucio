import type { Metadata } from "next";
import { TenantSummary } from "@/components/tenants/summary";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("tenant.title") };

export default function TenantPage() {
  return <TenantSummary />;
}
