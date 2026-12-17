import assert from "node:assert/strict";
import { test } from "node:test";

import { checkFile, formatBytes, lifecycleOf, processingStep } from "./knowledgeModel.ts";

const base = { error_message: null, archived_at: null, source_metadata: {} };

test("derives the lifecycle from stored fields", () => {
  assert.equal(lifecycleOf({ ...base, status: "ready" }), "searchable");
  assert.equal(lifecycleOf({ ...base, status: "pending" }), "queued");
  assert.equal(lifecycleOf({ ...base, status: "processing" }), "indexing");
  assert.equal(lifecycleOf({ ...base, status: "failed", error_message: "x" }), "failed");
  assert.equal(lifecycleOf({ ...base, status: "ready", archived_at: "2026-01-01" }), "archived");
});

test("a pending replacement is shown as replacing, not as a new upload", () => {
  const replacing = { ...base, status: "processing", source_metadata: { pending_replacement: { version: 2 } } };
  assert.equal(lifecycleOf(replacing), "replacing");
});

test("a failed replacement keeps the document searchable but flags the failure", () => {
  const record = { ...base, status: "ready", error_message: "Replacement not indexed: unreadable. The previous version is still searchable." };
  assert.equal(lifecycleOf(record), "replacement_failed");
});

test("file checks use the workspace rules and stay silent without them", () => {
  const rules = { max_bytes: 1000, extensions: [".pdf", ".txt"] };
  assert.match(checkFile({ name: "a.exe", size: 10 }, rules) ?? "", /not a supported type/);
  assert.match(checkFile({ name: "a.txt", size: 2000 }, rules) ?? "", /limit/);
  assert.equal(checkFile({ name: "a.TXT", size: 10 }, rules), null);
  assert.match(checkFile({ name: "a.txt", size: 0 }, null) ?? "", /empty/);
  assert.equal(checkFile({ name: "a.anything", size: 5 }, null), null);
});

test("processing steps are discrete and only exist while work is under way", () => {
  assert.equal(processingStep("queued"), 1);
  assert.equal(processingStep("indexing"), 2);
  assert.equal(processingStep("searchable"), null);
  assert.equal(formatBytes(1536), "1.5 KB");
});
