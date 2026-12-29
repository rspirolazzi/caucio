import { deleteItemAsync, getItemAsync, setItemAsync } from "expo-secure-store";

const TENANT = "tenant";
const session = (tenant: string) => `session.${tenant}`;

// The only things that stay in the device. The system encrypts them.
export const loadTenant = () => getItemAsync(TENANT);
export const saveTenant = (tenant: string) => setItemAsync(TENANT, tenant);

export const loadToken = (tenant: string) => getItemAsync(session(tenant));
export const saveToken = (tenant: string, token: string) => setItemAsync(session(tenant), token);

/** Unless there is already another: an old answer can arrive after a new login. */
export async function deleteToken(tenant: string, token: string): Promise<void> {
  if ((await loadToken(tenant)) === token) await deleteItemAsync(session(tenant));
}
