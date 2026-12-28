"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { Button } from "@/components/button";
import { DateTime } from "@/components/date-time";
import { Field } from "@/components/field";
import type { Tone } from "@/components/icon";
import { Pager } from "@/components/pager";
import { Loaded } from "@/components/section";
import { Chip, Status } from "@/components/status";
import { type Column, Table } from "@/components/table";
import { type MessageKey, t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError, errorText } from "@/lib/api/errors";
import type { components } from "@/lib/api/schema";
import { useResource } from "@/lib/api/use-resource";
import { labelOf } from "@/lib/labels";

type Entry = components["schemas"]["ActivityItem"];
/** The dates are days, in the time zone of the person. */
type Filters = { tenant_id: string; actor: string; from: string; to: string };

const SERVER = "server";
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

function startOf(day: string, daysLater = 0): Date {
  const date = new Date(`${day}T00:00:00`);
  date.setDate(date.getDate() + daysLater);
  return date;
}

/** The address can be written by hand: what is not valid is left out. */
function readAddress(params: URLSearchParams): Filters {
  const value = (name: string, valid: (text: string) => boolean) => {
    const text = params.get(name) ?? "";
    return valid(text) ? text : "";
  };
  const isDay = (text: string) =>
    /^[12]\d{3}-\d{2}-\d{2}$/.test(text) && !Number.isNaN(startOf(text).getTime());
  return {
    tenant_id: value("tenant_id", (text) => UUID.test(text)),
    actor: value("actor", (text) => text.length <= 255),
    from: value("from", isDay),
    to: value("to", isDay),
  };
}

function pageAddress(filters: Filters): string {
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value));
  return `/activity${query.size > 0 ? `?${query}` : ""}`;
}

/** The tenant that the person wrote, or why it is not clear which one it is. */
async function findTenant(text: string): Promise<{ id: string } | { problem: string }> {
  const { items, total } = await request("get", "/admin/tenants", {
    query: { search: text, page_size: 100 },
  });
  const written = text.toLowerCase();
  const exact = items.filter(
    ({ name, slug }) => name.toLowerCase() === written || slug === written,
  );
  const [found] = exact.length === 1 ? exact : items;
  if (!found) return { problem: t("activity.noTenant") };
  if (exact.length === 1 || total === 1) return { id: found.tenant_id };
  const some = (exact.length > 1 ? exact : items).slice(0, 5);
  return {
    problem: t("activity.manyTenants", {
      names: some.map(({ name, slug }) => `${name} (${slug})`).join(", "),
    }),
  };
}

type Operators = ReturnType<typeof useOperators>;
const useOperators = () => useResource("/admin/operators", {});

type FilterFormProps = {
  current: Filters;
  operators: Operators;
  onApply: (filters: Filters) => void;
};

function FilterForm({ current, operators, onApply }: FilterFormProps) {
  const filtered = useResource(
    "/admin/tenants/{tenant_id}",
    current.tenant_id ? { path: { tenant_id: current.tenant_id } } : null,
  );
  const [draft, setDraft] = useState(current);
  /** Null while it is the tenant of the address. */
  const [tenantText, setTenantText] = useState<string | null>(null);
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  // It has all of `current`, which is another object on every render.
  const address = pageAddress(current);
  // Going back in the browser changes the address, and the form follows it.
  useEffect(() => {
    setDraft(current);
    setTenantText(null);
    setProblem(undefined);
  }, [address]);

  const change = (name: "actor" | "from" | "to") => ({
    value: draft[name],
    onChange: ({ target }: { target: { value: string } }) =>
      setDraft({ ...draft, [name]: target.value }),
  });
  const backwards = Boolean(draft.from && draft.to && draft.from > draft.to);

  async function apply(event: FormEvent) {
    event.preventDefault();
    if (busy || backwards) return;
    setProblem(undefined);
    let { tenant_id } = draft;
    if (tenantText !== null) {
      tenant_id = "";
      if (tenantText.trim()) {
        setBusy(true);
        try {
          const found = await findTenant(tenantText.trim());
          if ("problem" in found) return setProblem(found.problem);
          tenant_id = found.id;
        } catch (failure) {
          if (!(failure instanceof ApiError)) throw failure;
          return setProblem(errorText(failure));
        } finally {
          setBusy(false);
        }
      }
    }
    onApply({ ...draft, tenant_id });
  }

  const emails = operators.data?.items.map(({ email }) => email) ?? [];
  const others = [...new Set([draft.actor, ...emails])].filter((name) => name && name !== SERVER);
  const missing = filtered.error && !filtered.data && tenantText === null;
  return (
    <search>
      <form className="filters" onSubmit={apply}>
        <Field
          label={t("tenants.name")}
          hint={t("activity.tenantHint")}
          error={problem ?? (missing ? t("activity.tenantUnknown") : undefined)}
        >
          {(control) => (
            <input
              {...control}
              type="search"
              maxLength={255}
              value={tenantText ?? filtered.data?.name ?? ""}
              onChange={(event) => {
                setTenantText(event.target.value);
                setProblem(undefined);
              }}
            />
          )}
        </Field>
        <Field
          label={t("audit.actor")}
          error={operators.error && !operators.data ? t("operators.failed") : undefined}
        >
          {(control) => (
            <select {...control} {...change("actor")}>
              <option value="">{t("tenants.all")}</option>
              {others.map((email) => (
                <option key={email} value={email}>
                  {email}
                </option>
              ))}
              <option value={SERVER}>{t("activity.server")}</option>
            </select>
          )}
        </Field>
        <Field
          label={t("activity.from")}
          error={backwards ? t("activity.backwards") : undefined}
        >
          {(control) => <input {...control} {...change("from")} type="date" />}
        </Field>
        <Field label={t("activity.to")}>
          {(control) => <input {...control} {...change("to")} type="date" />}
        </Field>
        <div className="filters__actions">
          <Button type="submit" busy={busy}>
            {t("tenants.filter")}
          </Button>
          {address !== "/activity" && <Link href="/activity">{t("tenants.clear")}</Link>}
        </div>
      </form>
    </search>
  );
}

const IN_PROGRESS = ["queued", "running", "pending"];
const isInProgress = ({ operation_status: status }: Entry) =>
  status !== null && IN_PROGRESS.includes(status);

/** What an action that was accepted is doing, or how it ended. */
const OPERATIONS: Record<string, [Tone, MessageKey]> = {
  ...Object.fromEntries(
    IN_PROGRESS.map((status) => [status, ["progress", "activityResult.running"]]),
  ),
  succeeded: ["ok", "activityResult.succeeded"],
  incomplete: ["warning", "activityResult.incomplete"],
  failed: ["danger", "activityResult.failed"],
  cancelled: ["neutral", "activityResult.cancelled"],
};
const OUTCOMES: Record<NonNullable<Entry["outcome"]>, [Tone, MessageKey]> = {
  succeeded: ["ok", "activityResult.succeeded"],
  accepted: ["neutral", "activityResult.accepted"],
  rejected: ["warning", "activityResult.rejected"],
  failed: ["danger", "activityResult.failed"],
};

function Result({ entry }: { entry: Entry }) {
  const [tone, label] = (entry.operation_status && OPERATIONS[entry.operation_status]) ||
    (entry.outcome && OUTCOMES[entry.outcome]) || ["neutral", "activityResult.unconfirmed"];
  return (
    <>
      <Status tone={tone as Tone} label={t(label as MessageKey)} />
      {entry.error_code && (
        <span className="table__detail">{labelOf("error", entry.error_code)}</span>
      )}
    </>
  );
}

function Target({ entry, emails }: { entry: Entry; emails: Map<string, string> }) {
  const { target_type: type, target_id: id } = entry;
  if (!type || !id) return "—";
  if (type === "channel") return <Chip label={labelOf("channel", id)} />;
  const email = type === "operator" && emails.get(id);
  if (email) return email;
  return (
    <>
      {t(`activityTarget.${type}`)} <code>{id}</code>
    </>
  );
}

function actorName(actor: string | null): string {
  if (actor === null) return t("activity.unknownActor");
  return actor === SERVER ? t("activity.server") : actor;
}

function Entries({ filters, operators }: { filters: Filters; operators: Operators }) {
  const [cursors, setCursors] = useState<string[]>([]);
  const { tenant_id, actor, from, to } = filters;
  const resource = useResource(
    "/admin/activity",
    {
      query: {
        tenant_id,
        actor,
        from: from && startOf(from).toISOString(),
        // The whole last day.
        to: to && startOf(to, 1).toISOString(),
        cursor: cursors.at(-1),
      } as { cursor?: string },
    },
    { inProgress: ({ items }) => items.some(isInProgress) },
  );
  const emails = new Map(operators.data?.items.map(({ id, email }) => [id, email]));
  const columns: Column<Entry>[] = [
    { header: t("audit.when"), cell: (row) => <DateTime value={row.occurred_at} /> },
    { header: t("audit.actor"), cell: (row) => actorName(row.actor) },
    { header: t("audit.action"), cell: (row) => labelOf("activityAction", row.action) },
    {
      header: t("tenants.name"),
      cell: (row) =>
        row.tenant_id ? (
          <Link href={`/tenants/${row.tenant_id}`}>{row.tenant_name ?? row.tenant_id}</Link>
        ) : (
          "—"
        ),
    },
    { header: t("activity.target"), cell: (row) => <Target entry={row} emails={emails} /> },
    { header: t("activity.result"), cell: (row) => <Result entry={row} /> },
    { header: t("activity.reference"), cell: (row) => <code>{row.correlation_id}</code> },
  ];
  return (
    <Loaded resource={resource} failed={t("activity.failed")}>
      {({ items, next_cursor }) => (
        <>
          <Table
            caption={t("activity.title")}
            columns={columns}
            rows={items}
            rowKey={(row) => row.id}
            empty={t("activity.none")}
          />
          {items.some((item) => item.outcome === null) && (
            <p className="field__hint">{t("activity.unconfirmedHelp")}</p>
          )}
          <Pager next={next_cursor} cursors={cursors} onMove={setCursors} />
        </>
      )}
    </Loaded>
  );
}

export function Activity() {
  const router = useRouter();
  const filters = readAddress(new URLSearchParams(useSearchParams()));
  const operators = useOperators();
  // Searching again with the same filters reads what is new.
  const [round, setRound] = useState(0);
  function apply(next: Filters) {
    setRound(round + 1);
    router.push(pageAddress(next));
  }
  return (
    <>
      <h1>{t("activity.title")}</h1>
      <p>{t("activity.text")}</p>
      <FilterForm current={filters} operators={operators} onApply={apply} />
      <Entries
        key={`${round} ${pageAddress(filters)}`}
        filters={filters}
        operators={operators}
      />
    </>
  );
}
