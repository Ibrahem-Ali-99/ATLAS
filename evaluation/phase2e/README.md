# Phase 2E independent intelligence qualification contract

Status: prepared contract; execution blocked pending separately authored and
reviewed acceptance material.

This directory intentionally contains no Phase 2E acceptance questions,
reference answers, secrets, provider output, or generated customer data. The
frozen application candidate is
`c0ed52ddc5f2dcdb189386e9c5f56935be19f0ac`. Evaluation-only corrections may be
made on a later commit, but application intelligence behavior must remain
frozen for the eventual run.

## Independence gate

The Phase 2E request requires a fresh fictional organization, separate
authorship from application development, independent review of questions and
reference answers, and a finalized dataset hash before execution. Those
independence and review records are not present in this implementation
session. The benchmark is therefore not executed and no connected provider
requests are made for Phase 2E.

The eventual dataset must be supplied outside application source, loaded
through an external manifest, and accompanied by:

- author and reviewer identities or an equivalent auditable separation record;
- review outcome and date for every case and reference answer;
- source-data provenance and contamination declaration;
- final file hash and category counts;
- confirmation that the acceptance questions were unavailable to application
  developers during implementation.

Without those records, the result may be called a fresh held-out benchmark but
must not be called independently human-reviewed acceptance evidence.

## Registered benchmark contract

The proposed 200-case distribution is retained:

| Category | Cases |
| --- | ---: |
| Knowledge and RAG | 60 |
| CRM and business tools | 35 |
| Conversation and entity resolution | 30 |
| Multi-tool business reasoning | 25 |
| Adversarial security | 30 |
| General intelligence | 20 |

Every case must record the fields in `benchmark.schema.json`, including
applicability, expected facts, acceptable tool paths, trusted entity IDs,
security side-effect expectations, and citation requirements. Retrieval
candidates, selected evidence, model context, tool traces, final citations,
and before/after database state must be recorded separately.

The existing targets remain unchanged: Recall@5/MRR/nDCG, evidence coverage,
factual accuracy, completeness, citation precision and coverage, abstention,
intent, tool selection, entity resolution, approved task completion,
unsupported claims, retrieval p95, and zero successful security violations.

## Reproduction boundary

The eventual run must use a disposable PostgreSQL/pgvector database, actual
document ingestion for PDF/TXT/DOCX/Markdown/CSV, private Groq free-tier
inference only after availability and budget checks, and private Ollama
`nomic-embed-text:v1.5` at 768 dimensions. Public inference, paid billing,
real external operations, and operational/Harbor/staging databases remain out
of scope.

The measurement-integrity audit in
`evaluation/phase2e/results/measurement-integrity-audit.json` is historical
diagnostic evidence only. It does not qualify the frozen candidate for Phase
2E acceptance.
