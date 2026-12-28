import type { Metadata } from "next";
import { Activity } from "@/components/activity";
import { t } from "@/i18n";

export const metadata: Metadata = { title: t("activity.title") };

export default function ActivityPage() {
  return <Activity />;
}
