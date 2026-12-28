"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, useEffect, useState } from "react";
import { Button } from "@/components/button";
import { DateTime } from "@/components/date-time";
import { Field } from "@/components/field";
import { Notice } from "@/components/notice";
import { Loaded } from "@/components/section";
import { type Column, Table } from "@/components/table";
import { t } from "@/i18n";
import type { components } from "@/lib/api/schema";
import { useResource } from "@/lib/api/use-resource";
import { labelOf } from "@/lib/labels";
import { AdminOnly } from "@/lib/session";
import { COUNTRIES, isChanging, TENANT_STATUSES } from "@/lib/tenants";
import { TenantStatusLabel } from "./tenant-status";

type Row = components["schemas"]["TenantListItem"];
type Filters = { search: string; country_code: string; plan_code: string; status: string };

function pageAddress(filters: Filters, page = 1): string {
  const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value));
  if (page > 1) query.set("page", String(page));
  return `/tenants${query.size > 0 ? `?${query}` : ""}`;
}

/** The address can be written by hand: what is not an option is left out. */
function readAddress(params: URLSearchParams) {
  const option = <T extends string>(name: string, options: readonly T[]) =>
    options.find((value) => value === params.get(name)) ?? "";
  const page = Number(params.get("page"));
  return {
    page: Number.isInteger(page) && page >= 1 && page <= 1_000_000 ? page : 1,
    search: (params.get("search") ?? "").trim().slice(0, 255),
    country_code: option("country_code", COUNTRIES),
    plan_code: (params.get("plan_code") ?? "").slice(0, 64),
    status: option("status", TENANT_STATUSES),
  };
}

const COLUMNS: Column<Row>[] = [
  {
    header: t("tenants.name"),
    cell: (row) => <Link href={`/tenants/${row.tenant_id}`}>{row.name}</Link>,
  },
  { header: t("tenants.country"), cell: (row) => labelOf("country", row.country_code) },
  { header: t("tenants.plan"), cell: (row) => row.plan_code },
  { header: t("tenants.status"), cell: (row) => <TenantStatusLabel status={row.status} /> },
  { header: t("tenants.created"), cell: (row) => <DateTime value={row.created_at} dayOnly /> },
  {
    header: t("tenants.channels"),
    cell: (row) =>
      t("tenants.channelsOf", { active: row.channels_active, total: row.channels_total }),
  },
];

function FilterForm({ current }: { current: Filters }) {
  const router = useRouter();
  const plans = useResource("/admin/plans", {});
  const [draft, setDraft] = useState(current);
  // It has all of `current`, which is another object on every render.
  const address = pageAddress(current);
  // Going back in the browser changes the address, and the form follows it.
  useEffect(() => setDraft(current), [address]);

  const change = (name: keyof Filters) => ({
    value: draft[name],
    onChange: ({ target }: { target: { value: string } }) =>
      setDraft({ ...draft, [name]: target.value }),
  });
  function apply(event: FormEvent) {
    event.preventDefault();
    router.push(pageAddress({ ...draft, search: draft.search.trim() }));
  }

  const codes = new Set(plans.data?.items.map((plan) => plan.code));
  if (draft.plan_code) codes.add(draft.plan_code);
  return (
    <search>
      <form className="filters" onSubmit={apply}>
        <Field label={t("tenants.search")}>
          {(control) => <input {...control} {...change("search")} type="search" maxLength={255} />}
        </Field>
        <Field label={t("tenants.country")}>
          {(control) => (
            <select {...control} {...change("country_code")}>
              <option value="">{t("tenants.all")}</option>
              {COUNTRIES.map((code) => (
                <option key={code} value={code}>
                  {t(`country.${code}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field
          label={t("tenants.plan")}
          error={plans.error && !plans.data ? t("tenants.plansFailed") : undefined}
        >
          {(control) => (
            <select {...control} {...change("plan_code")}>
              <option value="">{t("tenants.all")}</option>
              {[...codes].map((code) => (
                <option key={code} value={code}>
                  {code}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("tenants.status")}>
          {(control) => (
            <select {...control} {...change("status")}>
              <option value="">{t("tenants.all")}</option>
              {TENANT_STATUSES.map((status) => (
                <option key={status} value={status}>
                  {t(`tenantStatus.${status}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <div className="filters__actions">
          <Button type="submit">{t("tenants.filter")}</Button>
          {address !== "/tenants" && <Link href="/tenants">{t("tenants.clear")}</Link>}
          {plans.error && !plans.data && (
            <Button
              variant="secondary"
              busy={plans.isValidating}
              onClick={() => void plans.mutate()}
            >
              {t("tenants.plansRetry")}
            </Button>
          )}
        </div>
      </form>
    </search>
  );
}

function NothingHere({ total, filtered, first }: { total: number; filtered: boolean; first: string }) {
  if (total > 0) {
    return (
      <Notice tone="neutral" title={t("tenants.noPage")}>
        <Link href={first}>{t("tenants.firstPage")}</Link>
      </Notice>
    );
  }
  if (filtered) {
    return (
      <Notice tone="neutral" title={t("tenants.noMatches")}>
        <p>{t("tenants.noMatchesText")}</p>
      </Notice>
    );
  }
  return (
    <Notice tone="neutral" title={t("tenants.none")}>
      <p>{t("tenants.noneText")}</p>
    </Notice>
  );
}

export function TenantListing() {
  const { page, ...filters } = readAddress(new URLSearchParams(useSearchParams()));
  const tenants = useResource(
    "/admin/tenants",
    { query: { ...filters, page } as { page: number } },
    { inProgress: (data) => data.items.some((item) => isChanging(item.status)) },
  );
  const filtered = Object.values(filters).some(Boolean);
  return (
    <>
      <div className="page-head">
        <h1>{t("tenants.title")}</h1>
        <AdminOnly>
          <Link className="button" href="/tenants/new">
            {t("newTenant.title")}
          </Link>
        </AdminOnly>
      </div>
      <FilterForm current={filters} />
      <Loaded resource={tenants} failed={t("tenants.failed")}>
        {({ items, total, page_size }) => {
          const last = Math.ceil(total / page_size);
          return (
            <>
              <p role="status">
                {t(total === 1 ? "tenants.countOne" : "tenants.count", { total })}
              </p>
              {items.length > 0 ? (
                <Table
                  caption={t("tenants.title")}
                  columns={COLUMNS}
                  rows={items}
                  rowKey={(row) => row.tenant_id}
                  empty=""
                />
              ) : (
                <NothingHere total={total} filtered={filtered} first={pageAddress(filters)} />
              )}
              {items.length > 0 && last > 1 && (
                <nav className="pages" aria-label={t("tenants.pages")}>
                  {page > 1 && (
                    <Link href={pageAddress(filters, page - 1)}>{t("tenants.previous")}</Link>
                  )}
                  <span>{t("tenants.page", { page, last })}</span>
                  {page < last && (
                    <Link href={pageAddress(filters, page + 1)}>{t("tenants.next")}</Link>
                  )}
                </nav>
              )}
            </>
          );
        }}
      </Loaded>
    </>
  );
}
