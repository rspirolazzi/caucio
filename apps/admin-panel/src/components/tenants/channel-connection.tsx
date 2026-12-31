"use client";

import { type ReactNode, useId, useState } from "react";
import { ActionForm } from "@/components/action-form";
import { CopyText } from "@/components/copy-text";
import { DateTime } from "@/components/date-time";
import { type ControlProps, Field } from "@/components/field";
import { ToneIcon } from "@/components/icon";
import { Notice } from "@/components/notice";
import { Loaded } from "@/components/section";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { useResource } from "@/lib/api/use-resource";
import type { ChannelState, Connection, RealChannel } from "@/lib/channels";
import { labelOf } from "@/lib/labels";
import { useTenant } from "./tenant-frame";

const CONNECTION = "/admin/tenants/{tenant_id}/channels/{channel}/connection";

type DialogProps = {
  channel: ChannelState;
  refresh: () => Promise<unknown>;
  follow: (changeId: string) => void;
  onClose: () => void;
};

const useConnection = ({ channel }: ChannelState) => {
  const { tenant } = useTenant();
  const names = { channel: labelOf("channel", channel), tenant: tenant.name };
  // Only the channels with a real connection open these dialogs.
  const path = { tenant_id: tenant.tenant_id, channel: channel as RealChannel };
  return { names, path };
};

type Values = {
  environment: string;
  country: string;
  chain_id: string;
  store_id: string;
  client_id: string;
  client_secret: string;
  webhook_secret: string;
};
type Name = keyof Values;

const COMMON: Name[] = ["environment", "country", "store_id", "client_id", "client_secret"];
const NAMES: Record<RealChannel, Name[]> = {
  rappi: COMMON,
  pedidosya: [
    "environment", "country", "chain_id", "store_id", "client_id", "client_secret", "webhook_secret",
  ],
};
const KEYS: Name[] = ["client_secret", "webhook_secret"];
const MIN_WEBHOOK_SECRET = 12;

function problemOf(name: Name, value: string): string | undefined {
  if (!value) return t(`connection.missing.${name}`);
  if ((name === "store_id" || name === "chain_id") && !/^[A-Za-z0-9_.-]{1,64}$/.test(value))
    return t("connection.identifier");
  if (name === "webhook_secret" && value.length < MIN_WEBHOOK_SECRET)
    return t("connection.short", { count: MIN_WEBHOOK_SECRET });
  return undefined;
}

/** What is stored, without the keys, that nobody can read again. */
function storedValue(name: Name, stored: Connection | undefined, country: string): string {
  if (!stored || KEYS.includes(name) || name === "client_id") return "";
  if (name === "country")
    return stored.country ?? (stored.countries.includes(country) ? country : "");
  return stored[name as "environment" | "store_id" | "chain_id"] ?? "";
}

export function ConnectDialog({ channel, refresh, follow, onClose }: DialogProps) {
  const { tenant } = useTenant();
  const { names, path } = useConnection(channel);
  const connection = useResource(CONNECTION, { path });
  // The keys are only here, until they are sent or the dialog is closed.
  const [typed, setTyped] = useState<Partial<Values>>({});
  const [checked, setChecked] = useState(false);
  const stored = connection.data;
  const fields = NAMES[path.channel];
  const valueOf = (name: Name) =>
    (typed[name] ?? storedValue(name, stored, tenant.country_code)).trim();
  const replaces = stored?.status != null;

  const control = (name: Name, props: ControlProps): ReactNode => {
    const shared = {
      ...props,
      value: typed[name] ?? storedValue(name, stored, tenant.country_code),
      onChange: (event: { target: { value: string } }) =>
        setTyped((all) => ({ ...all, [name]: event.target.value })),
    };
    if (name === "environment" || name === "country") {
      const options = name === "country" ? (stored?.countries ?? []) : ["sandbox", "production"];
      return (
        <select {...shared}>
          <option value="">{t("connection.choose")}</option>
          {options.map((option) => (
            <option key={option} value={option}>
              {labelOf(name, option)}
            </option>
          ))}
        </select>
      );
    }
    return (
      <input {...shared} type={KEYS.includes(name) ? "password" : "text"} autoComplete="off" />
    );
  };

  return (
    <ActionForm
      title={t(replaces ? "connection.replaceTitle" : "connection.title", names)}
      failed={t("connection.failed", names)}
      submit={t(replaces ? "connection.replaceSubmit" : "connection.submit", names)}
      waiting={connection.isValidating}
      check={() => {
        setChecked(true);
        return stored !== undefined && !fields.some((name) => problemOf(name, valueOf(name)));
      }}
      send={async () => {
        const change = await request("put", CONNECTION, {
          path,
          body: {
            environment: valueOf("environment") as "sandbox" | "production",
            country: valueOf("country"),
            store_id: valueOf("store_id"),
            client_id: valueOf("client_id"),
            client_secret: valueOf("client_secret"),
            chain_id: fields.includes("chain_id") ? valueOf("chain_id") : null,
            webhook_secret: fields.includes("webhook_secret") ? valueOf("webhook_secret") : null,
            expected_configured_at: stored?.configured_at ?? null,
          },
        });
        setTyped({});
        follow(change.id);
        await refresh();
      }}
      onFailed={() => {
        // Everything typed stays, except the keys.
        setTyped(({ client_secret: _key, webhook_secret: _other, ...rest }) => rest);
        setChecked(false);
        return Promise.all([refresh(), connection.mutate()]);
      }}
      onClose={onClose}
    >
      <p>{t(`connection.where.${path.channel}`)}</p>
      <Loaded resource={connection} failed={t("connection.unreadable")}>
        {({ webhook_url: address, configured_at: since }) => (
          <>
            {since && (
              <p>
                {t("connection.since")} <DateTime value={since} />. {t("connection.replaces")}
              </p>
            )}
            {path.channel === "pedidosya" && (
              <div>
                <p>{t("connection.address")}</p>
                <CopyText label={t("channels.addressOf", names)} value={address} />
              </div>
            )}
          </>
        )}
      </Loaded>
      {fields.map((name) => (
        <Field
          key={name}
          label={t(`connection.field.${name}`)}
          hint={labelOf(`connection.hint.${path.channel}`, name)}
          error={checked ? problemOf(name, valueOf(name)) : undefined}
        >
          {(props) => control(name, props)}
        </Field>
      ))}
      {valueOf("environment") === "production" && (
        <Notice tone="warning" title={t("connection.production")} />
      )}
      <p>{t("connection.hidden")}</p>
    </ActionForm>
  );
}

/** What can be confirmed: that it has open orders, or that nobody could count them. */
const CONFIRMABLE = [
  "CHANNEL_ORDERS_OPEN",
  "TENANT_INSTANCE_UNAVAILABLE",
  "TENANT_INSTANCE_OUTDATED",
];

export function DisconnectDialog({ channel, refresh, follow, onClose }: DialogProps) {
  const { names, path } = useConnection(channel);
  const [asked, setAsked] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [checked, setChecked] = useState(false);
  const problemId = useId();
  const unconfirmed = checked && !confirmed;
  return (
    <ActionForm
      title={t("disconnect.title", names)}
      failed={t("disconnect.failed", names)}
      submit={t("disconnect.submit", names)}
      danger
      check={() => {
        setChecked(true);
        return !asked || confirmed;
      }}
      send={async () => {
        const change = await request("delete", CONNECTION, {
          path,
          query: { confirm_open_orders: confirmed },
        });
        follow(change.id);
        await refresh();
      }}
      onFailed={async ({ code }) => {
        if (CONFIRMABLE.includes(code)) {
          setAsked(true);
          setChecked(false);
        }
        await refresh();
      }}
      onClose={onClose}
    >
      <ul>
        <li>{t("disconnect.orders", names)}</li>
        <li>{t("disconnect.openOrders", names)}</li>
        <li>{t("disconnect.keys")}</li>
        <li>{t("disableChannel.others")}</li>
      </ul>
      {path.channel === "pedidosya" && <p>{t("disconnect.portal")}</p>}
      {asked && (
        <div>
          <label className="choice">
            <input
              type="checkbox"
              checked={confirmed}
              aria-invalid={unconfirmed || undefined}
              aria-describedby={unconfirmed ? problemId : undefined}
              onChange={(event) => setConfirmed(event.target.checked)}
            />
            {t("disconnect.confirm", names)}
          </label>
          {unconfirmed && (
            <span className="field__error" id={problemId}>
              <ToneIcon tone="danger" />
              {t("disconnect.unconfirmed")}
            </span>
          )}
        </div>
      )}
    </ActionForm>
  );
}
