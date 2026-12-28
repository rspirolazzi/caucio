import type { Tone } from "@/components/icon";
import { Status } from "@/components/status";
import { t } from "@/i18n";
import type { ChannelState } from "@/lib/channels";

const TONES: Record<NonNullable<ChannelState["ingestion_status"]>, Tone> = {
  configured: "ok",
  pending_credentials: "warning",
  disabled: "neutral",
};

export function ChannelStatus({ status }: { status: ChannelState["ingestion_status"] }) {
  return status ? (
    <Status tone={TONES[status]} label={t(`channelStatus.${status}`)} />
  ) : (
    <Status tone="neutral" label={t("channelStatus.none")} />
  );
}
