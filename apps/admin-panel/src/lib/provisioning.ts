import { hasMessage, t } from "@/i18n";
import { labelOf } from "./labels";

/** `convoy_source:rappi` is a step of one channel. */
export function stepName(key: string): string {
  const [step = key, channel] = key.split(":", 2);
  return channel
    ? t("step.ofChannel", { step: labelOf("step", step), channel: labelOf("channel", channel) })
    : labelOf("step", step);
}

/** The codes start with the service that failed. */
const SERVICES: Record<string, string> = {
  KEYGATE: "Keygate",
  CONVOY: "Convoy",
  N8N: "n8n",
  MEDUSA: "Medusa",
  POSTGRES: "PostgreSQL",
  DOCKER: "Docker",
  CONTAINER: "Docker",
  SECRET: "Docker",
  TRAEFIK: "Traefik",
  NOVU: "Novu",
};

/** Why a provisioning failed and what to do. Never the text of the API, which is internal. */
export function failureText(code: string): string {
  const key = `failure.${code}`;
  if (hasMessage(key)) return t(key);
  const service = SERVICES[code.replace(/_.*/, "")];
  if (!service) return t("failure.unknown");
  return t(/_(UNAVAILABLE|UNHEALTHY)$/.test(code) ? "failure.unavailable" : "failure.rejected", { service });
}

type Attempt = { status: string; cleanup_status: string };

export const isRunning = ({ status }: Attempt) => status === "queued" || status === "running";
/** The cleanup goes on after the tenant is already marked as failed. */
export const isCleaning = ({ cleanup_status: status }: Attempt) =>
  status === "pending" || status === "running";
