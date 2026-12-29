import { describeStatus, isLastAdmin, type User } from "@/lib/team";

const user = (id: string, changes: Partial<User> = {}): User => ({
  id, email: `${id}@x.test`, role: "admin", status: "active", password_expires_at: null,
  created_at: "2026-05-10T12:00:00.000Z", revoked_at: null, ...changes,
});

it("only counts the administrators who already entered", () => {
  const boss = user("a");
  expect(isLastAdmin(boss, [boss])).toBe(true);
  expect(isLastAdmin(boss, [boss, user("b", { status: "pending" }), user("c", { status: "revoked" })])).toBe(true);
  expect(isLastAdmin(boss, [boss, user("b", { role: "write" })])).toBe(true);
  expect(isLastAdmin(boss, [boss, user("b")])).toBe(false);
  expect(isLastAdmin(user("b", { role: "read" }), [boss])).toBe(false);
});

it("says what each account needs", () => {
  const now = new Date("2026-05-10T12:00:00Z");
  const pending = (password_expires_at: string | null) =>
    describeStatus(user("a", { status: "pending", password_expires_at }), now);
  expect(describeStatus(user("a"))).toBe("Activa");
  expect(pending("2026-05-17T12:00:00Z")).toMatch(/^Todavía no eligió su contraseña\. La temporal vence: 17/);
  expect(pending("2026-05-10T12:00:00Z")).toBe("Venció la contraseña temporal. Generale otra.");
  expect(pending(null)).toBe("Todavía no ingresó");
  expect(describeStatus(user("a", { status: "revoked", revoked_at: "2020-05-10T12:00:00Z" }))).toMatch(/^Sin acceso desde: 10/);
});
