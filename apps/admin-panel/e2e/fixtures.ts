import { execFileSync } from "node:child_process";
import { createHmac, randomUUID } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";
import { API_ENV, API_FOLDER, PANEL_URL, PYTHON } from "./environment";

export { expect };

export type Account = {
  id: string;
  email: string;
  password: string;
  /** Without them while the account is new. */
  secret: string | null;
  codes?: string[];
};

type Role = "admin" | "read";

export function createAccount(role: Role, state: "new" | "configured"): Account {
  const output = execFileSync(PYTHON, ["e2e.py", "account", role, state], {
    cwd: API_FOLDER,
    env: { ...process.env, ...API_ENV },
    encoding: "utf-8",
  });
  return JSON.parse(output);
}

/** What the authenticator app shows (RFC 6238). */
export function codeFor(secret: string, periods = 0): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const bits = [...secret].map((c) => alphabet.indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g)?.map((byte) => Number.parseInt(byte, 2)) ?? []);
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + periods));
  const digest = createHmac("sha1", key).update(counter).digest();
  const number = digest.readUInt32BE((digest.at(-1) ?? 0) & 15) & 0x7fffffff;
  return String(number % 1_000_000).padStart(6, "0");
}

export async function fillLogin(page: Page, account: Account, code = "") {
  await page.getByLabel("Correo").fill(account.email);
  await page.getByLabel("Contraseña").fill(account.password);
  await page.getByLabel("Código").fill(code);
  await page.getByRole("button", { name: "Ingresar" }).click();
}

export async function expectAccessible(page: Page) {
  // Next takes the title away for an instant while it changes the address.
  await expect(page).toHaveTitle(/./);
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes.map((node) => node.html)])).toEqual([]);
}

type NewTenant = {
  name: string;
  country?: string;
  plan?: string;
  channels?: string[];
  users?: { email: string; role: string }[];
};

/** Through the API, with the session of the page. Ends when the tenant is active. */
export async function createTenant(
  page: Page,
  { name, country = "AR", plan = "starter", channels = ["rappi"], users = [] }: NewTenant,
): Promise<string> {
  const response = await page.request.post("/api/admin/tenants", {
    headers: { Origin: PANEL_URL, "Idempotency-Key": randomUUID() },
    data: { name, country_code: country, plan_code: plan, channels, initial_users: users },
  });
  expect(response.status(), await response.text()).toBe(201);
  const { tenant_id: id } = await response.json();
  await expect
    .poll(async () => (await (await page.request.get(`/api/admin/tenants/${id}`)).json()).status, {
      timeout: 15_000,
    })
    .toBe("active");
  return id;
}

type Fixtures = {
  /** Fails the test if the security policy blocked anything. */
  policy: undefined;
  /** Opens the panel with the session of a new operator. */
  enter: (role?: Role) => Promise<Account>;
};

export const test = base.extend<Fixtures>({
  policy: [
    async ({ page }, use) => {
      const blocked: string[] = [];
      page.on("console", (message) => {
        if (message.text().includes("Content Security Policy")) blocked.push(message.text());
      });
      await use(undefined);
      expect(blocked).toEqual([]);
    },
    { auto: true },
  ],
  enter: async ({ page }, use) => {
    await use(async (role = "admin") => {
      const account = createAccount(role, "configured");
      await page.goto("/");
      await fillLogin(page, account, codeFor(account.secret ?? ""));
      await expect(page.getByRole("button", { name: "Cerrar sesión" })).toBeVisible();
      return account;
    });
  },
});
