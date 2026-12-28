import { defineConfig, devices } from "@playwright/test";
import { API_ENV, API_FOLDER, API_PORT, PANEL_PORT, PANEL_URL, PYTHON } from "./e2e/environment";

// The panel is the production build: the development server has a weaker security policy.
export default defineConfig({
  testDir: "e2e",
  // Each login costs a password hash. With more at once, a busy machine exceeds the timeouts.
  workers: 2,
  timeout: 60_000,
  forbidOnly: Boolean(process.env.CI),
  use: {
    baseURL: PANEL_URL,
    locale: "es-AR",
    trace: "retain-on-failure",
    // For machines that have another version of Chromium installed.
    launchOptions: { executablePath: process.env.E2E_CHROMIUM_PATH || undefined },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: `"${PYTHON}" e2e.py serve ${API_PORT}`,
      cwd: API_FOLDER,
      env: API_ENV,
      url: `http://127.0.0.1:${API_PORT}/health`,
    },
    {
      command: `npm run build && npx next start --port ${PANEL_PORT}`,
      env: { ADMIN_API_URL: `http://127.0.0.1:${API_PORT}` },
      url: `${PANEL_URL}/login`,
      timeout: 180_000,
    },
  ],
});
