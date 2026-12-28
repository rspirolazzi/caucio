import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";

const SOURCE = join(import.meta.dirname, "../src");
const FORBIDDEN = /\b(localStorage|sessionStorage|indexedDB|document\.cookie|console\.\w+|caches\.\w+)/;

it("keeps nothing in the browser and writes nothing to its console", () => {
  const files = readdirSync(SOURCE, { recursive: true, encoding: "utf8" }).filter((name) =>
    /\.tsx?$/.test(name),
  );
  expect(files.length).toBeGreaterThan(50);
  const found = files.filter((name) => FORBIDDEN.test(readFileSync(join(SOURCE, name), "utf8")));
  expect(found).toEqual([]);
});
