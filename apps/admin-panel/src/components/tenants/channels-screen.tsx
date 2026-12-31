"use client";

import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/button";
import { CopyText } from "@/components/copy-text";
import { DateTime } from "@/components/date-time";
import type { Tone } from "@/components/icon";
import { ErrorNotice, Notice } from "@/components/notice";
import { Details, Loaded, Section } from "@/components/section";
import { Chip, Status } from "@/components/status";
import { Table } from "@/components/table";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { useResource } from "@/lib/api/use-resource";
import { blocked } from "@/lib/blocked";
import { canConnect, type ChannelChange, type ChannelState, isUnfinished } from "@/lib/channels";
import { labelOf } from "@/lib/labels";
import { failureText } from "@/lib/provisioning";
import { AdminOnly } from "@/lib/session";
import { CHANNELS, isProvisioned } from "@/lib/tenants";
import { ConnectDialog, DisconnectDialog } from "./channel-connection";
import { AddDialog, DisableDialog, RemoveDialog, SecretDialog } from "./channel-dialogs";
import { ChannelStatus, ConnectionProblem, ConnectionStatus } from "./channel-status";
import { useLicense } from "./license";
import { useTenant } from "./tenant-frame";

const CHANGE_TONES: Record<ChannelChange["status"], Tone> = {
  queued: "progress",
  running: "progress",
  incomplete: "warning",
  succeeded: "ok",
  cancelled: "neutral",
};

type Actions = {
  refresh: () => Promise<unknown>;
  follow: (changeId: string) => void;
  /** The text that says why nothing can be changed now. */
  blockedBy?: string;
};

/** For what is done at once, without a confirmation. */
function useAction(send: () => Promise<unknown>, refresh: () => Promise<unknown>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  async function run() {
    setBusy(true);
    setError(null);
    try {
      await send();
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure);
    }
    // Also after a failure: it may have been accepted, or somebody else may have done it.
    await refresh();
    setBusy(false);
  }
  return { busy, error, run };
}

function Failure({ change }: { change: ChannelChange }) {
  const { action, failed_step: step, error_code: code } = change;
  return (
    <>
      {step && <p>{t("channelChange.failedStep", { step: labelOf(`channelStep.${action}`, step) })}</p>}
      {code && (
        <p>
          {failureText(code)} {t("provisioning.code")} <code>{code}</code>
        </p>
      )}
    </>
  );
}

function Unfinished({ change, refresh, follow, blockedBy }: Actions & { change: ChannelChange }) {
  const { action, status } = change;
  const name = labelOf("channel", change.channel);
  const retry = useAction(async () => {
    follow(change.id);
    await request("post", "/admin/tenants/{tenant_id}/channel-changes/{change_id}/retry", {
      path: { tenant_id: change.tenant_id, change_id: change.id },
    });
  }, refresh);
  const incomplete = status === "incomplete";
  return (
    <>
      <p role="status">{!incomplete && t(`channelChange.${status as "queued" | "running"}`)}</p>
      {incomplete && (
        <Notice tone="warning" title={t(`channelChange.incomplete.${action}`)}>
          <Failure change={change} />
          <p>{t(`channelChange.next.${action}`)}</p>
        </Notice>
      )}
      <AdminOnly>
        {retry.error && (
          <ErrorNotice title={t("operation.notRetried")} error={retry.error} />
        )}
        {incomplete && (
          <div className="actions">
            <Button
              busy={retry.busy}
              aria-label={t(`channelChange.retry.${action}`, { channel: name })}
              {...blocked(blockedBy, () => void retry.run())}
            >
              {t("common.retry")}
            </Button>
          </div>
        )}
      </AdminOnly>
    </>
  );
}

const DIALOGS = {
  secret: SecretDialog,
  connect: ConnectDialog,
  disconnect: DisconnectDialog,
  disable: DisableDialog,
  remove: RemoveDialog,
};

type CardProps = Actions & {
  channel: ChannelState;
  /** The change that has not finished, if there is one. */
  change?: ChannelChange;
  last: boolean;
};

function ChannelActions({ channel, change, last, ...actions }: CardProps) {
  const { tenant } = useTenant();
  const { refresh, follow, blockedBy } = actions;
  const [open, setOpen] = useState<keyof typeof DIALOGS | null>(null);
  const name = labelOf("channel", channel.channel);
  const enable = useAction(
    () =>
      request("post", "/admin/tenants/{tenant_id}/channels/{channel}/source-config/enable", {
        path: { tenant_id: tenant.tenant_id, channel: channel.channel },
      }),
    refresh,
  );
  const [answered, setAnswered] = useState(false);
  const check = useAction(
    () =>
      request("post", "/admin/tenants/{tenant_id}/channels/{channel}/connection/check", {
        path: { tenant_id: tenant.tenant_id, channel: channel.channel as "rappi" | "pedidosya" },
      }).then(() => setAnswered(true)),
    refresh,
  );
  // A half added channel can only be removed. The rest needs what was not created.
  const settled = !change && channel.ingestion_status !== null;
  const incomplete = change?.status === "incomplete";
  const removable = !change || incomplete;
  const connected = channel.connection !== null;
  // What was not connected can be tried with other data, or undone.
  const halfConnected = incomplete && change.action === "connect";
  const connectable = canConnect(channel.channel) && (settled || halfConnected);
  const hasSecret = channel.credential_status === "configured";
  const disabled = channel.ingestion_status === "disabled";
  if (open && blockedBy) setOpen(null);
  const Shown = open && DIALOGS[open];
  return (
    <AdminOnly>
      {enable.error && <ErrorNotice title={t("enableChannel.failed")} error={enable.error} />}
      {check.error && (
        <ErrorNotice title={t("connection.notChecked", { channel: name })} error={check.error} />
      )}
      <p role="status">
        {answered &&
          !check.busy &&
          !check.error &&
          channel.connection?.status === "connected" &&
          !channel.connection.error_code &&
          t("connection.checked", { channel: name })}
      </p>
      {(settled || removable) && (
        <div className="actions">
          {connectable && (
            <Button
              variant={connected ? "secondary" : "primary"}
              aria-label={t(connected ? "connection.replaceSubmit" : "connection.submit", {
                channel: name,
              })}
              {...blocked(blockedBy, () => setOpen("connect"))}
            >
              {t(connected ? "connection.replace" : "connection.open")}
            </Button>
          )}
          {settled && connected && (
            <Button
              variant="secondary"
              busy={check.busy}
              aria-label={t("connection.checkOf", { channel: name })}
              {...blocked(blockedBy, () => void check.run())}
            >
              {t("connection.check")}
            </Button>
          )}
          {connectable && connected && (
            <Button
              variant="secondary"
              aria-label={t("disconnect.submit", { channel: name })}
              {...blocked(blockedBy, () => setOpen("disconnect"))}
            >
              {t("disconnect.open")}
            </Button>
          )}
          {/* A connected channel has its own keys instead. */}
          {settled && !connected && (
            <Button
              variant={hasSecret || connectable ? "secondary" : "primary"}
              aria-label={t(hasSecret ? "secret.changeOf" : "secret.loadOf", { channel: name })}
              {...blocked(blockedBy, () => setOpen("secret"))}
            >
              {t(hasSecret ? "secret.change" : "secret.load")}
            </Button>
          )}
          {/* Without a secret there is nothing to enable: loading it does that. */}
          {settled && (!disabled || hasSecret) && (
            <Button
              variant="secondary"
              busy={enable.busy}
              aria-label={t(disabled ? "enableChannel.of" : "disableChannel.submit", {
                channel: name,
              })}
              {...blocked(blockedBy, () => (disabled ? void enable.run() : setOpen("disable")))}
            >
              {t(disabled ? "enableChannel.open" : "disableChannel.open")}
            </Button>
          )}
          {removable && (
            <Button
              variant="danger"
              aria-label={t("removeChannel.submit", { channel: name })}
              {...blocked(blockedBy, () => setOpen("remove"))}
            >
              {t("removeChannel.open")}
            </Button>
          )}
        </div>
      )}
      {Shown && (
        <Shown
          channel={channel}
          last={last}
          refresh={refresh}
          follow={follow}
          onDisable={() => setOpen("disable")}
          onClose={() => setOpen(null)}
        />
      )}
    </AdminOnly>
  );
}

function Card({ name, status, children }: { name: string; status: ReactNode; children: ReactNode }) {
  const id = useId();
  return (
    <li>
      <article className="channel" aria-labelledby={id}>
        <div className="channel__head">
          <h3 id={id}>
            <Chip label={name} />
          </h3>
          {status}
        </div>
        {children}
      </article>
    </li>
  );
}

function ChannelCard(props: CardProps) {
  const { channel, change } = props;
  const name = labelOf("channel", channel.channel);
  return (
    <Card
      name={name}
      status={
        change ? (
          <Status
            tone={CHANGE_TONES[change.status]}
            label={t(
              `channelStatus.${change.status === "incomplete" ? "half" : "now"}.${change.action}`,
            )}
          />
        ) : (
          <ChannelStatus status={channel.ingestion_status} />
        )
      }
    >
      {change ? (
        <>
          {channel.connection && <ConnectionStatus connection={channel.connection} />}
          <Unfinished change={change} {...props} />
        </>
      ) : (
        <Details
          items={[
            [
              t("channels.connection"),
              <ConnectionStatus key="connection" connection={channel.connection} />,
            ],
            [
              t("channels.address"),
              channel.webhook_url ? (
                <CopyText
                  key="address"
                  label={t("channels.addressOf", { channel: name })}
                  value={channel.webhook_url}
                />
              ) : (
                "—"
              ),
            ],
            [
              t("channels.template"),
              channel.template_version ? (
                <>
                  {t("channels.templateOf", { channel: name })}{" "}
                  <code key="version">{channel.template_version}</code>
                </>
              ) : (
                t("channels.templateUnknown")
              ),
            ],
          ]}
        />
      )}
      {!change && <ConnectionProblem {...channel} />}
      {!change && channel.ingestion_status === "pending_credentials" && (
        <p>
          {t(canConnect(channel.channel) ? "channels.connect" : "channels.register", {
            channel: name,
          })}
        </p>
      )}
      <ChannelActions {...props} />
    </Card>
  );
}

type AddProps = Actions & { changes: ChannelChange[] };

function Add({ changes, blockedBy, ...actions }: AddProps) {
  const { tenant } = useTenant();
  const license = useLicense();
  const [open, setOpen] = useState(false);
  const reasonId = useId();
  const taken = new Set([
    ...tenant.channels.map((item) => item.channel),
    ...changes.filter(isUnfinished).map((item) => item.channel),
  ]);
  const available = CHANNELS.filter((channel) => !taken.has(channel));
  const { enabled_sources: used, max_sources: limit, plan_code: plan } = license.data ?? {};
  let reason: string | undefined;
  if (available.length === 0) reason = t("addChannel.all");
  else if (used !== undefined && limit != null && used >= limit)
    reason = t("addChannel.limit", { plan: plan ?? "", limit });
  return (
    <AdminOnly>
      {!blockedBy && reason && <p id={reasonId}>{reason}</p>}
      <div className="actions">
        <Button {...blocked(blockedBy ?? (reason && reasonId), () => setOpen(true))}>
          {t("addChannel.open")}
        </Button>
      </div>
      {open && !blockedBy && (
        <AddDialog
          available={available}
          {...actions}
          refresh={() => Promise.all([actions.refresh(), license.mutate()])}
          onClose={() => setOpen(false)}
        />
      )}
    </AdminOnly>
  );
}

function History({ changes }: { changes: ChannelChange[] }) {
  return (
    <Table
      caption={t("channelChange.title")}
      columns={[
        { header: t("audit.when"), cell: (row) => <DateTime value={row.created_at} /> },
        { header: t("channels.channel"), cell: (row) => labelOf("channel", row.channel) },
        { header: t("audit.action"), cell: (row) => t(`channelChange.action.${row.action}`) },
        {
          header: t("attempts.result"),
          cell: (row) => (
            <Status tone={CHANGE_TONES[row.status]} label={t(`channelChangeStatus.${row.status}`)} />
          ),
        },
        { header: t("audit.actor"), cell: (row) => row.requested_by },
      ]}
      rows={changes}
      rowKey={(row) => row.id}
      empty={t("channelChange.none")}
    />
  );
}

export function TenantChannels() {
  const { tenant, mutate: refreshTenant } = useTenant();
  const license = useLicense();
  const changes = useResource(
    "/admin/tenants/{tenant_id}/channel-changes",
    { path: { tenant_id: tenant.tenant_id } },
    // Also while one is incomplete: another operator may retry it.
    { inProgress: ({ items }) => items.some(isUnfinished) },
  );
  const [followed, setFollowed] = useState<string | null>(null);
  const reasonId = useId();
  const refresh = () => Promise.all([refreshTenant(), changes.mutate(), license.mutate()]);

  // The channels are read with the tenant, which does not know when a change ends.
  const moment = changes.data?.items.map(({ id, status }) => `${id}${status}`).join();
  const seen = useRef(moment);
  useEffect(() => {
    if (moment === undefined || seen.current === moment) return;
    seen.current = moment;
    void refreshTenant();
    void license.mutate();
  }, [moment]);

  let reason: string | undefined;
  if (tenant.status === "suspended") reason = t("channels.suspended");
  else if (!isProvisioned(tenant.status)) reason = t("channels.afterProvisioning");
  else if (tenant.status !== "active") reason = t("channels.wait");
  const actions = { refresh, follow: setFollowed, blockedBy: reason && reasonId };
  const ended = changes.data?.items.find((item) => item.id === followed && !isUnfinished(item));

  return (
    <>
      <Section title={t("channels.title")}>
        {reason && (
          <AdminOnly>
            <p id={reasonId}>{reason}</p>
          </AdminOnly>
        )}
        <Loaded resource={changes} failed={t("channelChange.failed")}>
          {({ items }) => {
            const unfinished = new Map(
              items.filter(isUnfinished).map((item) => [item.channel, item]),
            );
            const removing = [...unfinished.values()].filter(
              ({ action, channel }) =>
                action === "remove" && !tenant.channels.some((item) => item.channel === channel),
            );
            return (
              <>
                <p role="status">
                  {ended?.status === "succeeded" &&
                    t(`channelChange.done.${ended.action}`, {
                      channel: labelOf("channel", ended.channel),
                    })}
                </p>
                <Add changes={items} {...actions} />
                <ul className="channels">
                  {tenant.channels.map((channel) => (
                    <ChannelCard
                      key={channel.channel}
                      channel={channel}
                      change={unfinished.get(channel.channel)}
                      last={tenant.channels.length === 1}
                      {...actions}
                    />
                  ))}
                  {removing.map((change) => (
                    <Card
                      key={change.channel}
                      name={labelOf("channel", change.channel)}
                      status={
                        <Status
                          tone={CHANGE_TONES[change.status]}
                          label={t(
                            `channelStatus.${change.status === "incomplete" ? "half" : "now"}.remove`,
                          )}
                        />
                      }
                    >
                      <Unfinished change={change} {...actions} />
                    </Card>
                  ))}
                </ul>
              </>
            );
          }}
        </Loaded>
      </Section>
      {changes.data && (
        <Section title={t("channelChange.title")}>
          <History changes={changes.data.items} />
        </Section>
      )}
    </>
  );
}
