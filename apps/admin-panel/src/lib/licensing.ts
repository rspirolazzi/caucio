import { hasMessage, t } from "@/i18n";
import type { components } from "./api/schema";
import { stepName } from "./provisioning";

export type LicenseOperation = components["schemas"]["LicenseOperationView"];
export type AuditEntry = components["schemas"]["LicenseAuditEntry"];
type Step = LicenseOperation["steps"][number]["step_key"];
type Action = LicenseOperation["action"];

/** Each step does the opposite when the tenant is reactivated. */
export function licenseStepName(action: Action, step: Step): string {
  const key = `licenseStep.${action}.${step}`;
  return hasMessage(key) ? t(key) : stepName(step);
}

/** The schema of the API does not describe them. */
type Details = {
  from_plan?: string;
  to_plan?: string;
  failed_steps?: Step[];
  error_code?: string;
  excess_sources?: number;
};

/** What the history says besides the reason, in the words of the panel. */
export function auditDetails({ action, details }: AuditEntry): string[] {
  const { from_plan, to_plan, failed_steps, error_code, excess_sources } = details as Details;
  const texts: string[] = [];
  if (from_plan && to_plan) texts.push(t("audit.planChange", { from: from_plan, to: to_plan }));
  else if (to_plan) texts.push(t("audit.plan", { plan: to_plan }));
  if (failed_steps?.length) {
    const steps = failed_steps.map((step) =>
      action === "suspend" || action === "reactivate"
        ? licenseStepName(action, step)
        : stepName(step),
    );
    texts.push(t("audit.failedSteps", { steps: steps.join(", ") }));
  }
  if (excess_sources) texts.push(t("audit.excess", { excess: excess_sources }));
  if (error_code) texts.push(t("audit.code", { code: error_code }));
  return texts;
}
