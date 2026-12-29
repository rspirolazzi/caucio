import { Platform } from "react-native";

/** Empty in the web, which calls the server that sent the page. */
export const apiUrl = Platform.OS === "web" ? "" : (process.env.EXPO_PUBLIC_API_URL ?? "");

/** Whom a suspended merchant calls. Empty if it is not configured or cannot be read. */
export async function loadSupportContact(): Promise<string> {
  try {
    const { support_contact: contact } = await (await fetch(`${apiUrl}/config.json`)).json();
    return typeof contact === "string" ? contact : "";
  } catch {
    return "";
  }
}
