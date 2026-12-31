import type { Tone } from "@/components/icon";
import { Notice } from "@/components/notice";
import { Status } from "@/components/status";
import { t } from "@/i18n";
import { type ChannelState, hasRejectedKeys } from "@/lib/channels";
import { labelOf } from "@/lib/labels";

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

/** Where the orders come from: the test format, or an environment of the real channel. */
export function ConnectionStatus({ connection }: Pick<ChannelState, "connection">) {
  if (!connection) return <Status tone="neutral" label={t("connectionStatus.test")} />;
  const { environment, status, error_code: code } = connection;
  if (status === "connecting")
    return <Status tone="progress" label={t(`connectionStatus.connecting.${environment}`)} />;
  return (
    <Status
      tone={status === "connected" && !code ? "ok" : "warning"}
      label={t(`connectionStatus.connected.${environment}`)}
    />
  );
}

/** What the last use of the keys found out. */
export function ConnectionProblem({ channel, connection }: ChannelState) {
  if (!connection?.error_code) return null;
  const name = labelOf("channel", channel);
  if (hasRejectedKeys({ connection }))
    return (
      <Notice tone="warning" title={t("connection.rejected", { channel: name })}>
        <p>{t("connection.rejectedNext", { channel: name })}</p>
      </Notice>
    );
  return (
    <Notice tone="warning" title={t("connection.storeLost", { channel: name })}>
      <p>{t("connection.storeLostNext", { channel: name })}</p>
    </Notice>
  );
}
