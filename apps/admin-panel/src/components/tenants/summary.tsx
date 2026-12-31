"use client";

import Link from "next/link";
import { CopyText } from "@/components/copy-text";
import { DateTime } from "@/components/date-time";
import type { Tone } from "@/components/icon";
import { Details, Loaded, Section } from "@/components/section";
import { Chip, Status } from "@/components/status";
import { Table } from "@/components/table";
import { type MessageKey, t } from "@/i18n";
import { useResource } from "@/lib/api/use-resource";
import { labelOf } from "@/lib/labels";
import { isCleaning, isRunning } from "@/lib/provisioning";
import type { Tenant } from "@/lib/tenants";
import { ChannelStatus, ConnectionProblem, ConnectionStatus } from "./channel-status";
import { Health } from "./health";
import { License } from "./license";
import { Provisioning } from "./provisioning";
import { Rename } from "./rename";
import { useTenant } from "./tenant-frame";

type Reference = keyof Tenant["component_references"];

const REFERENCES: [Reference, MessageKey][] = [
  ["keygate_customer_id", "reference.keygateCustomer"],
  ["keygate_license_id", "reference.keygateLicense"],
  ["convoy_project_id", "reference.convoyProject"],
  ["n8n_credential_id", "reference.n8nCredential"],
  ["medusa_instance_id", "reference.medusaInstance"],
  ["medusa_database_name", "reference.medusaDatabase"],
  ["redis_db_index", "reference.redisIndex"],
];

const ATTEMPT_TONES: Record<string, Tone> = {
  queued: "progress",
  running: "progress",
  succeeded: "ok",
  failed: "danger",
};

const CLEANUP_TONES: Record<string, Tone> = {
  pending: "progress",
  running: "progress",
  succeeded: "ok",
  failed: "danger",
};

function Channels({ tenant }: { tenant: Tenant }) {
  return (
    <Section title={t("channels.title")}>
      {tenant.channels.map((channel) => (
        <ConnectionProblem key={channel.channel} {...channel} />
      ))}
      <Table
        caption={t("channels.title")}
        columns={[
          { header: t("channels.channel"), cell: (row) => <Chip label={labelOf("channel", row.channel)} /> },
          {
            header: t("tenants.status"),
            cell: (row) => <ChannelStatus status={row.ingestion_status} />,
          },
          {
            header: t("channels.connection"),
            cell: (row) => <ConnectionStatus connection={row.connection} />,
          },
          {
            header: t("channels.address"),
            cell: (row) =>
              row.webhook_url ? (
                <CopyText
                  label={t("channels.addressOf", { channel: labelOf("channel", row.channel) })}
                  value={row.webhook_url}
                />
              ) : (
                "—"
              ),
          },
        ]}
        rows={tenant.channels}
        rowKey={(row) => row.channel}
        empty={t("channels.none")}
      />
    </Section>
  );
}

function Attempts({ tenant }: { tenant: Tenant }) {
  const resource = useResource(
    "/admin/tenants/{tenant_id}/provisioning-attempts",
    { path: { tenant_id: tenant.tenant_id } },
    {
      // The tenant may end before the last read of its attempts.
      inProgress: ({ items }) =>
        tenant.status === "provisioning" ||
        items.some((attempt) => isRunning(attempt) || isCleaning(attempt)),
    },
  );
  return (
    <Section title={t("attempts.title")}>
      <Loaded resource={resource} failed={t("attempts.failed")}>
        {({ items }) => (
          <Table
            caption={t("attempts.title")}
            columns={[
              { header: t("attempts.started"), cell: (row) => <DateTime value={row.created_at} /> },
              {
                header: t("attempts.result"),
                cell: (row) => (
                  <Status
                    tone={ATTEMPT_TONES[row.status] ?? "neutral"}
                    label={labelOf("attemptStatus", row.status)}
                  />
                ),
              },
              {
                header: t("attempts.cleanup"),
                cell: (row) => (
                  <Status
                    tone={CLEANUP_TONES[row.cleanup_status] ?? "neutral"}
                    label={labelOf("cleanupStatus", row.cleanup_status)}
                  />
                ),
              },
              {
                header: t("attempts.finished"),
                cell: (row) => (row.finished_at ? <DateTime value={row.finished_at} /> : "—"),
              },
            ]}
            rows={items}
            rowKey={(row) => row.attempt_id}
            empty={t("attempts.none")}
          />
        )}
      </Loaded>
    </Section>
  );
}

export function TenantSummary() {
  const { tenant } = useTenant();
  return (
    <>
      <Provisioning />
      <Section title={t("tenant.data")} action={<Rename />}>
        <Details
          items={[
            [t("tenant.slug"), <code key="slug">{tenant.slug}</code>],
            [t("tenants.country"), labelOf("country", tenant.country_code)],
            [t("tenants.plan"), tenant.plan_code],
            [t("tenants.created"), <DateTime key="created" value={tenant.created_at} />],
            [t("tenant.updated"), <DateTime key="updated" value={tenant.updated_at} />],
            [
              t("activity.title"),
              <Link key="activity" href={`/activity?tenant_id=${tenant.tenant_id}`}>
                {t("activity.ofTenant")}
              </Link>,
            ],
          ]}
        />
      </Section>
      <Health />
      <Channels tenant={tenant} />
      <License />
      <Attempts tenant={tenant} />
      <Section title={t("reference.title")}>
        <Details
          items={REFERENCES.map(([name, label]) => {
            const value = tenant.component_references[name];
            return [
              t(label),
              value == null ? t("reference.none") : <code key={name}>{value}</code>,
            ];
          })}
        />
      </Section>
    </>
  );
}
