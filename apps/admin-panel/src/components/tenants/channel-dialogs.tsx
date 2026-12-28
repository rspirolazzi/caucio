"use client";

import { useState } from "react";
import { ActionForm } from "@/components/action-form";
import { Button } from "@/components/button";
import { DateTime } from "@/components/date-time";
import { Dialog } from "@/components/dialog";
import { Field } from "@/components/field";
import { Notice } from "@/components/notice";
import { Loaded } from "@/components/section";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { useResource } from "@/lib/api/use-resource";
import { type Channel, type ChannelState, MAX_PENDING } from "@/lib/channels";
import { labelOf } from "@/lib/labels";
import { useTenant } from "./tenant-frame";

type DialogProps = {
  /** Reads everything of the page again. */
  refresh: () => Promise<unknown>;
  /** Tells how a change ends, also if it ends before the page reads it. */
  follow: (changeId: string) => void;
  onClose: () => void;
};
type ChannelDialogProps = DialogProps & { channel: ChannelState };

const ON_SAVE = {
  configured: "secret.hidden",
  pending_credentials: "secret.once",
  disabled: "secret.enables",
} as const;

/** The channel and the tenant, to say which one is affected. */
function useNames({ channel }: ChannelState) {
  const { tenant } = useTenant();
  const names = { channel: labelOf("channel", channel), tenant: tenant.name };
  return { names, path: { tenant_id: tenant.tenant_id, channel } };
}

type AddDialogProps = DialogProps & { available: Channel[] };

export function AddDialog({ available, refresh, follow, onClose }: AddDialogProps) {
  const { tenant } = useTenant();
  const [channel, setChannel] = useState<Channel | "">("");
  const [checked, setChecked] = useState(false);
  return (
    <ActionForm
      title={t("addChannel.title", { tenant: tenant.name })}
      failed={t("addChannel.failed")}
      submit={t("addChannel.submit")}
      check={() => {
        setChecked(true);
        return channel !== "";
      }}
      send={async () => {
        if (channel === "") return;
        const change = await request("post", "/admin/tenants/{tenant_id}/channels", {
          path: { tenant_id: tenant.tenant_id },
          body: { channel },
        });
        follow(change.id);
        await refresh();
      }}
      onFailed={refresh}
      onClose={onClose}
    >
      <Field
        label={t("channels.channel")}
        error={checked && !channel ? t("addChannel.missing") : undefined}
      >
        {(control) => (
          <select
            {...control}
            value={channel}
            onChange={(event) => setChannel(event.target.value as Channel)}
          >
            <option value="">{t("addChannel.choose")}</option>
            {/* It stays if the page finds out behind the dialog that it was already added. */}
            {(channel === "" || available.includes(channel) ? available : [channel, ...available]).map(
              (item) => (
                <option key={item} value={item}>
                  {labelOf("channel", item)}
                </option>
              ),
            )}
          </select>
        )}
      </Field>
      <p>{t("addChannel.next")}</p>
    </ActionForm>
  );
}

export function SecretDialog({ channel, refresh, onClose }: ChannelDialogProps) {
  const { names, path } = useNames(channel);
  const config = useResource("/admin/tenants/{tenant_id}/channels/{channel}/source-config", {
    path,
  });
  // Only here, until it is saved or the dialog is closed.
  const [secret, setSecret] = useState("");
  const [checked, setChecked] = useState(false);
  const seen = config.data?.configured_at ?? null;
  return (
    <ActionForm
      title={t("secret.title", names)}
      failed={t("secret.failed")}
      submit={t("secret.submit")}
      // What it says about the current secret may be old.
      waiting={config.isValidating}
      check={() => {
        setChecked(true);
        return config.data !== undefined && secret.trim() !== "";
      }}
      send={async () => {
        await request("put", "/admin/tenants/{tenant_id}/channels/{channel}/source-config", {
          path,
          body: { hmac_secret: secret.trim(), expected_configured_at: seen },
        });
        setSecret("");
        await refresh();
      }}
      onFailed={() => Promise.all([refresh(), config.mutate()])}
      onClose={onClose}
    >
      <Loaded resource={config} failed={t("secret.unreadable")}>
        {() => (
          <p>
            {seen ? (
              <>
                {t("secret.current")} <DateTime value={seen} />. {t("secret.replaced")}
              </>
            ) : (
              t("secret.none")
            )}
          </p>
        )}
      </Loaded>
      <Field
        label={t("secret.label")}
        hint={t("secret.hint", names)}
        error={checked && !secret.trim() ? t("secret.missing") : undefined}
      >
        {(control) => (
          <input
            {...control}
            type="password"
            autoComplete="off"
            value={secret}
            onChange={(event) => setSecret(event.target.value)}
          />
        )}
      </Field>
      <p>{t(ON_SAVE[channel.ingestion_status ?? "pending_credentials"])}</p>
    </ActionForm>
  );
}

export function DisableDialog({ channel, refresh, onClose }: ChannelDialogProps) {
  const { names, path } = useNames(channel);
  return (
    <ActionForm
      title={t("disableChannel.title", names)}
      failed={t("disableChannel.failed")}
      submit={t("disableChannel.submit", names)}
      danger
      check={() => true}
      send={async () => {
        await request(
          "post",
          "/admin/tenants/{tenant_id}/channels/{channel}/source-config/disable",
          { path },
        );
        await refresh();
      }}
      onFailed={refresh}
      onClose={onClose}
    >
      <ul>
        <li>{t("disableChannel.orders")}</li>
        <li>{t("disableChannel.kept")}</li>
        <li>{t("disableChannel.others")}</li>
      </ul>
    </ActionForm>
  );
}

function pendingText(pending: number | null | undefined): string {
  // Also if the answer could not be read.
  if (pending == null) return t("removeChannel.pendingUnknown");
  if (pending === 0) return t("removeChannel.pendingNone");
  if (pending === 1) return t("removeChannel.pendingOne");
  const count = pending >= MAX_PENDING ? t("removeChannel.orMore", { count: MAX_PENDING }) : pending;
  return t("removeChannel.pending", { count });
}

type RemoveDialogProps = ChannelDialogProps & { last: boolean; onDisable: () => void };

export function RemoveDialog(props: RemoveDialogProps) {
  const { channel, last, refresh, follow, onDisable, onClose } = props;
  const { names, path } = useNames(channel);
  const impact = useResource(
    "/admin/tenants/{tenant_id}/channels/{channel}/removal-impact",
    last ? null : { path },
  );
  const title = t("removeChannel.title", names);
  if (last) {
    const enabled = channel.ingestion_status !== null && channel.ingestion_status !== "disabled";
    return (
      <Dialog
        title={title}
        onClose={onClose}
        actions={
          <>
            <Button variant="secondary" onClick={onClose}>
              {t("common.cancel")}
            </Button>
            {enabled && (
              <Button variant="danger" onClick={onDisable}>
                {t("disableChannel.submit", names)}
              </Button>
            )}
          </>
        }
      >
        <p>{t("removeChannel.last", names)}</p>
        {enabled && <p>{t("removeChannel.disableInstead")}</p>}
      </Dialog>
    );
  }
  const pending = impact.error ? null : impact.data?.pending_deliveries;
  return (
    <ActionForm
      title={title}
      failed={t("removeChannel.failed")}
      submit={t("removeChannel.submit", names)}
      danger
      // Nobody should confirm before knowing what is lost.
      waiting={impact.isValidating}
      check={() => true}
      send={async () => {
        const change = await request("delete", "/admin/tenants/{tenant_id}/channels/{channel}", {
          path,
        });
        follow(change.id);
        await refresh();
      }}
      onFailed={refresh}
      onClose={onClose}
    >
      {impact.isValidating && pending === undefined ? (
        <p role="status">{t("removeChannel.checking")}</p>
      ) : (
        <Notice tone={pending === 0 ? "neutral" : "warning"} title={pendingText(pending)} />
      )}
      <ul>
        <li>{t("removeChannel.orders")}</li>
        <li>{t("removeChannel.deleted")}</li>
        <li>{t("removeChannel.kept")}</li>
        <li>{t("disableChannel.others")}</li>
      </ul>
      <p>{t("removeChannel.pause")}</p>
    </ActionForm>
  );
}
