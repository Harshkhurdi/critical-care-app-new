import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  timeout: 30_000,
  workers: 2,
  use: { baseURL: `http://127.0.0.1:${process.env.CRITICALCARE_WEB_PORT || "3010"}`, browserName: "chromium" },
  outputDir: "../.runtime/playwright-results",
});
