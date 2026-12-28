"use client";

import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { t } from "@/i18n";
import { useResource } from "@/lib/api/use-resource";

export const usePlans = () => useResource("/admin/plans", {});

type PlanFieldProps = {
  plans: ReturnType<typeof usePlans>;
  label: string;
  value: string;
  error?: string;
  onChange: (plan: string) => void;
};

export function PlanField({ plans, label, value, error, onChange }: PlanFieldProps) {
  return (
    <>
      {plans.error && !plans.data && (
        <ErrorNotice
          title={t("newTenant.plansFailed")}
          error={plans.error}
          busy={plans.isValidating}
          onRetry={() => void plans.mutate()}
        />
      )}
      <Field label={label} error={error}>
        {(control) => (
          <select
            {...control}
            name="plan_code"
            value={value}
            onChange={(event) => onChange(event.target.value)}
          >
            <option value="">{t("newTenant.choose")}</option>
            {plans.data?.items.map(({ code, max_sources: max }) => (
              // The API rejects a plan without a limit.
              <option key={code} value={code} disabled={max == null}>
                {max == null
                  ? t("newTenant.planWithoutLimit", { plan: code })
                  : t(max === 1 ? "newTenant.planLimitOne" : "newTenant.planLimit", {
                      plan: code,
                      limit: max,
                    })}
              </option>
            ))}
          </select>
        )}
      </Field>
    </>
  );
}
