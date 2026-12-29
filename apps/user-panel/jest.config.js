/** @type {import("jest").Config} */
module.exports = {
  preset: "jest-expo",
  testMatch: ["<rootDir>/tests/**/*.test.{ts,tsx}"],
  moduleNameMapper: { "^@/(.*)$": "<rootDir>/src/$1" },
  // Without its cache, the first test that uses a component waits until it is compiled.
  testTimeout: 60_000,
  modulePathIgnorePatterns: ["<rootDir>/dist", "<rootDir>/android", "<rootDir>/ios"],
};
