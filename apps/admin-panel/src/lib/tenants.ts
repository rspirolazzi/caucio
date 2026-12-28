import type { components } from "./api/schema";

export type TenantStatus = components["schemas"]["TenantStatus"];
export type Tenant = components["schemas"]["TenantDetail"];

export const COUNTRIES = ["AR", "CL", "PE", "BO"] as const;
export const TENANT_STATUSES = [
  "active",
  "provisioning",
  "provisioning_failed",
  "suspending",
  "suspended",
  "reactivating",
] as const satisfies readonly TenantStatus[];

/** Something is working on the tenant, and its status changes by itself. */
export const isChanging = (status: TenantStatus) =>
  status === "provisioning" || status === "suspending" || status === "reactivating";

/** Before that, the tenant has no instance to ask. */
export const isProvisioned = (status: TenantStatus) =>
  status !== "provisioning" && status !== "provisioning_failed";

export const CHANNELS = [
  "pedidosya",
  "rappi",
  "mercado_libre",
  "glovo",
  "uber_eats",
  "cabify",
] as const satisfies readonly components["schemas"]["Channel"][];
