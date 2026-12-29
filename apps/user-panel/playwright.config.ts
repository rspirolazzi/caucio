import { defineConfig, devices } from "@playwright/test";

const PORT = 3200;

export default defineConfig({
  testDir: "e2e",
  workers: 2,
  // Each test has its own merchant.
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  use: {
    baseURL: `http://localhost:${PORT}`,
    locale: "es-AR",
    trace: "retain-on-failure",
    // For machines that have another version of Chromium installed.
    launchOptions: { executablePath: process.env.E2E_CHROMIUM_PATH || undefined },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "npm run build:web && node --experimental-strip-types e2e/server.ts",
    env: { PORT: String(PORT) },
    url: `http://localhost:${PORT}/config.json`,
    timeout: 240_000,
  },
});
