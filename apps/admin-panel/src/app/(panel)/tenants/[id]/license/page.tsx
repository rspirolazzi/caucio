import type { Metadata } from "next";
import { TenantLicense } from "@/components/tenants/license-screen";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("license.pageTitle") };

export default function LicensePage() {
  return <TenantLicense />;
}
