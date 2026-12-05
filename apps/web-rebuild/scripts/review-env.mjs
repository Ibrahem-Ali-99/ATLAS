import { readFileSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const envPath =
  process.env.ATLAS_REVIEW_ENV_FILE ??
  path.join(repoRoot, "var", "review", "review.env");

export function loadReviewEnv() {
  if (!existsSync(envPath)) {
    throw new Error(`Review env not found: ${envPath}`);
  }
  const values = {};
  for (const line of readFileSync(envPath, "utf8").split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#") || !trimmed.includes("=")) continue;
    const idx = trimmed.indexOf("=");
    const key = trimmed.slice(0, idx).trim();
    let value = trimmed.slice(idx + 1).trim();
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }
    values[key] = value;
  }
  return values;
}

export function reviewOwnerCredentials(env = loadReviewEnv()) {
  const email = process.env.REVIEW_OWNER_EMAIL ?? env.SEED_ADMIN_EMAIL;
  const password = process.env.REVIEW_OWNER_PASSWORD ?? env.SEED_ADMIN_PASSWORD;
  if (!email || !password) {
    throw new Error("Review owner credentials missing in var/review/review.env");
  }
  return { email, password };
}