import type { MessageKey } from "@/i18n";
import type { Me } from "@/lib/me";

export type Section = {
  path: string;
  label: MessageKey;
  /** Without it, everybody sees it. */
  role?: Me["role"];
  /** In a narrow screen it goes inside of "Más", because the bar has room for four. */
  more?: true;
};

/** Each story adds its screens. */
export const SECTIONS: Section[] = [
  { path: "orders", label: "orders.title" },
  { path: "customers", label: "customers.title" },
  { path: "notices", label: "notices.title", role: "write" },
  { path: "settings/users", label: "users.title", role: "admin", more: true },
  { path: "settings/channels", label: "channels.title", role: "admin", more: true },
  { path: "settings/states", label: "states.title", role: "admin", more: true },
  { path: "account", label: "account.title", more: true },
];
export const MORE: Section = { path: "more", label: "more.title" };

const ROLES = ["read", "write", "admin"];

/** Hiding a screen is only a help: the API checks the role by itself. */
export const canSee = (me: Me, role: Me["role"] = "read") =>
  ROLES.indexOf(me.role) >= ROLES.indexOf(role);

/** `address` can have filters. What is not a section has no role to check. */
export function canOpen(me: Me, tenant: string, address: string): boolean {
  const [path] = address.split("?");
  const section = SECTIONS.find((one) => path === `/${tenant}/${one.path}`);
  return !section || canSee(me, section.role);
}

export const sectionsOf = (me: Me) => SECTIONS.filter(({ role }) => canSee(me, role));
