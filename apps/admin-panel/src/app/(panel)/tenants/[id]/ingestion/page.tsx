import type { Metadata } from "next";
import { TenantIngestion } from "@/components/tenants/ingestion";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("ingestion.pageTitle") };

export default function TenantIngestionPage() {
  return <TenantIngestion />;
}
