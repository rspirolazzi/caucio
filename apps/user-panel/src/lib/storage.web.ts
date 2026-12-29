const TENANT = "caucio.tenant";

// A browser can forbid its use, and the application works the same without it.
export async function loadTenant(): Promise<string | null> {
  try {
    return localStorage.getItem(TENANT);
  } catch {
    return null;
  }
}

export async function saveTenant(tenant: string): Promise<void> {
  try {
    localStorage.setItem(TENANT, tenant);
  } catch {
    // It will be asked again.
  }
}

// The session is in a cookie that the code of the page cannot read.
export const loadToken = async (_tenant: string): Promise<string | null> => null;
export const saveToken = async (_tenant: string, _token: string): Promise<void> => {};
export const deleteToken = async (_tenant: string, _token: string): Promise<void> => {};
