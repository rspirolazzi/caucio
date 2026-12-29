import { t } from "@/i18n";
import type { components } from "./api/schema";
import { formatDate } from "./format";

export type User = components["schemas"]["User"];
export type Role = components["schemas"]["Role"];
export type Issued = components["schemas"]["UserWithPassword"];

/** From less to more. */
export const ROLES: Role[] = ["read", "write", "admin"];

export const isCurrent = ({ status }: User) => status !== "revoked";

/** Who did not enter yet does not count, as in the API. */
export const isLastAdmin = (user: User, users: User[]) =>
  user.role === "admin" &&
  !users.some(({ id, role, status }) => id !== user.id && role === "admin" && status === "active");

export function describeStatus(user: User, now = new Date()): string {
  if (user.status === "revoked") {
    return t("users.revoked", { date: formatDate(user.revoked_at ?? user.created_at) });
  }
  if (user.status === "active") return t("users.active");
  const expires = user.password_expires_at;
  if (!expires) return t("users.pending");
  return new Date(expires) > now
    ? t("users.pendingUntil", { date: formatDate(expires, { full: true }) })
    : t("users.expired");
}
