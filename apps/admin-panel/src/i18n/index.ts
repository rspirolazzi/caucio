import messages from "./es-AR.json";

export type MessageKey = keyof typeof messages;

export function t(key: MessageKey, values: Record<string, string | number> = {}): string {
  return messages[key].replace(/\{(\w+)\}/g, (_, name: string) => String(values[name] ?? ""));
}

export function hasMessage(key: string): key is MessageKey {
  return Object.hasOwn(messages, key);
}
