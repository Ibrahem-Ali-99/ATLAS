import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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