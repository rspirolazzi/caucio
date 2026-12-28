"use client";

import { type FormEvent, useState } from "react";
import { Button } from "@/components/button";
import { Dialog } from "@/components/dialog";
import { Field } from "@/components/field";
import { ErrorNotice } from "@/components/notice";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import { AdminOnly } from "@/lib/session";
import { isProvisioned } from "@/lib/tenants";
import { useTenant } from "./tenant-frame";

function RenameDialog({ onClose }: { onClose: () => void }) {
  const { tenant, mutate } = useTenant();
  // What the person is seeing. The page refreshes behind the dialog.
  const [seen, setSeen] = useState(tenant.name);
  const [name, setName] = useState(tenant.name);
  const [missing, setMissing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const wanted = name.trim();
    setMissing(!wanted);
    setError(null);
    if (!wanted) return;
    setBusy(true);
    try {
      const saved = await request("patch", "/admin/tenants/{tenant_id}", {
        path: { tenant_id: tenant.tenant_id },
        body: { name: wanted, expected_name: seen },
      });
      void mutate((current) => current && { ...current, name: saved.name });
      onClose();
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      if (failure.code === "STALE_DATA") {
        // It is not sent again by itself: the person decides with the current name in sight.
        const current = await mutate().catch(() => undefined);
        if (current) setSeen(current.name);
      }
      setError(failure);
      setBusy(false);
    }
  }

  return (
    <Dialog title={t("rename.title")} onClose={busy ? undefined : onClose}>
      <form onSubmit={submit} noValidate>
        {error && <ErrorNotice title={t("rename.failed")} error={error} />}
        <p>
          {t("rename.current")} <strong>{seen}</strong>
        </p>
        <Field
          label={t("rename.name")}
          hint={t("rename.hint")}
          error={missing ? t("newTenant.nameMissing") : undefined}
        >
          {(control) => (
            <input
              {...control}
              value={name}
              maxLength={255}
              autoComplete="off"
              onChange={(event) => setName(event.target.value)}
            />
          )}
        </Field>
        <div className="dialog__actions">
          <Button variant="secondary" onClick={() => !busy && onClose()}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" busy={busy}>
            {t("rename.submit")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** The identifier and the country do not change after the provisioning. */
export function Rename() {
  const { tenant } = useTenant();
  const [open, setOpen] = useState(false);
  if (!isProvisioned(tenant.status)) return null;
  return (
    <AdminOnly>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        {t("rename.open")}
      </Button>
      {open && <RenameDialog onClose={() => setOpen(false)} />}
    </AdminOnly>
  );
}
