# ATLAS 2.0 Intelligence Engine roadmap

Status: first-stage implementation on `feature/atlas-2-intelligence`  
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
- post-generation hard-fact checks and citation attribution from supplied
  evidence. Retrieved files and tool results remain untrusted data.

The implementation does not yet have a unified typed evidence pack or a
provider-independent structured planning contract. Those are the next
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

1. Build the typed evidence pack and claim-level completeness/citation contract;
   add current-versus-superseded and conflict fixtures without lowering
   abstention requirements.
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

The next task is item 1: implement an evidence-pack contract that represents
each claim, supporting source span, document version, tenant, and verification
status, then run the same development/validation measurement without editing
the validation questions. This must preserve current abstention behavior and
remain a modular-monolith change.

Open risks are provider variability, incomplete adversarial coverage, English-
centric lexical retrieval, limited corpus scale, and the absence of a
production-scale performance study. No live external operation or public
inference is enabled.
