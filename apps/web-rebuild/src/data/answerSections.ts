// Splits a stored assistant answer into the labelled sections the backend composes for mixed
// (CRM + documents) questions. Only exact, known section headings are recognised, so an ordinary
// answer is returned unchanged as one plain section.

export type SectionKind = "plain" | "stored" | "documents" | "weak" | "missing" | "observations" | "next";

export type AnswerSection = { kind: SectionKind; heading: string; body: string };

const WEAK_HEADING = /^\*\*Closest related passages \(weak match, not confirmed to answer the question, not cited\)\*\*\s*$/;

function classify(line: string): { kind: SectionKind; heading: string; rest: string } | null {
  const text = line.trim();
  if (WEAK_HEADING.test(text)) return { kind: "weak", heading: "Related passages, not confirmed", rest: "" };
  const match = /^\*\*([^*]+)\*\*(.*)$/.exec(text);
  if (!match) return null;
  const title = match[1].trim();
  const rest = match[2].trim();
  if (/^Stored records(?: \(current CRM data\))?$/.test(title)) return { kind: "stored", heading: "Stored records", rest };
  if (title === "Documents") return { kind: "documents", heading: "Documents", rest };
  if (title === "What the documents say") return { kind: "documents", heading: "What the documents say", rest };
  if (title === "Missing information") return { kind: "missing", heading: "Missing information", rest };
  if (title === "Observations") return { kind: "observations", heading: "Observations", rest };
  if (title === "Suggested next step (rule-based)") return { kind: "next", heading: "Suggested next step", rest };
  return null;
}

export function splitAnswer(body: string): AnswerSection[] {
  const lines = body.split(/\r?\n/);
  const sections: AnswerSection[] = [];
  let current: AnswerSection = { kind: "plain", heading: "", body: "" };
  let sawKnown = false;
  for (const line of lines) {
    const heading = classify(line);
    if (heading) {
      sawKnown = true;
      if (current.heading || current.body.trim()) sections.push(current);
      current = { kind: heading.kind, heading: heading.heading, body: heading.rest ? `${heading.rest}\n` : "" };
      continue;
    }
    current.body += `${line}\n`;
  }
  if (current.heading || current.body.trim()) sections.push(current);
  if (!sawKnown) return [{ kind: "plain", heading: "", body }];
  return sections.map((section) => ({ ...section, body: section.body.trim() }));
}

/** True when the answer contains passages the backend marked as unconfirmed. */
export function hasWeakPassages(body: string): boolean {
  return splitAnswer(body).some((section) => section.kind === "weak");
}
