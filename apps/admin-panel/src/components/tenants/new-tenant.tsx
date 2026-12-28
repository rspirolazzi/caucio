"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useId, useRef, useState } from "react";
import { Button } from "@/components/button";
import { Field } from "@/components/field";
import { ToneIcon } from "@/components/icon";
import { ErrorNotice, Notice } from "@/components/notice";
import { t } from "@/i18n";
import { request } from "@/lib/api/client";
import { ApiError } from "@/lib/api/errors";
import type { components } from "@/lib/api/schema";
import { labelOf } from "@/lib/labels";
import { useOperator } from "@/lib/session";
import { CHANNELS, COUNTRIES } from "@/lib/tenants";
import { PlanField, usePlans } from "./plan-field";

type NewTenant = components["schemas"]["TenantCreateRequest"];
type Role = components["schemas"]["PanelUserRole"];
type User = { key: number; email: string; role: Role };
type Draft = {
  name: string;
  country_code: NewTenant["country_code"] | "";
  plan_code: string;
  channels: NewTenant["channels"];
  users: User[];
};
/** By the name of the control that has it. */
type Problems = Record<string, string>;

const MAX_USERS = 3;
const ROLES: Role[] = ["admin", "write", "read"];
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function problemsOf(draft: Draft, limit: number | null | undefined): Problems {
  const problems: Problems = {};
  if (!draft.name.trim()) problems.name = t("newTenant.nameMissing");
  if (!draft.country_code) problems.country_code = t("newTenant.countryMissing");
  if (!draft.plan_code) problems.plan_code = t("newTenant.planMissing");
  if (draft.channels.length === 0) problems.channels = t("newTenant.channelsMissing");
  if (limit != null && draft.channels.length > limit) problems.channels = exceeded(draft, limit);
  const emails = draft.users.map((user) => user.email.trim().toLowerCase());
  draft.users.forEach((user, index) => {
    const email = user.email.trim().toLowerCase();
    const field = `email-${user.key}`;
    if (!EMAIL.test(email)) problems[field] = t("newTenant.emailInvalid");
    else if (emails.indexOf(email) !== index) problems[field] = t("newTenant.emailRepeated");
  });
  return problems;
}

const exceeded = (draft: Draft, limit: number) =>
  t("newTenant.channelsExceeded", { plan: draft.plan_code, limit, chosen: draft.channels.length });

/** The API knows more about what is a valid email. */
function problemsFrom(error: ApiError, users: User[]): Problems {
  const problems: Problems = {};
  for (const { field } of error.fields) {
    const user = users[Number(/^initial_users\.(\d+)\.email/.exec(field)?.[1])];
    if (user) problems[`email-${user.key}`] = t("newTenant.emailInvalid");
  }
  return problems;
}

function Form() {
  const router = useRouter();
  const plans = usePlans();
  const [draft, setDraft] = useState<Draft>({
    name: "",
    country_code: "",
    plan_code: "",
    channels: [],
    users: [],
  });
  // From the first time it is sent, each correction shows at once.
  const [checked, setChecked] = useState(false);
  const [rejected, setRejected] = useState<Problems>({});
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const addUser = useRef<HTMLButtonElement>(null);
  const channelsId = useId();
  const nextUser = useRef(0);
  // The same until it is known what happened: after a lost answer the tenant may exist already.
  const idempotencyKey = useRef<string | null>(null);

  const change = (changes: Partial<Draft>) => setDraft((current) => ({ ...current, ...changes }));
  function changeUser(key: number, changes: Partial<User>) {
    setRejected({});
    change({
      users: draft.users.map((user) => (user.key === key ? { ...user, ...changes } : user)),
    });
  }

  function goToFirst(found: Problems) {
    const first = [...(form.current?.elements ?? [])].find(
      (element) => element instanceof HTMLElement && (element.getAttribute("name") ?? "") in found,
    );
    if (first instanceof HTMLElement) first.focus();
  }

  const plan = plans.data?.items.find((item) => item.code === draft.plan_code);
  const limit = plan?.max_sources;
  const tooMany = limit != null && draft.channels.length > limit;
  const problems = { ...rejected, ...(checked && problemsOf(draft, limit)) };
  const channelsProblem = tooMany ? exceeded(draft, limit) : problems.channels;

  async function submit(event: FormEvent) {
    event.preventDefault();
    const { country_code } = draft;
    const found = problemsOf(draft, limit);
    setChecked(true);
    goToFirst(found);
    setError(null);
    if (country_code === "" || Object.keys(found).length > 0) return;
    setBusy(true);
    idempotencyKey.current ??= crypto.randomUUID();
    try {
      const tenant = await request("post", "/admin/tenants", {
        headers: { "Idempotency-Key": idempotencyKey.current },
        body: {
          name: draft.name.trim(),
          country_code,
          plan_code: draft.plan_code,
          channels: draft.channels,
          initial_users: draft.users.map(({ email, role }) => ({ email: email.trim(), role })),
        },
      });
      router.push(`/tenants/${tenant.tenant_id}`);
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      // The one before did arrive, so the next one is another tenant.
      if (failure.code === "IDEMPOTENCY_KEY_REUSED") idempotencyKey.current = null;
      setError(failure);
      const found = problemsFrom(failure, draft.users);
      setRejected(found);
      goToFirst(found);
      setBusy(false);
    }
  }

  return (
    <form ref={form} className="form" onSubmit={submit} noValidate>
      <Field label={t("newTenant.name")} hint={t("newTenant.nameHint")} error={problems.name}>
        {(control) => (
          <input
            {...control}
            name="name"
            value={draft.name}
            maxLength={255}
            autoComplete="off"
            onChange={(event) => change({ name: event.target.value })}
          />
        )}
      </Field>
      <Field
        label={t("tenants.country")}
        hint={t("newTenant.countryHint")}
        error={problems.country_code}
      >
        {(control) => (
          <select
            {...control}
            name="country_code"
            value={draft.country_code}
            onChange={(event) => change({ country_code: event.target.value as Draft["country_code"] })}
          >
            <option value="">{t("newTenant.choose")}</option>
            {COUNTRIES.map((code) => (
              <option key={code} value={code}>
                {t(`country.${code}`)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <PlanField
        plans={plans}
        label={t("tenants.plan")}
        value={draft.plan_code}
        error={problems.plan_code}
        onChange={(plan_code) => change({ plan_code })}
      />
      <fieldset
        className="group"
        aria-describedby={channelsProblem ? `${channelsId}-error` : undefined}
      >
        <legend>{t("channels.title")}</legend>
        <div className="choices">
          {CHANNELS.map((channel) => (
            <label key={channel} className="choice">
              <input
                type="checkbox"
                name="channels"
                checked={draft.channels.includes(channel)}
                onChange={(event) =>
                  change({
                    channels: event.target.checked
                      ? [...draft.channels, channel]
                      : draft.channels.filter((other) => other !== channel),
                  })
                }
              />
              {labelOf("channel", channel)}
            </label>
          ))}
        </div>
        <div aria-live="polite">
          {channelsProblem && (
            <span className="field__error" id={`${channelsId}-error`}>
              <ToneIcon tone="danger" />
              {channelsProblem}
            </span>
          )}
        </div>
      </fieldset>
      <fieldset className="group">
        <legend>{t("newTenant.users")}</legend>
        <p className="field__hint">{t("newTenant.usersHint", { limit: MAX_USERS })}</p>
        {draft.users.map((user, index) => (
          <div key={user.key} className="user-row">
            <Field
              label={t("newTenant.email", { number: index + 1 })}
              error={problems[`email-${user.key}`]}
            >
              {(control) => (
                <input
                  {...control}
                  name={`email-${user.key}`}
                  type="email"
                  value={user.email}
                  maxLength={255}
                  autoComplete="off"
                  // Only of a row that the person has just added.
                  autoFocus
                  onChange={(event) => changeUser(user.key, { email: event.target.value })}
                />
              )}
            </Field>
            <Field label={t("newTenant.role", { number: index + 1 })}>
              {(control) => (
                <select
                  {...control}
                  value={user.role}
                  onChange={(event) => changeUser(user.key, { role: event.target.value as Role })}
                >
                  {ROLES.map((role) => (
                    <option key={role} value={role}>
                      {t(`userRole.${role}`)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Button
              variant="secondary"
              onClick={() => {
                change({ users: draft.users.filter((other) => other !== user) });
                addUser.current?.focus();
              }}
            >
              {t("newTenant.removeUser", { number: index + 1 })}
            </Button>
          </div>
        ))}
        <Button
          ref={addUser}
          variant="secondary"
          // It keeps the focus, which `disabled` would lose.
          aria-disabled={draft.users.length >= MAX_USERS || undefined}
          onClick={() => {
            if (draft.users.length >= MAX_USERS) return;
            nextUser.current += 1;
            change({
              users: [...draft.users, { key: nextUser.current, email: "", role: "admin" }],
            });
          }}
        >
          {t("newTenant.addUser")}
        </Button>
      </fieldset>
      {error && <ErrorNotice title={t("newTenant.failed")} error={error} />}
      <Button type="submit" busy={busy}>
        {t("newTenant.submit")}
      </Button>
    </form>
  );
}

export function NewTenantScreen() {
  const operator = useOperator();
  return (
    <>
      <p>
        <Link href="/tenants">{t("tenant.back")}</Link>
      </p>
      <h1>{t("newTenant.title")}</h1>
      {operator.role === "admin" ? (
        <Form />
      ) : (
        <Notice tone="neutral" title={t("error.FORBIDDEN")} />
      )}
    </>
  );
}
