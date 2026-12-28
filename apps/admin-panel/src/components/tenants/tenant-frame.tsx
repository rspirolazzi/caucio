"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, type ReactNode, useContext } from "react";
import type { KeyedMutator } from "swr";
import { Notice } from "@/components/notice";
import { Loaded } from "@/components/section";
import { type MessageKey, t } from "@/i18n";
import { useResource } from "@/lib/api/use-resource";
import { isChanging, isProvisioned, type Tenant } from "@/lib/tenants";
import { TenantStatusLabel } from "./tenant-status";

const TenantContext = createContext<{ tenant: Tenant; mutate: KeyedMutator<Tenant> } | null>(null);

export function useTenant() {
  const value = useContext(TenantContext);
  if (!value) throw new Error("useTenant is only for the pages of a tenant");
  return value;
}

const PAGES: { path: string; label: MessageKey }[] = [
  { path: "", label: "tenant.summary" },
  { path: "/channels", label: "channels.title" },
  { path: "/ingestion", label: "ingestion.title" },
  { path: "/license", label: "license.title" },
  { path: "/users", label: "tenant.users" },
  { path: "/order-states", label: "tenant.orderStates" },
];

function Tabs({ id }: { id: string }) {
  const pathname = usePathname();
  return (
    <nav aria-label={t("tenant.sections")}>
      <ul className="tabs">
        {PAGES.map(({ path, label }) => {
          const href = `/tenants/${id}${path}`;
          return (
            <li key={path}>
              <Link href={href} aria-current={pathname === href ? "page" : undefined}>
                {t(label)}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** Around the pages of a tenant: which one it is and its status, always in sight. */
export function TenantFrame({ id, children }: { id: string; children: ReactNode }) {
  const resource = useResource(
    "/admin/tenants/{tenant_id}",
    { path: { tenant_id: id } },
    { inProgress: (tenant) => isChanging(tenant.status) },
  );
  const back = (
    <p>
      <Link href="/tenants">{t("tenant.back")}</Link>
    </p>
  );
  // 422: the address has something that is not an identifier.
  if (!resource.data && (resource.error?.status === 404 || resource.error?.status === 422)) {
    return (
      <>
        <h1>{t("tenant.missing")}</h1>
        <p>{t("error.TENANT_NOT_FOUND")}</p>
        {back}
      </>
    );
  }
  return (
    <>
      {back}
      <Loaded resource={resource} failed={t("tenant.failed")}>
        {(tenant) => (
          <TenantContext value={{ tenant, mutate: resource.mutate }}>
            <div className="tenant-head">
              <h1>{tenant.name}</h1>
              <TenantStatusLabel status={tenant.status} />
            </div>
            <Tabs id={id} />
            {children}
          </TenantContext>
        )}
      </Loaded>
    </>
  );
}

/** For what only exists in the instance of the tenant. */
export function AfterProvisioning({ children }: { children: ReactNode }) {
  const { tenant } = useTenant();
  if (isProvisioned(tenant.status)) return children;
  return (
    <Notice tone="neutral" title={t("tenant.notReady")}>
      <p>{t("tenant.notReadyText")}</p>
    </Notice>
  );
}
