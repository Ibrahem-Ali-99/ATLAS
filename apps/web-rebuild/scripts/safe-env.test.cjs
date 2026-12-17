/* eslint-disable @typescript-eslint/no-require-imports -- CommonJS so node and Playwright configs load it. */
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const test = require("node:test");

const { scrubEnvironment } = require("./safe-env.cjs");

const CANARY = "canary-secret-do-not-retain";

test("secrets and personal settings do not reach test subprocesses", () => {
  const env = {
    Path: process.env.PATH ?? "",
    SystemRoot: process.env.SystemRoot ?? "",
    ANTHROPIC_API_KEY: CANARY,
    CLAUDE_CODE_OAUTH_TOKEN: CANARY,
    OPENAI_API_KEY: CANARY,
    ATLAS_LLM_API_KEY: CANARY,
    ATLAS_STRIPE_SECRET_KEY: CANARY,
    GITHUB_TOKEN: CANARY,
    NPM_CONFIG__AUTHTOKEN: CANARY,
    UNRELATED: CANARY,
  };

  scrubEnvironment(env);
  const seen = execFileSync(process.execPath, ["-e", "console.log(JSON.stringify(process.env))"], {
    env,
    encoding: "utf8",
  });

  assert.equal(seen.includes(CANARY), false);
});

test("the configuration the test stack needs is kept", () => {
  const env = {
    Path: "p",
    PATHEXT: ".EXE",
    SystemRoot: "r",
    TEMP: "t",
    LOCALAPPDATA: "l",
    CI: "1",
    POSTGRES_PORT: "5499",
    POSTGRES_PASSWORD: "atlas",
    ATLAS_E2E_API_PORT: "8012",
    ATLAS_SHOWCASE_SERVE_PORT: "4188",
    ATLAS_INBOX_WEBHOOK_SECRET: "test-only",
    ATLAS_P71_OUT: "o",
    PLAYWRIGHT_BROWSERS_PATH: "b",
  };
  const expected = { ...env };

  scrubEnvironment(env);

  assert.deepEqual(env, expected);
});

test("the seed accounts and test key CI supplies are kept only in CI", () => {
  const supplied = { ATLAS_SECRET_KEY: CANARY };
  for (const role of ["ADMIN", "STAFF", "OUTSIDER"]) {
    for (const field of ["EMAIL", "PASSWORD", "NAME"]) supplied[`SEED_${role}_${field}`] = CANARY;
  }

  const inCi = scrubEnvironment({ CI: "true", ...supplied });
  assert.deepEqual(inCi, { CI: "true", ...supplied });

  // A developer's shell may hold real values; the local stack reads them from .env instead.
  assert.deepEqual(scrubEnvironment({ ...supplied }), {});
});
