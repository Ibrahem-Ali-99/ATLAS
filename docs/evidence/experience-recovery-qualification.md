# Experience recovery — release qualification

**Status:** Approved for GitHub Pages publication (2026-12-18).  
**Public showcase:** [https://ibrahem-ali-99.github.io/ATLAS/](https://ibrahem-ali-99.github.io/ATLAS/)

## Fixture dataset

| Item | Value |
| --- | --- |
| Organization | Summit Lane Group (`atlas-demo`) |
| Recorded GET responses | **56** |
| `validate_showcase_fixture` | Pass (SHA-256 in `showcase/fixtures/manifest.json`) |
| Providers in recording | `double` LLM/embeddings, sandbox email/billing |

## Verification (release gate)

| Check | Result |
| --- | --- |
| `npm run build:showcase --prefix apps/web-rebuild` | Pass |
| `npm run test:showcase` | Pass |
| `npm run e2e:showcase` (Playwright) | **26/26** |
| `npm run test:unit --prefix apps/web-rebuild` | **67/67** |
| `analytics-phase6.spec.ts` (isolated E2E) | **1 passed** |
| `approvals-phase42.spec.ts` (isolated E2E) | **2 passed**, **1 skipped** without `ATLAS_INBOX_WEBHOOK_SECRET` |
| `validate_showcase_fixture` | OK |
| Portfolio captures | `npm run capture:showcase-screenshots` → `public/portfolio/` and `docs/evidence/showcase-screenshots/` |

### Approvals E2E count (reconciled)

`approvals-phase42.spec.ts` defines **three** tests, not four.

1. **Inbox reply → approve → execute → deliver** — skipped when `ATLAS_INBOX_WEBHOOK_SECRET` is unset (signed inbound webhook required).
2. **Directory filters, inspection, rejection, conflicts** — runs against disposable Northwind data; **passed** after workspace default-org fix.
3. **Switching workspace clears directory/inspector** — **passed** after the same fix.

Default CI/local E2E without the webhook secret: **2 passed, 1 skipped, 0 failed**. With the secret set, all **3** run.

Earlier narrative that mixed “3/4 passed” with “two skips” double-counted the single gated inbox test.

## Experience recovery scope

Unified **Overview (Concept C v2)** module shell (`ModuleHeading`, metric strips, `module-recovery` CSS) across Campaigns, Approvals, Analytics, Executions, Monitoring, Agent Runs, Workflows, Integrations, Settings, Intelligence, Automation Studio, and related showcase copy. Workspace default membership no longer silently selects Summit Lane in generic signed-in sessions (showcase/`PREFER_FLAGSHIP` unchanged).

## Remaining limitations

- GitHub Pages: static fixture replay only — no live API, database, or paid inference.
- Assistant answers and Intelligence findings on Pages are **recorded snapshot data**, labeled where curated.
- Session-local approve/reject and new messages reset with **Reset session** or reload.
- Full inbox delivery E2E requires `ATLAS_INBOX_WEBHOOK_SECRET` on the disposable API process.
- Full default Playwright suite (`playwright.config.ts`) is not repeated here; targeted release blockers above were cleared.