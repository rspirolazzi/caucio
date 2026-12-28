import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";

export const API_PORT = 8100;
export const PANEL_PORT = 3101;
export const PANEL_URL = `http://localhost:${PANEL_PORT}`;

const api = path.resolve(import.meta.dirname, "../../admin-api");
// Not the folder of the API: its `.env` is the one of the person who develops.
export const API_FOLDER = path.join(api, "tests");
export const PYTHON =
  process.env.PYTHON ??
  [".venv/Scripts/python.exe", ".venv/bin/python"]
    .map((file) => path.join(api, file))
    .find((file) => existsSync(file)) ??
  "python";

// The API empties it when it starts.
const data = path.resolve(import.meta.dirname, "../.e2e");
mkdirSync(data, { recursive: true });

export const API_ENV: Record<string, string> = {
  APP_ENV: "local",
  AUTH_MODE: "session",
  INTEGRATIONS_MODE: "fake",
  SECRET_STORE: "memory",
  DATABASE_URL: `sqlite+aiosqlite:///${path.join(data, "api.db").replaceAll("\\", "/")}`,
  ADMIN_PANEL_BASE_URL: PANEL_URL,
  OPERATOR_MFA_ENCRYPTION_KEY: "dGVzdC1vbmx5LWtleS10ZXN0LW9ubHkta2V5LXRlc3Q=",
  N8N_TEMPLATE_DIR: path.resolve(api, "../../automation/n8n/templates"),
  // Each tenant takes one, and all the tests share this API.
  REDIS_DB_INDEX_MAX: "200",
};
