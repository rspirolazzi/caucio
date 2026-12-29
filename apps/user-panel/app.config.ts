import type { ExpoConfig } from "expo/config";

// Only the build of the APK sets it. The web always calls the server that sent the page.
const apiUrl = process.env.EXPO_PUBLIC_API_URL ?? "";

const config: ExpoConfig = {
  name: "Caucio",
  slug: "caucio",
  version: "0.1.0",
  scheme: "caucio",
  orientation: "default",
  icon: "./assets/icon.png",
  web: { output: "single", bundler: "metro", favicon: "./assets/favicon.png" },
  android: {
    package: "com.caucio.panel",
    allowBackup: false,
    adaptiveIcon: { foregroundImage: "./assets/icon-foreground.png", backgroundColor: "#0A1F33" },
    // The template and the audio library add them. Here a short sound plays with the app open.
    blockedPermissions: [
      "android.permission.FOREGROUND_SERVICE",
      "android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK",
      "android.permission.READ_EXTERNAL_STORAGE",
      "android.permission.RECORD_AUDIO",
      "android.permission.SYSTEM_ALERT_WINDOW",
      "android.permission.WRITE_EXTERNAL_STORAGE",
    ],
  },
  // Not validated: it needs a Mac and an Apple account.
  ios: { bundleIdentifier: "com.caucio.panel", supportsTablet: true },
  plugins: [
    // Its list of routes is for who develops, and it would be published.
    ["expo-router", { sitemap: false }],
    "expo-font",
    ["expo-secure-store", { configureAndroidBackup: false }],
    ["expo-audio", { microphonePermission: false, recordAudioAndroid: false }],
    [
      "expo-build-properties",
      // scripts/build-android.mjs only accepts an http address in a local build.
      { android: { usesCleartextTraffic: apiUrl.startsWith("http://") } },
    ],
  ],
  experiments: { typedRoutes: true },
};

export default config;
