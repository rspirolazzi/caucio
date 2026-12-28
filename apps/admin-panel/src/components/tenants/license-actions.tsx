"use client";

import { useId, useState } from "react";
import { ActionForm } from "@/components/action-form";
import { Button } from "@/components/button";
import { Field } from "@/components/field";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { AdminOnly } from "@/lib/session";
import { isChanging, isProvisioned } from "@/lib/tenants";
import type { LicenseData } from "./license";
import { PlanField, usePlans } from "./plan-field";
import { useTenant } from "./tenant-frame";

const MIN_REASON = 3;
const MAX_REASON = 500;

/** The page shows several spaces as one, so that is what the person copies. */
const sameName = (one: string, other: string) =>
  one.trim().replace(/\s+/g, " ") === other.trim().replace(/\s+/g, " ");

type ActionProps = {
  license: LicenseData;
  /** Reads everything of the page again. */
  refresh: () => Promise<unknown>;
  /** Shows the progress of an operation, also if it ends before the page reads it. */
  follow: (operationId: string) => void;
  onClose: () => void;
};

type ReasonProps = { label: string; hint: string; value: string; error?: string };

function Reason({ onChange, ...field }: ReasonProps & { onChange: (value: string) => void }) {
  return (
    <Field label={field.label} hint={field.hint} error={field.error}>
      {(control) => (
        <textarea
          {...control}
          rows={3}
          maxLength={MAX_REASON}
          value={field.value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </Field>
  );
}

function SuspendDialog({ refresh, follow, onClose }: ActionProps) {
  const { tenant } = useTenant();
  const [reason, setReason] = useState("");
  const [name, setName] = useState("");
  const [checked, setChecked] = useState(false);
  const problems = {
    reason: reason.trim().length < MIN_REASON ? t("suspend.reasonMissing") : undefined,
    name: sameName(name, tenant.name) ? undefined : t("suspend.nameDifferent"),
  };
  return (
    <ActionForm
      title={t("suspend.title", { tenant: tenant.name })}
      failed={t("suspend.failed")}
      submit={t("suspend.submit")}
      danger
      check={() => {
        setChecked(true);
        return !problems.reason && !problems.name;
      }}
      send={async () => {
        const answer = await request("post", "/admin/tenants/{tenant_id}/suspend", {
          path: { tenant_id: tenant.tenant_id },
          body: { reason: reason.trim() },
        });
        if ("operation_id" in answer) follow(answer.operation_id);
        await refresh();
      }}
      onFailed={refresh}
      onClose={onClose}
    >
      <p>{t("suspend.consequences")}</p>
      <ul>
        <li>{t("suspend.orders")}</li>
        <li>{t("suspend.access")}</li>
        <li>{t("suspend.notices")}</li>
      </ul>
      <p>{t("suspend.kept")}</p>
      <Reason
        label={t("suspend.reason")}
        hint={t("suspend.reasonHint")}
        value={reason}
        error={checked ? problems.reason : undefined}
        onChange={setReason}
      />
      <Field
        label={t("suspend.name", { tenant: tenant.name })}
        error={checked ? problems.name : undefined}
      >
        {(control) => (
          <input
            {...control}
            value={name}
            autoComplete="off"
            onChange={(event) => setName(event.target.value)}
          />
        )}
      </Field>
    </ActionForm>
  );
}

function ReactivateDialog({ refresh, follow, onClose }: ActionProps) {
  const { tenant } = useTenant();
  const [reason, setReason] = useState("");
  const [checked, setChecked] = useState(false);
  const written = reason.trim();
  const tooShort = written !== "" && written.length < MIN_REASON;
  return (
    <ActionForm
      title={t("reactivate.title", { tenant: tenant.name })}
      failed={t("reactivate.failed")}
      submit={t("reactivate.submit")}
      check={() => {
        setChecked(true);
        return !tooShort;
      }}
      send={async () => {
        const answer = await request("post", "/admin/tenants/{tenant_id}/reactivate", {
          path: { tenant_id: tenant.tenant_id },
          body: { reason: written || null },
        });
        if ("operation_id" in answer) follow(answer.operation_id);
        await refresh();
      }}
      onFailed={refresh}
      onClose={onClose}
    >
      <p>{t("reactivate.consequences")}</p>
      <p>{t("reactivate.lost")}</p>
      <Reason
        label={t("reactivate.reason")}
        hint={t("suspend.reasonHint")}
        value={reason}
        error={checked && tooShort ? t("suspend.reasonMissing") : undefined}
        onChange={setReason}
      />
    </ActionForm>
  );
}

function PlanDialog({ license, refresh, onClose }: ActionProps) {
  const { tenant } = useTenant();
  const plans = usePlans();
  // What the person is seeing. The page refreshes behind the dialog.
  const [seen, setSeen] = useState(license.plan_code);
  const [stale, setStale] = useState(false);
  if (stale) {
    setStale(false);
    setSeen(license.plan_code);
  }
  const [plan, setPlan] = useState("");
  const [checked, setChecked] = useState(false);
  const used = license.enabled_sources;
  const limit = plans.data?.items.find((item) => item.code === plan)?.max_sources;

  let problem: string | undefined;
  if (!plan) {
    problem = checked ? t("newTenant.planMissing") : undefined;
  } else if (plan === seen) {
    // With another one in Keygate, sending the current one corrects it.
    if (!license.mismatches.includes("license_plan")) problem = t("plan.same");
  } else if (limit != null && used > limit) {
    const excess = used - limit;
    problem = t(excess === 1 ? "plan.exceededOne" : "plan.exceeded", { plan, limit, used, excess });
  }

  return (
    <ActionForm
      title={t("plan.title", { tenant: tenant.name })}
      failed={t("plan.failed")}
      submit={t("plan.submit")}
      check={() => {
        setChecked(true);
        return plan !== "" && !problem;
      }}
      send={async () => {
        await request("put", "/admin/tenants/{tenant_id}/plan", {
          path: { tenant_id: tenant.tenant_id },
          body: { plan_code: plan, expected_plan_code: seen },
        });
        await refresh();
      }}
      onFailed={async (error) => {
        // With the channels and the limits of now, the dialog says how many there are to disable.
        await Promise.all([refresh(), plans.mutate()]);
        if (error.code === "STALE_DATA") setStale(true);
      }}
      onClose={onClose}
    >
      <p>
        {t("plan.current")} <strong>{seen}</strong>
      </p>
      <p>{t(used === 1 ? "plan.usedOne" : "plan.used", { used })}</p>
      <PlanField
        plans={plans}
        label={t("plan.new")}
        value={plan}
        error={problem}
        onChange={setPlan}
      />
      <p>{t("plan.consequences")}</p>
    </ActionForm>
  );
}

const DIALOGS = { suspend: SuspendDialog, reactivate: ReactivateDialog, plan: PlanDialog };

/** One button suspends or reactivates, so the focus is not lost when the operation ends. */
export function LicenseActions({ license, refresh, follow }: Omit<ActionProps, "onClose">) {
  const { tenant } = useTenant();
  const [open, setOpen] = useState<keyof typeof DIALOGS | null>(null);
  const waitId = useId();
  if (!isProvisioned(tenant.status)) {
    return (
      <AdminOnly>
        <p>{t("license.afterProvisioning")}</p>
      </AdminOnly>
    );
  }
  const waiting = isChanging(tenant.status);
  const change =
    tenant.status === "active" || tenant.status === "suspending" ? "suspend" : "reactivate";
  // The operation that was asked for has started, maybe by somebody else.
  const allowed = !waiting && (open === "plan" || open === change);
  // If it was only hidden, it would come back when the operation ends.
  if (open && !allowed) setOpen(null);
  const Shown = open && allowed ? DIALOGS[open] : null;
  const button = (action: keyof typeof DIALOGS) => ({
    // It says why it does nothing, and keeps the focus.
    "aria-disabled": waiting || undefined,
    "aria-describedby": waiting ? waitId : undefined,
    onClick: () => {
      if (!waiting) setOpen(action);
    },
  });
  return (
    <AdminOnly>
      {waiting && <p id={waitId}>{t("license.wait")}</p>}
      <div className="actions">
        <Button variant="secondary" {...button("plan")}>
          {t("plan.open")}
        </Button>
        <Button variant={change === "suspend" ? "danger" : "primary"} {...button(change)}>
          {t(change === "suspend" ? "suspend.open" : "reactivate.open")}
        </Button>
      </div>
      {Shown && (
        <Shown
          license={license}
          refresh={refresh}
          follow={follow}
          onClose={() => setOpen(null)}
        />
      )}
    </AdminOnly>
  );
}
