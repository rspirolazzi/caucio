import type { Tone } from "@/components/icon";
import { Status } from "@/components/status";
import { t } from "@/i18n";
import type { TenantStatus } from "@/lib/tenants";

const TONES: Record<TenantStatus, Tone> = {
  active: "ok",
  provisioning: "progress",
  provisioning_failed: "danger",
  suspending: "progress",
  suspended: "warning",
  reactivating: "progress",
};

export function TenantStatusLabel({ status }: { status: TenantStatus }) {
  return <Status tone={TONES[status]} label={t(`tenantStatus.${status}`)} />;
}
