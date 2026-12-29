import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: "list",
  use: {
    trace: "on-first-retry",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: [
    {
      command: "pnpm --filter @refundos/storefront exec next start -p 3100",
      url: "http://127.0.0.1:3100",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      name: "admin",
      command: "pnpm --filter @refundos/admin exec next start -p 3101",
      url: "http://127.0.0.1:3101",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "pnpm --filter @refundos/support exec next start -p 3102",
      url: "http://127.0.0.1:3102",
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
