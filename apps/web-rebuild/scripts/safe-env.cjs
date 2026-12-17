/**
 * Limit what browser tooling inherits from the developer's shell.
 *
 * Playwright starts the web server with the runner's environment, and the JSON reporter
 * stores configured environment blocks. An allowlist keeps credentials out of both.
 */
const SYSTEM = new Set(
  [
    "ALLUSERSPROFILE", "APPDATA", "CI", "COMSPEC", "DISPLAY", "FORCE_COLOR", "HOME",
    "HOMEDRIVE", "HOMEPATH", "LANG", "LOCALAPPDATA", "NO_COLOR", "NUMBER_OF_PROCESSORS",
    "OS", "PATH", "PATHEXT", "PROCESSOR_ARCHITECTURE", "PROGRAMDATA", "PROGRAMFILES",
    "PROGRAMFILES(X86)", "PROGRAMW6432", "SHELL", "SYSTEMDRIVE", "SYSTEMROOT", "TEMP",
    "TERM", "TMP", "TMPDIR", "USERPROFILE", "WINDIR",
  ],
);

const PROJECT = new Set([
  "ATLAS_BILLING_PROVIDER",
  "ATLAS_INBOX_WEBHOOK_SECRET", // test value the flagship spec signs with
  "ATLAS_MODEL_DIR",
  "ATLAS_SMTP_PORT",
  "ATLAS_STORAGE_DIR",
  "P33_PHASE",
  "SHOWCASE_BASE_PATH",
]);

const PREFIXES = [
  /^ATLAS_(E2E|SHOWCASE|CAPTURE)_/,
  /^ATLAS_P\d+_/,
  /^(LC|XDG|PLAYWRIGHT|PW|POSTGRES)_/,
];

// A CI checkout has no .env, so the workflow supplies throwaway seed accounts and a test key.
const CI_ONLY = /^(SEED_(ADMIN|STAFF|OUTSIDER)_(EMAIL|PASSWORD|NAME)|ATLAS_SECRET_KEY)$/;

function isAllowed(name, inCi) {
  const upper = name.toUpperCase(); // Windows names are case-insensitive.
  return (inCi && CI_ONLY.test(upper)) || SYSTEM.has(upper) || PROJECT.has(upper) || PREFIXES.some((p) => p.test(upper));
}

/** Delete every variable that is not needed. Mutates and returns `env`. */
function scrubEnvironment(env = process.env) {
  const inCi = Boolean(env.CI);
  for (const name of Object.keys(env)) {
    if (!isAllowed(name, inCi)) delete env[name];
  }
  return env;
}

module.exports = { scrubEnvironment };
