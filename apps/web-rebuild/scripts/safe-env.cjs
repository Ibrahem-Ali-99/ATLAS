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

function isAllowed(name) {
  const upper = name.toUpperCase(); // Windows names are case-insensitive.
  return SYSTEM.has(upper) || PROJECT.has(upper) || PREFIXES.some((p) => p.test(upper));
}

/** Delete every variable that is not needed. Mutates and returns `env`. */
function scrubEnvironment(env = process.env) {
  for (const name of Object.keys(env)) {
    if (!isAllowed(name)) delete env[name];
  }
  return env;
}

module.exports = { scrubEnvironment };
