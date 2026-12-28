import type { Metadata } from "next";
import { TenantOrderStates } from "@/components/tenants/order-states";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("tenant.orderStatesTitle") };

export default function OrderStatesPage() {
  return <TenantOrderStates />;
}
