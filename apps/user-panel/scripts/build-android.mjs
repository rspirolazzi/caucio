// Builds dist/caucio.apk on this machine. The address of the server is fixed in the APK:
//   npm run build:android -- --url https://app.example.com
//   npm run build:android -- --local --url http://app.localhost
import { spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";

const { values } = parseArgs({
  options: { url: { type: "string" }, local: { type: "boolean", default: false } },
});
const url = values.url && URL.canParse(values.url) ? new URL(values.url) : null;
if (!url || !["http:", "https:"].includes(url.protocol)) {
  console.error("Usage: npm run build:android -- [--local] --url <address of the application>");
  process.exit(1);
}
if (url.protocol === "http:" && !values.local) {
  console.error("An http address is only accepted with --local");
  process.exit(1);
}

const root = path.resolve(import.meta.dirname, "..");
const android = path.join(root, "android");
const signing = path.join(root, ".signing");
const windows = process.platform === "win32";
const sdk = process.env.ANDROID_HOME ?? path.join(process.env.LOCALAPPDATA ?? "", "Android/Sdk");
const env = {
  ...process.env,
  CI: "1",
  EXPO_NO_TELEMETRY: "1",
  EXPO_PUBLIC_API_URL: url.origin,
  NODE_ENV: "production",
};

function run(command, args, cwd) {
  const { status } = spawnSync(command, args, { cwd, env, stdio: "inherit", shell: windows });
  if (status !== 0) process.exit(status ?? 1);
}

function newest(folder) {
  const directory = path.join(sdk, folder);
  const versions = existsSync(directory) ? readdirSync(directory) : [];
  return versions.sort((a, b) => a.localeCompare(b, "en", { numeric: true })).at(-1);
}

/** The default one, 3.22, fails with the long paths that Windows does allow. */
function useNewestCMake() {
  const version = newest("cmake");
  if (!version || version.startsWith("3.22.")) {
    console.error("Install CMake 3.31 or newer from the SDK manager of Android");
    process.exit(1);
  }
  const lines = [`sdk.dir=${sdk}`, `cmake.dir=${path.join(sdk, "cmake", version)}`, ""];
  writeFileSync(path.join(android, "local.properties"), lines.join("\n").replaceAll("\\", "/"));
}

/**
 * Expo signs with a key that everybody has. A phone only accepts an update signed with the same
 * key as the installed version, so losing `.signing` forces to uninstall the application.
 */
function sign(source, output) {
  const [key, password] = ["caucio.keystore", "password.txt"].map((f) => path.join(signing, f));
  if (!existsSync(key)) {
    mkdirSync(signing, { recursive: true });
    writeFileSync(password, randomBytes(24).toString("hex"), { mode: 0o600 });
    run(
      "keytool",
      ["-genkeypair", "-keystore", quote(key), "-storetype", "PKCS12", "-alias", "caucio"]
        .concat(["-storepass:file", quote(password), "-dname", "CN=Caucio"])
        .concat(["-keyalg", "RSA", "-keysize", "3072", "-validity", "10000"]),
      root,
    );
  }
  const tool = path.join(sdk, "build-tools", newest("build-tools"), "apksigner");
  run(
    quote(windows ? `${tool}.bat` : tool),
    ["sign", "--ks", quote(key), "--ks-pass", quote(`file:${password}`)]
      .concat(["--out", quote(output), quote(source)]),
    root,
  );
}

/** Windows runs the commands through its shell, which splits them at the spaces. */
function quote(value) {
  return windows ? `"${value}"` : value;
}

run("npx", ["expo", "prebuild", "--platform", "android", "--clean", "--no-install"], root);
if (windows) useNewestCMake();
// Current phones, and the emulator.
const architectures = "-PreactNativeArchitectures=arm64-v8a,x86_64";
run(windows ? ".\\gradlew.bat" : "./gradlew", ["assembleRelease", architectures], android);

const output = path.join(root, "dist", "caucio.apk");
mkdirSync(path.dirname(output), { recursive: true });
sign(path.join(android, "app/build/outputs/apk/release/app-release.apk"), output);
console.log(`Written ${output}`);
