import type { Metadata } from "next";
import { NewTenantScreen } from "@/components/tenants/new-tenant";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("newTenant.title") };

export default function NewTenantPage() {
  return <NewTenantScreen />;
}
