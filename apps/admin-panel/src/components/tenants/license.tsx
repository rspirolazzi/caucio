"use client";

import { Button } from "@/components/button";
import type { Tone } from "@/components/icon";
import { Notice } from "@/components/notice";
import { Details, Loaded, Section } from "@/components/section";
import { Status } from "@/components/status";
import { t } from "@/i18n";
import type { components } from "@/lib/api/schema";
import { useResource } from "@/lib/api/use-resource";
import { useTenant } from "./tenant-frame";

export type LicenseData = components["schemas"]["TenantLicenseView"];

const TONES: Record<LicenseData["license"]["status"], Tone> = {
  active: "ok",
  suspended: "warning",
  revoked: "danger",
  expired: "danger",
  canceled: "danger",
  other: "warning",
  missing: "danger",
  unavailable: "neutral",
};

function Operation({ operation }: { operation: NonNullable<LicenseData["current_operation"]> }) {
  return operation.status === "incomplete" ? (
    <Notice tone="warning" title={t(`license.incomplete.${operation.action}`)} />
  ) : (
    <Notice tone="progress" title={t(`license.running.${operation.action}`)} />
  );
}

export function useLicense() {
  const { tenant } = useTenant();
  return useResource(
    "/admin/tenants/{tenant_id}/license",
    { path: { tenant_id: tenant.tenant_id } },
    {
      inProgress: ({ current_operation: operation }) =>
        operation?.status === "queued" || operation?.status === "running",
    },
  );
}

type LicenseStateProps = { license: LicenseData; resource: ReturnType<typeof useLicense> };

export function LicenseState({ license: { license, ...data }, resource }: LicenseStateProps) {
  const unavailable = license.status === "unavailable";
  return (
    <>
      {unavailable && (
        <Notice tone="warning" title={t("license.unavailable")}>
          <p>{t("license.unavailableText")}</p>
          <Button
            variant="secondary"
            busy={resource.isValidating}
            onClick={() => void resource.mutate()}
          >
            {t("common.retry")}
          </Button>
        </Notice>
      )}
      {(data.mismatches?.length ?? 0) > 0 && (
        <Notice tone="warning" title={t("license.mismatch")}>
          <ul>
            {data.mismatches.map((item) => (
              <li key={item}>
                {t(`license.mismatch.${item}`, {
                  platform: data.plan_code,
                  keygate: license.plan_code ?? t("common.unknown"),
                })}
              </li>
            ))}
          </ul>
        </Notice>
      )}
      <Details
        items={[
          [t("tenants.plan"), data.plan_code],
          [
            t("license.usage"),
            data.max_sources == null
              ? t("license.usageUnknown", { used: data.enabled_sources })
              : t(unavailable ? "license.usageLastKnown" : "license.usageOf", {
                  used: data.enabled_sources,
                  limit: data.max_sources,
                }),
          ],
          [
            t("license.status"),
            <Status
              key="status"
              tone={TONES[license.status]}
              label={t(`licenseStatus.${license.status}`)}
            />,
          ],
        ]}
      />
    </>
  );
}

/** In the summary. The page of the license has the steps and what can be done. */
export function License() {
  const resource = useLicense();
  return (
    <Section title={t("license.title")}>
      <Loaded resource={resource} failed={t("license.failed")}>
        {(data) => (
          <>
            {data.current_operation && <Operation operation={data.current_operation} />}
            <LicenseState license={data} resource={resource} />
          </>
        )}
      </Loaded>
    </Section>
  );
}
