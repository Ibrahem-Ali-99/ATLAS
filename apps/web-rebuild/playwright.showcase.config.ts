import path from "node:path";

import { defineConfig, devices } from "@playwright/test";

import { scrubEnvironment } from "./scripts/safe-env.cjs";

scrubEnvironment();

const appRoot = __dirname;
const showcasePort = process.env.ATLAS_SHOWCASE_SERVE_PORT ?? "4188";
const pagesRoot = path.join(appRoot, ".showcase", "pages-root").replace(/\\/g, "/");
const remoteBase = process.env.ATLAS_SHOWCASE_REMOTE_BASE?.replace(/\/+$/, "");
const baseURL = remoteBase ? `${remoteBase}/` : `http://127.0.0.1:${showcasePort}/ATLAS/`;

export default defineConfig({
  testDir: "./e2e",
  testMatch: /showcase-(static|a11y|routes)\.spec\.ts/,
  timeout: 120_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  reporter: "line",
  use: {
    ...devices["Desktop Chrome"],
    baseURL,
    trace: "retain-on-failure",
    viewport: { width: 1280, height: 800 },
  },
  ...(remoteBase
    ? {}
    : {
        webServer: {
          command: `npx --yes serve "${pagesRoot}" -l ${showcasePort}`,
          cwd: appRoot,
          url: `http://127.0.0.1:${showcasePort}/ATLAS/site/`,
          reuseExistingServer: !process.env.CI,
          timeout: 120_000,
        },
      }),
});