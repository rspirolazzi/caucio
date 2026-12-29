import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import * as SecureStore from "expo-secure-store";
import { deleteToken, loadToken, saveTenant, saveToken } from "@/lib/storage";
import * as web from "@/lib/storage.web";

const SOURCE = join(__dirname, "../src");
const STORAGE = /\b(localStorage|sessionStorage|indexedDB|document\.cookie|caches\.\w+|AsyncStorage|expo-(secure-store|file-system|sqlite))/;
const files = readdirSync(SOURCE, { recursive: true, encoding: "utf8" }).filter((name) => /\.tsx?$/.test(name));
const using = (pattern: RegExp) =>
  files.filter((name) => pattern.test(readFileSync(join(SOURCE, name), "utf8"))).map((name) => name.replace(/\\/g, "/")).sort();

const mockStored = new Map<string, string>();
jest.mock("expo-secure-store", () => ({
  getItemAsync: jest.fn(async (key: string) => mockStored.get(key) ?? null),
  setItemAsync: jest.fn(async (key: string, value: string) => void mockStored.set(key, value)),
  deleteItemAsync: jest.fn(async (key: string) => void mockStored.delete(key)),
}));

it("only uses the storage of the device in one place, and writes nothing to the console", () => {
  expect(files.length).toBeGreaterThan(50);
  expect(using(STORAGE)).toEqual(["lib/storage.ts", "lib/storage.web.ts"]);
  expect(using(/\bconsole\.\w+/)).toEqual([]);
});

it("keeps the merchant and the session of Android in the protected storage", async () => {
  await saveTenant("pizza");
  await saveToken("pizza", "secret");
  expect([...mockStored]).toEqual([["tenant", "pizza"], ["session.pizza", "secret"]]);
  expect(SecureStore.setItemAsync).toHaveBeenCalledTimes(2);
  await deleteToken("pizza", "secret");
  expect(await loadToken("pizza")).toBeNull();
  expect([...mockStored.keys()]).toEqual(["tenant"]);
});

it("keeps only the merchant in a browser", async () => {
  const setItem = jest.fn();
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: { setItem } });
  await web.saveTenant("pizza");
  await web.saveToken("pizza", "secret");
  expect(setItem.mock.calls).toEqual([["caucio.tenant", "pizza"]]);
  expect(await web.loadToken("pizza")).toBeNull();
});
