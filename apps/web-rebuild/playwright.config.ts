import path from "node:path";

import { defineConfig, devices } from "@playwright/test";

import { scrubEnvironment } from "./scripts/safe-env.cjs";

// Before anything is spawned: workers, the API and the web server inherit this.
scrubEnvironment();

const appRoot = __dirname;
const webPort = process.env.ATLAS_E2E_WEB_PORT ?? "3012";
const apiPort = process.env.ATLAS_E2E_API_PORT ?? "8012";

process.env.ATLAS_E2E_WEB_PORT = webPort;
process.env.ATLAS_E2E_API_PORT = apiPort;
process.env.ATLAS_E2E_SKIP_MAILPIT = "1";

// Changed on the inherited environment so no PATH value is written into reports.
if (process.platform === "win32" && process.env.USERPROFILE) {
  const nodeBin = path.join(process.env.USERPROFILE, ".local", "node");
  process.env.PATH = `${nodeBin}${path.delimiter}${process.env.PATH ?? ""}`;
}

export default defineConfig({
  testDir: "./e2e",
  testIgnore: ["**/showcase-*.spec.ts"],
  timeout: 180_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  reporter: "line",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: `http://127.0.0.1:${webPort}`,
    trace: "retain-on-failure",
    viewport: { width: 1280, height: 800 },
  },
  globalSetup: "./e2e/global-setup.ts",
  globalTeardown: "./e2e/global-teardown.ts",
  webServer: {
    command: `npm run dev -- --hostname 127.0.0.1 --port ${webPort}`,
    cwd: appRoot,
    // Only overrides belong here; this block is copied into JSON reports.
    env: {
      ATLAS_API_URL: `http://127.0.0.1:${apiPort}`,
      NEXT_DIST_DIR: ".next-e2e-rebuild",
    },
    url: `http://127.0.0.1:${webPort}/login`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
