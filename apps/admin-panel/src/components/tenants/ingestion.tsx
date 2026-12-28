"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { Button } from "@/components/button";
import { DateTime } from "@/components/date-time";
import { Field } from "@/components/field";
import type { Tone } from "@/components/icon";
import { Notice } from "@/components/notice";
import { Pager } from "@/components/pager";
import { Loaded, Section } from "@/components/section";
import { Chip, Status } from "@/components/status";
import { type Column, Table } from "@/components/table";
import { type MessageKey, t } from "@/i18n";
import type { components } from "@/lib/api/schema";
import { useResource } from "@/lib/api/use-resource";
import { labelOf } from "@/lib/labels";
import { CHANNELS } from "@/lib/tenants";
import { AfterProvisioning, useTenant } from "./tenant-frame";

type Delivery = components["schemas"]["WebhookDelivery"];
type Metric = components["schemas"]["WebhookMetric"];
type Alert = components["schemas"]["IngestionAlert"];
type Outcome = Delivery["status"];

const HOUR = 3_600_000;
const PERIODS = { day: 24 * HOUR, week: 7 * 24 * HOUR, month: 30 * 24 * HOUR };
type Period = keyof typeof PERIODS;
const PERIOD_NAMES = Object.keys(PERIODS) as Period[];

const TONES: Record<Outcome, Tone> = {
  received: "progress",
  delivered: "ok",
  failed: "danger",
  discarded: "warning",
};
const OUTCOMES = ["delivered", "failed", "discarded", "received"] as const satisfies Outcome[];

type Filters = {
  period: Period;
  channel: (typeof CHANNELS)[number] | "";
  status: Outcome | "";
};

/** The address can be written by hand: what is not an option is left out. */
function readAddress(params: URLSearchParams): Filters {
  const option = <T extends string>(name: string, options: readonly T[]) =>
    options.find((value) => value === params.get(name));
  return {
    period: option("period", PERIOD_NAMES) ?? "day",
    channel: option("channel", CHANNELS) ?? "",
    status: option("status", OUTCOMES) ?? "",
  };
}

type SelectProps = {
  label: string;
  value: string;
  options: [value: string, label: string][];
  onChange: (value: string) => void;
};

function Select({ label, value, options, onChange }: SelectProps) {
  return (
    <Field label={label}>
      {(control) => (
        <select {...control} value={value} onChange={(event) => onChange(event.target.value)}>
          {options.map(([option, text]) => (
            <option key={option} value={option}>
              {text}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

type FilterFormProps = { current: Filters; onApply: (filters: Filters) => void };

function FilterForm({ current, onApply }: FilterFormProps) {
  const { tenant } = useTenant();
  const [draft, setDraft] = useState(current);
  // Going back in the browser changes the address, and the form follows it.
  useEffect(() => setDraft(current), [current.period, current.channel, current.status]);
  const change = (name: keyof Filters) => (value: string) =>
    setDraft({ ...draft, [name]: value } as Filters);
  const all: [string, string] = ["", t("tenants.all")];
  return (
    <search>
      <form
        className="filters"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          onApply(draft);
        }}
      >
        <Select
          label={t("ingestion.period")}
          value={draft.period}
          options={PERIOD_NAMES.map((name) => [name, t(`ingestion.period.${name}`)])}
          onChange={change("period")}
        />
        <Select
          label={t("ingestion.channel")}
          value={draft.channel}
          options={[
            all,
            ...tenant.channels.map(({ channel }): [string, string] => [
              channel,
              labelOf("channel", channel),
            ]),
          ]}
          onChange={change("channel")}
        />
        <Select
          label={t("ingestion.outcome")}
          value={draft.status}
          options={[
            all,
            ...OUTCOMES.map((name): [string, string] => [name, t(`deliveryStatus.${name}`)]),
          ]}
          onChange={change("status")}
        />
        <div className="filters__actions">
          <Button type="submit">{t("ingestion.apply")}</Button>
        </div>
      </form>
    </search>
  );
}

type Query = { from: string; to: string; channel?: Filters["channel"] };

const channelCell = (row: { channel: string }) => <Chip label={labelOf("channel", row.channel)} />;
/** A row can have more than what was counted. */
const count = (name: "received" | "delivered" | "failed" | "discarded", header: MessageKey) => ({
  header: t(header),
  cell: (row: Metric) =>
    row.truncated ? t("ingestion.atLeast", { count: row[name] }) : String(row[name]),
});
const METRICS: Column<Metric>[] = [
  { header: t("ingestion.channel"), cell: channelCell },
  count("received", "ingestion.received"),
  count("delivered", "ingestion.delivered"),
  count("failed", "ingestion.failed"),
  count("discarded", "ingestion.discarded"),
];

function Counts({ query }: { query: Query }) {
  const { tenant } = useTenant();
  const resource = useResource("/admin/tenants/{tenant_id}/webhook-metrics", {
    path: { tenant_id: tenant.tenant_id },
    query: query as { from: string },
  });
  return (
    <Section title={t("ingestion.counts")}>
      <Loaded resource={resource} failed={t("ingestion.countsFailed")}>
        {({ items, from, to }) => (
          <>
            <p>
              {t("ingestion.from")} <DateTime value={from} /> {t("ingestion.to")}{" "}
              <DateTime value={to} />
            </p>
            {items.some((item) => item.truncated) && (
              <Notice tone="warning" title={t("ingestion.incomplete")}>
                <p>{t("ingestion.incompleteText")}</p>
              </Notice>
            )}
            <Table
              caption={t("ingestion.counts")}
              columns={METRICS}
              rows={items}
              rowKey={(row) => row.channel}
              empty={t("ingestion.noChannels")}
            />
            <p className="field__hint">{t("ingestion.countsHelp")}</p>
          </>
        )}
      </Loaded>
    </Section>
  );
}

const DELIVERIES: Column<Delivery>[] = [
  { header: t("ingestion.receivedAt"), cell: (row) => <DateTime value={row.received_at} /> },
  { header: t("ingestion.channel"), cell: channelCell },
  {
    header: t("ingestion.outcome"),
    cell: (row) => <Status tone={TONES[row.status]} label={t(`deliveryStatus.${row.status}`)} />,
  },
  { header: t("ingestion.attempts"), cell: (row) => row.attempts },
  { header: t("ingestion.event"), cell: (row) => <code>{row.event_id}</code> },
];

function Deliveries({ query, status }: { query: Query; status: Filters["status"] }) {
  const { tenant } = useTenant();
  const [cursors, setCursors] = useState<string[]>([]);
  const resource = useResource("/admin/tenants/{tenant_id}/webhook-deliveries", {
    path: { tenant_id: tenant.tenant_id },
    query: { ...query, status, cursor: cursors.at(-1) } as { cursor?: string },
  });
  return (
    <Section title={t("ingestion.deliveries")}>
      <Loaded resource={resource} failed={t("ingestion.deliveriesFailed")}>
        {({ items, next_cursor, truncated }) => (
          <>
            {truncated && !next_cursor && (
              <Notice tone="warning" title={t("ingestion.olderMissing")}>
                <p>{t("ingestion.incompleteText")}</p>
              </Notice>
            )}
            <Table
              caption={t("ingestion.deliveries")}
              columns={DELIVERIES}
              rows={items}
              rowKey={(row) => row.delivery_id}
              empty={t("ingestion.noDeliveries")}
            />
            <Pager next={next_cursor} cursors={cursors} onMove={setCursors} />
          </>
        )}
      </Loaded>
    </Section>
  );
}

const ALERTS: Column<Alert>[] = [
  { header: t("ingestion.rawStatus"), cell: (row) => <code>{row.raw_status}</code> },
  { header: t("ingestion.channel"), cell: channelCell },
  { header: t("ingestion.order"), cell: (row) => <code>{row.external_order_id}</code> },
  { header: t("ingestion.detected"), cell: (row) => <DateTime value={row.detected_at} /> },
];

function Alerts({ channel }: { channel: Filters["channel"] }) {
  const { tenant } = useTenant();
  const [cursors, setCursors] = useState<string[]>([]);
  const resource = useResource("/admin/tenants/{tenant_id}/ingestion-alerts", {
    path: { tenant_id: tenant.tenant_id },
    query: { channel, resolved: false, cursor: cursors.at(-1) } as { cursor?: string },
  });
  return (
    <Section title={t("ingestion.alerts")}>
      <p>{t("ingestion.alertsHelp")}</p>
      <Loaded resource={resource} failed={t("ingestion.alertsFailed")}>
        {({ items, next_cursor }) => (
          <>
            <Table
              caption={t("ingestion.alerts")}
              columns={ALERTS}
              rows={items}
              rowKey={(row) => row.id}
              empty={t("ingestion.noAlerts")}
            />
            <Pager next={next_cursor} cursors={cursors} onMove={setCursors} />
          </>
        )}
      </Loaded>
    </Section>
  );
}

function Ingestion() {
  const router = useRouter();
  const pathname = usePathname();
  const filters = readAddress(new URLSearchParams(useSearchParams()));
  // Fixed until it is asked again, so that new orders do not move the pages of the list.
  const [now, setNow] = useState(Date.now);
  const query: Query = {
    from: new Date(now - PERIODS[filters.period]).toISOString(),
    to: new Date(now).toISOString(),
    channel: filters.channel,
  };
  function apply(next: Filters) {
    setNow(Date.now());
    router.push(`${pathname}?${new URLSearchParams(Object.entries(next).filter(([, v]) => v))}`);
  }
  // Another search starts again from the first page.
  const key = JSON.stringify([query, filters.status]);
  return (
    <>
      <FilterForm current={filters} onApply={apply} />
      <Counts query={query} />
      <Deliveries key={`deliveries ${key}`} query={query} status={filters.status} />
      <Alerts key={`alerts ${now} ${filters.channel}`} channel={filters.channel} />
    </>
  );
}

export function TenantIngestion() {
  return (
    <AfterProvisioning>
      <Ingestion />
    </AfterProvisioning>
  );
}
