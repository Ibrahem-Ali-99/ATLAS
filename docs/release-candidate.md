# ATLAS release candidate

The current candidate is [ATLAS 2.0 release candidate](atlas-2-release.md):
`atlas-2.0.0-rc.1` on `feature/atlas-2-release`, migration head
`20261203_0066`. The record below is the historical 29 November 2026 candidate.
It is preserved as evidence. It is not the current head, template count, or
qualification result.

## Historical candidate `atlas-rc-2026.11.29`

Release candidate identifier: `atlas-rc-2026.11.29`  
Source branch: `feature/atlas-product-readiness`  
Release-candidate source commit: `b0b1cb34670b6f25ae08b8afca4547e22306a0c2`
Canonical frontend: `apps/web-rebuild`  
Code head at that date: `20261129_0059`  
Operational database: preserved at `20261126_0055`

This is a local release-preparation record, not a Git tag, GitHub release, hosted
deployment, or enterprise certification.

## Supported release profiles

1. **Local portfolio demonstration — Accepted.** Fictional records, core CRM,
   knowledge ingestion, deterministic retrieval, workflow/approval behavior,
   analytics, and restricted Assistant behavior are demonstrated locally. All
   portfolio assets remain preserved and no public publication occurred.
2. **Restricted hosted deployment — Conditional.** Compose, reverse proxy,
   secure-cookie, tenant, resource-limit, backup, recovery, and migration
   procedures are prepared and were proven on owned disposable resources. An
   owner-approved host, secrets, TLS, backup destination, and controlled
   migration window are still required. No external deployment occurred.
3. **Unrestricted intelligent business SaaS — Not accepted.** Held-out factual
   and citation results, retrieval Recall@5, connected adversarial coverage, and
   provider-dependent tool/entity reliability remain unresolved.

## Architecture

ATLAS is a FastAPI modular monolith with domain services for identity, CRM,
knowledge, Assistant, agents, approvals, automation, billing, and analytics.
PostgreSQL/pgvector stores tenant-aware business records, document chunks,
embeddings, conversations, approvals, jobs, and audit state. `apps/web-rebuild`
is the canonical Next.js client used by local development, staging, production,
portfolio, CI, and release verification. `apps/web` is retained legacy coverage
and is not a deployment target. Provider adapters cover deterministic doubles,
local Ollama embeddings, OpenAI-compatible chat/embedding endpoints, sandbox
SMTP, simulated calendar, and optional external integrations. Human approval is
required before customer-facing or record-changing agent actions execute.

See [architecture.md](architecture.md), [case-study.md](case-study.md), and the
[capability matrix](capability-matrix.md) for implementation-level evidence.

## Qualification evidence

| Area | Result |
| --- | --- |
| Backend regression | `380 passed, 3 skipped, 0 failed`; skips are opt-in live/local-provider cases. |
| Migration tests | `2 passed`; migration/health contracts `4 passed`; code head `20261129_0059`. |
| Migration rehearsal | Data-bearing disposable rehearsal started at `20261126_0055`, preserved one organization and company, upgraded through `20261129_0059`, and confirmed login-throttle, public-inference, document-fingerprint, and 768-wide vector structures. The separate production drill passed downgrade to `20261128_0058`, re-upgrade, encrypted dump/restore, upload SHA-256 preservation, and cleanup. Operational and Harbor databases were untouched. |
| Canonical frontend | Unit `6 passed`; lint `0 errors, 0 warnings`; typecheck and production build passed. |
| Browser qualification | All 15 canonical Playwright tests passed. |
| Deployment proofs | Isolated production and portfolio proofs passed; owned resources were removed afterward. |
| Security | Configured security regression passed; npm audits reported 0 vulnerabilities; locked Python pip-audit reported no known vulnerabilities; CI gitleaks passed. |
| CI | Final mandatory GitHub CI run was green for API, web, browser, containers, dependency audit, secrets, and retained legacy-web. |

## Intelligence and performance limits

The fresh retrieval proof indexed five fictional documents in five formats,
produced ten chunks and 768-wide Ollama embeddings, and reported Recall@5
`0.75` with retrieval p50/p95 `34.73/37.28 ms`. Five of seven answerable
questions selected expected evidence. This is below the registered Recall@5
target of `0.90`. The historical held-out Phase 2E.1 discrepancy remains
unchanged. The single bounded Groq request proved private connectivity only;
public inference and paid billing remained disabled.

## Deployment and migration prerequisites

Before any owner-approved hosted deployment: obtain a host and domain decision,
generate production-only secrets, configure TLS and private networks, take and
verify a backup, rehearse the migration against an isolated copy, schedule
maintenance, run `alembic upgrade head`, verify `/api/v1/ready`, confirm tenant
and inference restrictions, and retain a rollback/restore path. Use
[production.md](production.md), [recovery.md](recovery.md), and
[release-handoff.md](release-handoff.md). No infrastructure was purchased or
deployed for this candidate.

## Release decision

Core engineering and the local portfolio demonstration are **Accepted** within
the demonstrated scope. Restricted hosted deployment preparation is
**Conditional**. Unrestricted intelligence, live external business operations,
operational database migration, and actual public deployment are respectively
**Not accepted**, **Not authorized**, **Conditional/owner-controlled**, and
**Not authorized**.

Proposed pull request title: `chore: prepare ATLAS 2026.11.29 release candidate`

Proposed pull request body:

> Prepares the ATLAS release candidate from `feature/atlas-product-readiness`.
> Reconciles canonical frontend instructions, records the final capability and
> migration evidence, adds the reproducible handoff, and preserves all
> intelligence limitations. Backend, canonical frontend, browser, deployment,
> migration-rehearsal, security, and mandatory CI evidence are included. No
> external deployment, paid inference, public inference, live business effect,
> default-branch merge, release tag, or GitHub release is included.

The owner must review the final commit and CI run before merging, deploying, or
publishing any portfolio material.
