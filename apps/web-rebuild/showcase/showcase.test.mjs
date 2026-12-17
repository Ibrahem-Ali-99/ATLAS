import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const fixtures = path.join(root, "showcase", "fixtures");

const snapshot = JSON.parse(readFileSync(path.join(fixtures, "snapshot.json"), "utf8"));
const manifest = JSON.parse(readFileSync(path.join(fixtures, "manifest.json"), "utf8"));

assert.equal(snapshot.version, 1);
assert.ok(snapshot.session?.memberships?.length >= 1);
assert.ok(Object.keys(snapshot.responses).length >= 35);
assert.equal(manifest.dataset, "summit-lane-atlas-demo");
assert.equal(manifest.organization_slug, "atlas-demo");
assert.equal(snapshot.session.csrf_token, "showcase-recorded-csrf-not-valid");
assert.ok(snapshot.scenarios?.agent_run_id, "agent run scenario id");
assert.ok(snapshot.scenarios?.catalog?.visitor_examples?.length >= 5);
assert.ok(Object.keys(snapshot.stream_replays || {}).length >= 10);

console.log("showcase fixture contract ok");

// A recorded session token must never be published, even when its session is gone.
for (const name of readdirSync(fixtures)) {
  const body = readFileSync(path.join(fixtures, name), "utf8");
  for (const [, value] of body.matchAll(/"csrf_token"\s*:\s*"([^"]*)"/g)) {
    assert.ok(value === "showcase-recorded-csrf-not-valid", `real CSRF token in ${name}`);
  }
}

// The publish workflow rejects a fixture that no longer matches its manifest.
for (const [name, expected] of Object.entries(manifest.fixture_sha256)) {
  const actual = createHash("sha256").update(readFileSync(path.join(fixtures, name))).digest("hex");
  assert.equal(actual, expected, `${name} does not match the manifest hash`);
}

// Text written or rewritten after recording must be marked, so the screen can say so.
const authored = /not part of the recorded Summit Lane|cold-chain cargo uses/i;
const marked = new Set(snapshot.scenarios.catalog.curated_replay_message_ids);
const recorded = [
  ...Object.values(snapshot.responses).flatMap((entry) => entry.body?.messages ?? []),
  ...Object.values(snapshot.stream_replays).map((entry) => entry.message).filter(Boolean),
];
for (const message of recorded) {
  if (message.role === "assistant" && authored.test(message.content)) assert.ok(marked.has(message.id), `unlabelled authored answer ${message.id}`);
}
for (const id of ["showcase-refusal", "showcase-unsupported"]) assert.ok(marked.has(id), `unlabelled authored reply ${id}`);

// Public pages state the migration history the repository actually has.
const revisions = readdirSync(path.join(root, "apps", "api", "alembic", "versions")).filter((name) => name.endsWith(".py")).sort();
const head = /^revision(?::[^=]+)? = "([^"]+)"/m.exec(readFileSync(path.join(root, "apps", "api", "alembic", "versions", revisions.at(-1)), "utf8"))[1];
const page = (name) => readFileSync(path.join(root, "apps", "web-rebuild", "src", "app", name, "page.tsx"), "utf8");
assert.match(page("site"), new RegExp(`<dt>Migrations</dt>\\s*<dd>${revisions.length}</dd>`), "landing page migration count");
assert.ok(page("case-study").includes(`${revisions.length} revisions through ${head}`), "case study migration head");

console.log("showcase publication checks ok");
