// Writes the types from the contract, so that the application cannot drift from it.
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import openapiTS, { astToString } from "openapi-typescript";

const root = path.resolve(import.meta.dirname, "..");
const contract = path.resolve(root, "../../specs/007-user-panel/contracts/user-panel.openapi.yaml");
const output = path.resolve(root, process.argv[2] ?? "src/lib/api/schema.d.ts");
mkdirSync(path.dirname(output), { recursive: true });
writeFileSync(output, astToString(await openapiTS(pathToFileURL(contract))));
