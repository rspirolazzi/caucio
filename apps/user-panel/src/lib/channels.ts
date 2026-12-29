import { hasMessage, type MessageKey, t } from "@/i18n";
import type { components } from "./api/schema";

type Schemas = components["schemas"];
export type Channel = Schemas["Channel"];
export type Delivery = Schemas["BuyerDelivery"];
export type DeliveryStatus = Schemas["DeliveryStatus"];
export type Credentials = Schemas["Credentials"];
export type TestResult = Schemas["TestResult"];
export type ChannelCode = "email" | "sms" | "telegram";

export const senderChannel = (code: Channel["channel"] | Delivery["channel"]) =>
  t(`channels.${code}`);

type FieldOf = {
  name: string;
  label: MessageKey;
  hint?: MessageKey;
  /** Never shown, not even while it is written. */
  secret?: true;
  keyboard?: "email" | "numeric" | "tel";
  max: number;
  initial?: string;
  wrong: MessageKey;
  valid: (value: string) => boolean;
};

const filled = (value: string) => value !== "";
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PHONE = /^\+[1-9]\d{6,14}$/;
/** People write a number with spaces, dashes and parentheses. */
const plainPhone = (value: string) => value.replace(/[\s().-]/g, "");

const required = { wrong: "channels.required", valid: filled } as const;
const SECRET = { secret: true, max: 4096, ...required } as const;

/** What each provider asks for, in the order in which it is written. */
export const FIELDS: Record<ChannelCode, FieldOf[]> = {
  email: [
    { name: "host", label: "smtp.host", hint: "smtp.hostHint", max: 255, wrong: "smtp.hostWrong", valid: (value) => /^[^\s/:@]+$/.test(value) },
    {
      name: "port", label: "smtp.port", hint: "smtp.portHint", keyboard: "numeric", max: 5, initial: "465",
      wrong: "smtp.portWrong", valid: (value) => /^\d+$/.test(value) && Number(value) >= 1 && Number(value) <= 65535,
    },
    { name: "username", label: "smtp.username", max: 255, ...required },
    { name: "password", label: "smtp.password", hint: "smtp.passwordHint", ...SECRET },
    { name: "from_email", label: "smtp.fromEmail", keyboard: "email", max: 255, wrong: "users.emailWrong", valid: (value) => EMAIL.test(value) },
    { name: "from_name", label: "smtp.fromName", max: 128, ...required },
  ],
  sms: [
    { name: "account_sid", label: "twilio.sid", hint: "twilio.sidHint", max: 64, ...required },
    { name: "auth_token", label: "twilio.token", ...SECRET },
    { name: "from_number", label: "twilio.number", hint: "channels.phoneHint", keyboard: "tel", max: 30, wrong: "channels.phoneWrong", valid: (value) => PHONE.test(plainPhone(value)) },
  ],
  telegram: [{ name: "bot_token", label: "telegram.token", hint: "telegram.tokenHint", ...SECRET }],
};

export type Values = Record<string, string>;

export const initialValues = (channel: ChannelCode): Values =>
  Object.fromEntries(FIELDS[channel].map(({ name, initial = "" }) => [name, initial]));

const clean = ({ secret }: FieldOf, value = "") => (secret ? value : value.trim());

/** The text next to each wrong field. */
export function findWrong(channel: ChannelCode, values: Values): Values {
  const wrong = FIELDS[channel].filter((field) => !field.valid(clean(field, values[field.name])));
  return Object.fromEntries(wrong.map((field) => [field.name, t(field.wrong)]));
}

/** Only for values without anything wrong. */
export function toCredentials(channel: ChannelCode, values: Values): Credentials {
  const read = Object.fromEntries(
    FIELDS[channel].map((field) => [field.name, clean(field, values[field.name])]),
  ) as Values;
  if (channel === "email") {
    const port = Number(read.port);
    // 465 is encrypted from the start. The others begin without it and ask for it.
    return { ...read, port, secure: port === 465 } as Credentials;
  }
  if (channel === "sms") return { ...read, from_number: plainPhone(read.from_number ?? "") } as Credentials;
  return read as Credentials;
}

export function isDestination(channel: ChannelCode, value: string): boolean {
  const text = value.trim();
  if (channel === "email") return EMAIL.test(text);
  if (channel === "sms") return PHONE.test(plainPhone(text));
  return /^(-?\d{1,20}|@\w{4,31})$/.test(text);
}

/** Null when there is nothing to explain. */
export function reasonText(reason: string | null | undefined): string | null {
  if (!reason) return null;
  const key = `deliveryReason.${reason}`;
  return hasMessage(key) ? t(key) : t("deliveryReason.other");
}

/** What a person looks for, and not each internal state. */
export const DELIVERY_FILTERS = {
  all: [],
  lost: ["failed", "expired", "unavailable", "suspended"],
  waiting: ["pending", "sent"],
  delivered: ["delivered"],
} as const satisfies Record<string, DeliveryStatus[]>;
export type DeliveryFilter = keyof typeof DELIVERY_FILTERS;
