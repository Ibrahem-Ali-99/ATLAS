import assert from "node:assert/strict";
import { test } from "node:test";

import { addAttachment, contextKindForSection, contextPayload } from "./assistantContext.ts";
import { hasWeakPassages, splitAnswer } from "./answerSections.ts";

const MIXED = [
  "**Stored records (current CRM data)**",
  "- Acme Freight: 2 open leads",
  "",
  "**What the documents say** (quoted passages; matched by shared wording, not proof of the answer)",
  "- [Terms > Payment] Invoices are due in 30 days.",
  "",
  "**Missing information**",
  "- No contract date is recorded.",
  "",
  "**Suggested next step (rule-based)**",
  "Confirm the contract date.",
].join("\n");

test("splits a mixed answer into its labelled sections", () => {
  const sections = splitAnswer(MIXED);
  assert.deepEqual(sections.map((section) => section.kind), ["stored", "documents", "missing", "next"]);
  assert.match(sections[1].body, /quoted passages/);
  assert.match(sections[1].body, /Invoices are due/);
});

test("leaves an ordinary answer as one plain section", () => {
  const text = "**Bold text** inside a normal answer.\n\n- one\n- two";
  assert.deepEqual(splitAnswer(text), [{ kind: "plain", heading: "", body: text }]);
});

test("recognises the weak passage block and never treats it as documents", () => {
  const text = `${MIXED}\n\n**Closest related passages (weak match, not confirmed to answer the question, not cited)**\n- [Policy] Something nearby.`;
  const sections = splitAnswer(text);
  const weak = sections.find((section) => section.kind === "weak");
  assert.ok(weak);
  assert.match(weak.body, /Something nearby/);
  assert.equal(hasWeakPassages(text), true);
  assert.equal(hasWeakPassages(MIXED), false);
});

test("an unknown bold line is not promoted to a section", () => {
  assert.equal(splitAnswer("**Totals**\n12 items").length, 1);
});

test("context payload carries only the type and id", () => {
  const payload = contextPayload([{ type: "lead", id: "abc", label: "Acme lead" }]);
  assert.deepEqual(payload, [{ type: "lead", id: "abc" }]);
});

test("attachments are de-duplicated and capped", () => {
  const one = { type: "company" as const, id: "1", label: "A" };
  assert.equal(addAttachment([one], one).length, 1);
  const many = Array.from({ length: 5 }, (_, index) => ({ type: "contact" as const, id: String(index), label: "x" }));
  assert.equal(addAttachment(many, one).length, 5);
});

test("only referenceable CRM sections map to a context kind", () => {
  assert.equal(contextKindForSection("Opportunities"), "opportunity");
  assert.equal(contextKindForSection("Tasks"), null);
});
