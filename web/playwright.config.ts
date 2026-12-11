import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  timeout: 15_000,
  use: { baseURL: "http://127.0.0.1:3010", browserName: "chromium" },
  outputDir: "../.runtime/playwright-results",
});
