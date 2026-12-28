import type { Metadata } from "next";
import { TenantListing } from "@/components/tenants/listing";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("tenants.title") };

export default function TenantsPage() {
  return <TenantListing />;
}
