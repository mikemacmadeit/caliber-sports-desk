import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/browser",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 45000,
  expect: { timeout: 10000 },
  reporter: [["list"], ["html", { open: "never" }]],
  use: { baseURL: "http://127.0.0.1:3119", trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    { command: "node scripts/run-e2e-api.cjs",
      url: "http://127.0.0.1:8119/health", reuseExistingServer: false, timeout: 60000 },
    { command: "node node_modules/next/dist/bin/next start apps/web --hostname 127.0.0.1 -p 3119",
      url: "http://127.0.0.1:3119/login", reuseExistingServer: false, timeout: 60000,
      env: { CALIBER_TEST_BUILD: "1", API_URL: "http://127.0.0.1:8119", NEXT_PUBLIC_API_URL: "http://127.0.0.1:8119" } },
  ],
});
