import type { Metadata } from "next";
import { TenantUsers } from "@/components/tenants/users";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("tenant.usersTitle") };

export default function TenantUsersPage() {
  return <TenantUsers />;
}
