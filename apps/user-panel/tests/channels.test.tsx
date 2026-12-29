import { readFileSync } from "node:fs";
import path from "node:path";
import messages from "@/i18n/es-AR.json";
import { FIELDS, findWrong, initialValues, isDestination, reasonText, toCredentials } from "@/lib/channels";

const SMTP = {
  host: " smtp.x.test ", port: "587", username: "ana", password: " with spaces ",
  from_email: "ana@x.test", from_name: "Pizzería Demo",
};

it("writes the credentials as the contract asks", () => {
  expect(findWrong("email", SMTP)).toEqual({});
  // A password can start with a space.
  expect(toCredentials("email", SMTP)).toEqual({ ...SMTP, host: "smtp.x.test", port: 587, secure: false });
  expect(toCredentials("email", { ...SMTP, port: "465" })).toMatchObject({ port: 465, secure: true });
  const twilio = { account_sid: "AC1", auth_token: "t", from_number: "+54 9 (11) 5555-0000" };
  expect(findWrong("sms", twilio)).toEqual({});
  expect(toCredentials("sms", twilio)).toEqual({ ...twilio, from_number: "+5491155550000" });
  expect(toCredentials("telegram", { bot_token: "1:a" })).toEqual({ bot_token: "1:a" });
});

it("tells every field that is wrong", () => {
  for (const channel of ["email", "sms", "telegram"] as const) {
    const expected = FIELDS[channel].filter(({ initial }) => !initial).map(({ name }) => name);
    expect(Object.keys(findWrong(channel, initialValues(channel)))).toEqual(expected);
  }
  for (const port of ["0", "65536", "46.5", "x"]) expect(findWrong("email", { ...SMTP, port })).toHaveProperty("port");
  for (const host of ["https://x.test", "a b", "ana@x.test"]) {
    expect(findWrong("email", { ...SMTP, host })).toHaveProperty("host");
  }
});

it("knows a destination of each channel", () => {
  expect(["ana@x.test", "ana@x", "ana"].map((value) => isDestination("email", value))).toEqual([true, false, false]);
  expect(["+54 9 11 5555-0000", "1155550000"].map((value) => isDestination("sms", value))).toEqual([true, false]);
  expect(["-100123", "@my_channel", "Ana"].map((value) => isDestination("telegram", value))).toEqual([true, true, false]);
});

it("has a text for every reason of the contract", () => {
  const contract = path.join("..", "..", "specs", "004-order-notifications", "contracts", "notification-rules.md");
  const section = readFileSync(contract, "utf-8").split("## Códigos de motivo")[1]?.split("\n## ")[0] ?? "";
  const codes = [...section.matchAll(/`([A-Z_]+)`/g)].map((match) => match[1]);
  expect(codes.length).toBeGreaterThan(10);
  expect(codes.filter((code) => !(`deliveryReason.${code}` in messages))).toEqual([]);
  expect(reasonText("SOMETHING_NEW")).toBe(messages["deliveryReason.other"]);
  expect(reasonText(null)).toBeNull();
});
