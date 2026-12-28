import type { Metadata } from "next";
import { TenantChannels } from "@/components/tenants/channels-screen";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("channels.pageTitle") };

export default function ChannelsPage() {
  return <TenantChannels />;
}
