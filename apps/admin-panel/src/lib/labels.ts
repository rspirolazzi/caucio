import { hasMessage, t } from "@/i18n";

/** Name of a value of the API. A value that is newer than this page is shown as it is. */
export function labelOf(group: string, value: string): string {
  const key = `${group}.${value}`;
  return hasMessage(key) ? t(key) : value;
}
