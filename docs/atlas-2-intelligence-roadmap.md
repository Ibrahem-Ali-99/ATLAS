# ATLAS 2.0 Intelligence Engine roadmap

Status: Stage 1.3 retrieval, requirement decomposition, and grounding optimization
on `feature/atlas-2-intelligence`
Starting stable commit: `d66fa5eb61d77cf3b8ae5adf8d344731c292915c`  
Stable branch preserved: `feature/atlas-product-readiness`  
Code head at the start: Alembic `20261129_0059`

This document records the first ATLAS 2.0 engineering slice. It does not
authorize Automation Studio, SaaS onboarding, public deployment, live external
operations, or a redesign of the canonical frontend.

## Current architecture

ATLAS remains a FastAPI modular monolith with PostgreSQL/pgvector and the
canonical `apps/web-rebuild` Next.js client. The Assistant path currently has:

- deterministic routing and request planning, with model classification only for
  ambiguous conversational cases;
- organization-scoped CRM retrieval and a tenant-scoped knowledge path;
- lexical AND/OR candidates plus dense vector candidates fused with reciprocal
  rank fusion, followed by deterministic answerability selection;
- fixed chunking for plain text/PDF and section-aware chunking for Markdown,
  DOCX, and CSV;
- bounded conversation history, follow-up rewriting, CRM/entity lookup, typed
  business tools, approval-backed proposals, and persisted execution traces;
- OpenAI-compatible streaming chat and embedding adapters, deterministic test
  doubles, private Groq chat, and private Ollama embeddings;
- a request-scoped typed evidence pack, bounded requested-information map,
  claim-level verification, and citation filtering from supplied evidence.
  Retrieved files and tool results remain untrusted data.

The implementation does not yet have a provider-independent structured
planning contract or a large-scale quality qualification. Those remain next
architecture priorities.

## Confirmed weaknesses

1. A grounded provider call can return an empty answer after evidence has been
   retrieved. Before this slice, `complete_turn` raised `llm_failed` instead of
   returning a bounded evidence-only answer. This was reproduced during the
   connected Groq run and is corrected here.
2. Retrieval can look strong while generation remains incomplete. The new
   connected retrieval baseline reached 1.0 document recall, required-evidence
   coverage, and abstention accuracy on small independent families, while the
   connected validation generation result was only 0.60 factual accuracy and
   0.60 citation precision.
3. The answerability and attribution layers are deterministic heuristics rather
   than a claim-level evidence contract. They protect against unsupported hard
   facts, but they do not yet guarantee complete multi-claim answers or stable
   source attribution across provider outputs.
4. The current retrieval implementation has no validated cross-encoder or late-
   interaction reranker. Introducing one is not justified by the current small
   baseline and would add model, storage, and latency cost.
5. Prompt-injection testing, provider tool-call qualification, and production-
   scale quality remain incomplete. Historical Phase 2E.1 results and their
   hashes remain unchanged and were not used as tuning targets.
6. The previous answer-level attribution boundary could not distinguish a
   supported sentence from an unsupported sentence in the same provider
   response, and it had no request-scoped evidence identity. Stage 1.2 adds
   that boundary without allowing the provider to choose authoritative ids.

## Research findings and decisions

| Technique | Evidence | ATLAS decision |
| --- | --- | --- |
| Hybrid lexical+dense retrieval and RRF | [Cormack, Clarke, and Büttcher, SIGIR 2009](https://doi.org/10.1145/1571941.1572114) | Keep the existing hybrid candidate pool; compare alternatives on untouched validation data. |
| Late interaction reranking | [ColBERTv2, NAACL 2022](https://aclanthology.org/2022.naacl-main.272/) | Candidate for a later experiment, not installed or adopted in this slice. |
| Tenant-filtered vector search | [pgvector indexing and filtering guidance](https://github.com/pgvector/pgvector) | Preserve PostgreSQL/pgvector; keep organization predicates authoritative and measure filtered recall before approximate indexes. |
| Structured model outputs | [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs), [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs) | Add a capability abstraction and validated schemas before using model planning for consequential tools. Streaming/tool-use limitations must be handled explicitly. |
| Bounded orchestration and approvals | [LangGraph overview](https://langchain-ai.github.io/langgraph/) | Reuse the existing LangGraph approval boundary; do not add a second orchestration framework. |
| Indirect prompt injection | [Greshake et al., ACM AI Security 2023](https://arxiv.org/abs/2302.12173), [SearchInject](https://research.google/pubs/searchinject-retrieval-exposure-control-for-indirect-prompt-injection-in-language-model-search/) | Treat retrieved content as untrusted, keep authorization outside model context, and test retrieval exposure plus persisted mutations. |

The research does not justify microservices, Kubernetes, a second vector
database, or a popular framework installation. The relevant benefit must be
demonstrated on ATLAS development and validation families first.

## Clean benchmark

`apps/api/app/domains/evaluation/atlas20_retrieval.py` contains independent
fictional Sable Meridian and Juniper Quay material. Development and validation
question families are separate from Feld, Plover, and Orry. The connected
harness uploads through the API, runs application ingestion, stores vectors in
the disposable `atlas_test` PostgreSQL database, and uses the existing private
`nomic-embed-text:v1.5` Ollama model.

The retrieval run measured:

| Family | Answerable cases | Document recall | Required evidence coverage | Abstention accuracy | Mean retrieval latency |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 6 | 1.0000 | 1.0000 | 1.0000 | 393.91 ms |
| Validation | 5 | 1.0000 | 1.0000 | 1.0000 | 285.84 ms |

These are diagnostic baselines, not a claim that the registered product
thresholds are met. The small corpus is deliberately retained as a new
development/validation instrument rather than replacing historical artifacts.

## Actual first correction

`apps/api/app/domains/assistant/service.py` now records provider usage and, when
a grounded model call returns empty text despite retrieved CRM/document
evidence, returns a bounded evidence-only response instead of failing the turn.
The fallback is capped at 2,800 characters, preserves tenant-scoped source
titles, and cannot create a mutation or bypass approval. A regression test covers
the empty-provider path. The connected comparison is reproducible with:

```powershell
$env:ATLAS20_GENERATION = "yes"
$env:ATLAS_DATABASE_URL = "postgresql+psycopg://atlas:atlas@127.0.0.1:5434/atlas_test"
uv run --directory apps/api --frozen python -m app.scripts.evaluate_atlas20
```

Observed Groq measurements used only fictional benchmark data and the existing
private credential. The one availability probe was 1 request, 112 prompt tokens,
79 completion tokens, and 987.93 ms. The comparison used 17 evaluation requests
(6 development baseline, 6 corrected development, 5 corrected validation),
7,696 additional prompt tokens, and 3,170 additional completion tokens.

| Run | Cases | Factual accuracy | Completeness | Citation precision | p50 / p95 latency |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development baseline | 6 | 0.5000 | 0.6944 | 0.6667 | 613.64 / 844.83 ms |
| Development corrected | 6 | 1.0000 | 1.0000 | 0.6667 | 583.60 / 672.40 ms |
| Validation corrected | 5 | 0.6000 | 0.7333 | 0.6000 | 536.24 / 662.65 ms |

The correction improved the development run but did not qualify generalization;
validation remains below any startup-grade acceptance claim. Provider calls were
bounded, delayed by one second between requests, and public inference remained
disabled. Token accounting is provider-reported; no cost was enabled or
incurred.

## Stage 1.2 typed evidence and claim grounding

`apps/api/app/domains/assistant/grounding.py` defines the application-owned
contract. `EvidencePack` contains request-scoped ids (`ev-001`, etc.), trusted
organization scope, evidence type, authoritative source id, document id,
title, locator, version fields, explicit effective date/status metadata,
bounded excerpt, structured fields, provenance, entity ids, and selection
metadata. The model-facing view excludes the organization id and authoritative
source ids; those are mapped back to the original document chunk or CRM row by
trusted application code.

The pack supports document chunks, Markdown/DOCX sections, CSV rows, table
rows, CRM records, authorized business-tool records, and deterministic
calculated values. Document version/status fields are copied only from stored
metadata; the implementation does not infer authority from upload order.

`RequestedInformation` creates a bounded map of single or compound requests
with requirement ids, request kind, requested fields, and current/historical
intent. `EvidenceLink` records direct, partial, conflicting, superseded,
insufficient, or unrelated support. `GroundedAnswer` records claims,
requirement links, authorized evidence ids, verification status, missing
requirements, and conflicts. Unsupported hard facts are removed or converted
to the existing qualified abstention; supported portions of a multi-part
answer remain visible with explicit missing information.

The grounded fallback now selects only the highest-overlap evidence for each
requested item, removes instruction-like document text, includes source
locators when available, remains capped at 2,800 characters, and records a
sanitized grounding diagnostic. It is explicitly labelled as stored evidence,
not model reasoning. Grounded streaming buffers provider output until the same
verification boundary, so unsafe draft text is not emitted before validation.

Focused contract coverage is 5 tests, including tenant-bound model views,
multi-part requirements, unsupported claims, conflicts, business/calculated
evidence, and bounded instruction-safe fallback. The existing tenant-isolation,
approval, persisted-state, and streaming suites remain part of the full
regression.

## Stage 1.2 controlled measurements

The A/B/C workload used the independent fictional Sable Meridian and Juniper
Quay corpora in disposable `atlas_test` workspaces. No validation question was
edited. The first controlled run used 6 development cases for each arm and 5
validation cases for the verified arm. Provider sampling is variable, so these
are observed engineering measurements rather than independent qualification.

| Arm | Cases | Factual accuracy | Completeness | Citation precision | Citation coverage | p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Existing baseline | 6 | 0.3333 | 0.5278 | 0.6667 | 0.6667 | 642.35 / 835.86 |
| Typed evidence, no verifier | 6 | 0.3333 | 0.4722 | 0.7083 | 0.8333 | 610.45 / 1,254.69 |
| Typed + verifier, final rerun | 6 | 0.1667 | 0.2778 | 0.7500 | 0.8333 | 657.77 / 873.37 |
| Validation typed + verifier, final rerun | 5 | 0.6000 | 0.6000 | 0.6667 | 0.8000 | 889.15 / 907.13 |

The verifier improved citation precision/coverage relative to the baseline but
provider variability and incomplete requested-information extraction still
limit answer completeness. No registered startup-grade target is claimed.

Provider accounting across the controlled run and final verified reruns was 45
evaluation requests plus 2 availability probes: 47 actual requests,
23,314 prompt tokens, and 8,583 completion tokens. The usable probe returned
nonempty output in 743.33 ms with 93 prompt and 46 completion tokens. A first
16-token probe received an HTTP-successful but empty response and was retained
as a provider-variability observation. All calls used the existing private
Groq configuration with public inference disabled, one-second inter-request
spacing, fictional records, and no paid billing.

Verification results for this stage: 386 backend tests passed and 4 explicit
provider/fresh-evaluation tests skipped; canonical frontend unit tests passed
6/6; canonical Playwright passed 15/15; staging, production, migration, and
portfolio contracts passed 25/25; npm audit reported zero vulnerabilities;
exact Ruff, format, and mypy gates passed. Local gitleaks was unavailable, but
the mandatory CI secrets job remains the authoritative credential scan and was
green on the preceding pushed commit; the new files contain no credentials.

## Stage 1.3 retrieval, decomposition, and grounding optimization

This stage retained the Stage 1.2 evidence contract and corrected genuine
qualification defects without changing Assistant or RAG algorithms, the
canonical frontend, authorization boundaries, or operational data. The
corrections were:

- requirement decomposition now preserves noun phrases such as “terms and
  conditions,” carries a bounded entity anchor into dependent clauses, and
  only splits clear question or field boundaries;
- claim verification now requires facts, entity/proper-name context, units,
  dates, codes, polarity, and version status to match within the same evidence
  sentence; claims without a requirement association are rejected;
- current-versus-historical matching now handles mixed archive sentences and
  does not let an unrelated instruction sentence invalidate a supported claim;
- evidence-only fallback now selects direct, partial, conflicting, or
  superseded evidence and is replayable through the same grounding boundary;
- the evaluation harness now retains raw provider output, the exact grounding
  input, usage, latency, selected evidence, and the grounded result as JSONL.

### Deterministic qualification

The independent verifier contains 40 fictional cases: 21 supported and 19
unsupported. It recorded 21/21 true positives, 19/19 true negatives, zero
false-positive rejections, zero false-negative acceptances, one conflict found
out of one expected, and 40/40 citation-correct cases. Claim precision and
recall were both 1.0000; citation accuracy was 1.0000. One case used the
bounded deterministic evidence supplement for a missing requested field after
the final compatibility guard; provider claims that already contradicted or
left a requirement uncertain are not supplemented. The
focused grounding, retrieval, answerability, and assistant suites passed 20/20
tests after the final correction.

### Connected retrieval measurement

Using the existing private Ollama embedding service, PostgreSQL/pgvector, and
the disposable `atlas_test` database, the current requirement-aware retrieval
path measured the following on the independent fictional families:

| Family | Answerable cases | Document recall | Required evidence coverage | Abstention accuracy | Mean latency |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 6 | 1.0000 | 0.9444 | 1.0000 | 377.96 ms |
| Validation | 5 | 1.0000 | 1.0000 | 1.0000 | 246.83 ms |

The suite did not rerun a separate no-decomposition control arm, so these
figures are current-path measurements rather than a causal uplift claim.

### Connected Groq measurement and replay

Private Groq free-tier availability was verified with two bounded probes. Both
were HTTP-successful but returned empty text; provider usage was recorded as
180 prompt and 88 completion tokens across the probes. The connected Stage 1.3
workload used 29 evaluation requests (one partial run, a 17-request matched
retry, and an 11-request corrected run), plus the two probes: 31 actual
requests total, 15,845 prompt tokens, and 5,302 completion tokens. Public
inference remained disabled and no paid billing or credits were enabled.

The final 11-request corrected run measured:

| Run | Cases | Factual accuracy | Completeness | Citation precision | Citation coverage | p50 / p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Development verified | 6 | 0.8333 | 0.8333 | 0.7500 | 0.8333 | 669.56 / 1,579.39 |
| Validation verified | 5 | 1.0000 | 1.0000 | 0.8667 | 1.0000 | 503.94 / 931.87 |

Seven of the 11 corrected provider responses were empty and safely fell back to
stored evidence. The retained traces are
`apps/api/evaluation/stage13/results/connected-trace.jsonl`,
`connected-trace-retry.jsonl`, and `connected-trace-corrected.jsonl`. Replaying
the corrected trace through the final verifier produced 11/11 records with no
unsupported or unverified claims; the historical superseded-policy response
now cites its stored archive evidence. One provider answer remained partial
because its wording omitted a retrievable sub-question; the deterministic
fallback made that omission explicit rather than inventing a location.

The raw Stage 1.2 provider response artifacts were not retained before this
stage, so no fabricated response-level replay comparison is reported. The
Stage 1.3 traces are the first retained response-level artifacts.

### Remaining qualification limits

The deterministic verifier is intentionally small, the connected families are
6 and 5 cases, and the provider showed material empty-response variability.
The results qualify the retrieval and grounding corrections, not a
startup-grade general intelligence claim. No Phase 2 work, public inference,
live external operation, paid service, or algorithm redesign was started.

The final pushed commit was GitHub CI-qualified by run
`46287826691`: API regression 390 passed and 4 skipped, the database-free
evaluation contract 10 passed, canonical frontend unit tests 6/6, legacy
frontend unit tests 18/18, canonical Playwright 15/15, Ruff and mypy passed,
all configuration/container jobs passed, the secrets scan passed, and both
JavaScript and locked Python dependency audits reported no known
vulnerabilities. The CI run also passed the legacy frontend job; the legacy
frontend was retained.

## Proposed Intelligence Engine 2.0 architecture

```text
request
  -> trusted tenant/user/permission context
  -> deterministic route and typed request plan
  -> bounded retrieval and authorized business tools
  -> structured evidence pack with claim/source links
  -> bounded verifier for completeness, conflicts, and injection markers
  -> provider generation or safe deterministic fallback
  -> citation-filtered response and persisted audit trace
```

The model never supplies tenant identity, authorization, tool allow-lists,
approval state, entity identifiers, or external-operation credentials. Tool
arguments are parsed into typed schemas, resolved to stored identifiers, and
checked again immediately before execution. Deterministic calculations remain
application code. Any action proposal remains pending until human approval.

## Prioritized implementation sequence

1. Preserve and expand the typed evidence pack and claim-level completeness/
   citation contract without lowering abstention requirements.
2. Compare structure-aware chunking, selective query decomposition, metadata
   filters, and bounded context expansion on the new development family, then
   score once on validation.
3. Add a provider capability matrix for structured output, tool calls, streaming,
   usage reporting, and embeddings; use Groq/Ollama only where the capability is
   verified.
4. Improve bounded multi-tool planning and deterministic entity resolution,
   including argument validation and operation limits.
5. Expand multi-turn and adversarial qualification, including indirect document
   instructions, unauthorized access, approval bypass, and persisted-state proof.
6. Only after those gates pass, evaluate reranking or larger model changes.

## Remaining risks and next concrete task

Stage 1.3 completed the bounded decomposition and evidence-selection work and
recorded its development and frozen-validation measurements. Any later work
must preserve current abstention behavior and remain a modular-monolith
change; this document does not authorize Phase 2 or a new algorithmic program.

Open risks are provider variability, incomplete adversarial coverage, English-
centric lexical retrieval, limited corpus scale, and the absence of a
production-scale performance study. No live external operation or public
inference is enabled.

## Stage 1.4 structured multi-tool intelligence and business reasoning

Stage 1.4 adds a typed, application-owned execution layer for bounded business
journeys. It does not modify the Assistant or RAG algorithms, redesign the
canonical frontend, start Phase 2, enable Automation Studio, or perform live
external operations. The stable branch remains preserved at
`feature/atlas-product-readiness`.

The implementation is organized around the following contracts:

- `app/domains/assistant/execution_plan.py` defines validated `ExecutionPlan`
  and `PlanStep` models, dependency checks, cycle rejection, an eight-step
  execution bound, and structured journey matching.
- `app/domains/assistant/tools.py` exposes one typed registry with argument
  models, read-only/approval metadata, timeout and record limits, output types,
  and the existing tool runners. New journeys are `resolve_entity`,
  `customer_summary`, `sales_prioritization`,
  `structured_business_analytics`, `workflow_investigation`, and
  `prepare_follow_up_tasks`.
- `app/domains/assistant/entity_resolution.py` performs tenant-scoped exact and
  normalized matching and returns ambiguity instead of guessing.
- `app/domains/assistant/calculations.py` contains deterministic,
  currency-separated pipeline totals, opportunity prioritization, overdue-task
  age, and workflow-failure summaries.
- `app/domains/assistant/business_intelligence.py` provides the five bounded
  journeys. Follow-up tasks remain approval proposals; no task is persisted by
  the proposal tool.
- The canonical frontend now gives these tool steps human-readable progress
  labels and retains the expandable execution trace.

### Frozen validation and regression results

The fictional Stage 1.4 validation pack contains 40 frozen scenarios: eight
each for sales prioritization, customer summaries, workflow investigation,
structured analytics, and approval-controlled follow-up proposals. The
deterministic evaluator passed 40/40 with zero failures. Currency-safe
calculation checks preserved separate USD and EUR totals, and the priority
check ranked the fictional Acme renewal first.

Qualification results recorded from the final runs:

| Area | Result |
| --- | --- |
| Backend regression, isolated disposable rehearsal database | 396 passed, 4 skipped; the one legacy reset test was also run separately against its required disposable `atlas_test` database and passed |
| Stage 1.4 unit/integration tests | 7 passed, including tenant isolation and no-persist proposal proof |
| Backend Ruff | Passed |
| Backend mypy | Passed, 24 source files checked |
| Canonical frontend unit tests | 6 passed, 0 failed, 0 skipped |
| Canonical frontend lint, typecheck, production build | Passed |
| Canonical Playwright suite | 15 passed, 0 failed |
| Staging/production/portfolio contracts | 3/3, 10/10, and 12/12 passed |
| Development/staging/production/portfolio Compose validation | Passed |
| API and canonical web container builds | Passed |
| Isolated portfolio deployment proof | Passed; health, ownership, Harbor restoration, and live-project preservation checks passed |
| Isolated production deployment proof | Passed; health, private-service exposure, restart/cleanup, and live-project preservation checks passed |
| API dependency audit | `pip-audit`: no known vulnerabilities |
| Canonical web dependency audit | `npm audit --audit-level=high`: 0 vulnerabilities |

The full backend run required one explicit environment accommodation: the
pre-existing `test_reset_demo` test uses the literal disposable database name
`atlas_test`. It was excluded only from the rehearsal-database invocation and
then passed independently against that exact disposable database. No product
test, acceptance criterion, or security check was weakened.

Local `gitleaks` was not installed, so no local credential-scan count is
claimed. The mandatory CI credential-scan job remains authoritative and was
green on the preceding qualification run; no credentials were added by this
stage. The remaining legacy frontend is retained, and its CI job remains
non-blocking for canonical releases as previously reviewed; it was not deleted.

### Provider capability and data-safety record

The new provider capability diagnostic is offline and conservative: it reports
verified tool-calling, structured-output, streaming, usage, embedding, and
private-endpoint capability flags without making a request. Stage 1.4 business
journeys deliberately execute through the typed deterministic path, so this
stage made 0 new connected provider requests. Cumulative private Groq evidence
from the preceding authorized development evaluation remains 31 actual
requests, 15,845 prompt tokens, and 5,302 completion tokens. Those requests
used fictional evaluation data only; no paid billing, credits, public
inference, or live external operation was enabled.

All Stage 1.4 database work used explicitly named disposable databases,
including `atlas_rehearsal_stage14*` and the generated Playwright database.
Operational, Harbor, portfolio, and live-project data were preserved. The
deployment proofs confirmed that only proof-owned resources were removed.

### Stage 1.4 acceptance boundary

Stage 1.4 is qualified for the implemented bounded multi-tool journeys and
their safety contracts. Remaining blockers are provider-response variability,
limited fictional scenario scale, incomplete adversarial multi-turn coverage,
the unavailable local `gitleaks` binary, and the pre-existing literal-name
reset-test harness constraint. These are recorded limitations, not reasons to
claim startup-grade general intelligence. Phase 2, public deployment, paid
services, live external operations, and algorithm redesign remain explicitly
out of scope.
## Stage 1.6 integrated qualification record

The integrated Stage 1.6 qualification used a fresh fictional workspace and a
frozen 67-case pack (`stage16-integrated-fictional-v1`, SHA-256
`6c10c013b7ee600bf84cec75f2fbed7c38e48a798417bf57bf7e9886fa37fe4c`). The
flagship journey crossed website inquiry, CRM association, lead/opportunity and
task state, proactive detection, evidence, Assistant investigation, approval
proposal, execution, duplicate protection, resolution, and analytics. The
backend pack passed `70/70`, the canonical Playwright suite passed `16/16`, and
four screenshots are stored under `docs/atlas-2-intelligence/`.

The bounded private Groq check recorded 6 fictional chat requests after a
successful preflight (7 provider requests including preflight), 676 prompt
tokens, 344 completion tokens, 71 reasoning tokens, mean latency 461.05 ms,
observed p95 563.05 ms, and rubric success `3/3`. Paid billing, public
inference, live external operations, and public deployment remained disabled.

**Stage 1.6 verdict:** accepted for the demonstrated integrated, deterministic,
tenant-scoped product boundary. The registered unrestricted intelligence
thresholds remain unmet; this record does not authorize Stage 2 or algorithm
redesign.
