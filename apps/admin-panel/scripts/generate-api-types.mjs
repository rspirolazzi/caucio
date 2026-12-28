// Writes the types of the admin API from the application itself, so they cannot drift from it.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import openapiTS, { astToString } from "openapi-typescript";

const root = path.resolve(import.meta.dirname, "..");
const api = path.resolve(root, "../admin-api");
const python =
  process.env.PYTHON ??
  [".venv/Scripts/python.exe", ".venv/bin/python"]
    .map((file) => path.join(api, file))
    .find((file) => existsSync(file)) ??
  "python";

const document = execFileSync(python, ["-m", "admin_api.scripts.export_openapi"], {
  cwd: api,
  encoding: "utf-8",
  maxBuffer: 32 * 1024 * 1024,
});
const output = path.resolve(root, process.argv[2] ?? "src/lib/api/schema.d.ts");
mkdirSync(path.dirname(output), { recursive: true });
writeFileSync(output, astToString(await openapiTS(JSON.parse(document))));
