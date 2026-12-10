# Engineering showcase design

**Status:** Approved 2026-12-10  
**Branch:** `feature/engineering-showcase` from `fix/product-quality-and-reliability` @ `098a8964`

## Goal

Publish a zero-cost GitHub Pages interactive application that demonstrates ATLAS engineering depth using recorded Summit Lane (`atlas-demo`) deterministic fixtures and browser-local simulations.

## Non-goals

- Replacing portfolio Compose or live visitor sessions
- Paid inference or hosted API on Pages
- Modifying `apps/web` legacy client

## Architecture

- **Recorder:** `apps/api/app/scripts/record_showcase_fixture.py`
- **Fixtures:** `showcase/fixtures/{snapshot,manifest,api-inventory}.json`
- **Runtime:** `apps/web-rebuild/src/showcase/*` gated by `NEXT_PUBLIC_SHOWCASE_MODE`
- **Build:** `apps/web-rebuild/showcase/build.mjs` → static export with `basePath` `/ATLAS`
- **CI:** `.github/workflows/showcase-pages.yml` (manual deploy only)

## Scenarios

| ID | Content | Source |
| --- | --- | --- |
| A | Grounded assistant thread + knowledge | Recorded conversation + documents |
| B | Business tools / CRM | Recorded org payloads + tool registry (23) |
| C | Approvals | Pending rows + simulated approve/reject |
| D | Automation Studio | Recorded registry/workflows |
| E | CRM + Intelligence | Recorded companies/leads/insights |
| F | Governance | Banner + state reset; CI/tests |

Agent run list may be empty in a given recording; UI still documents the architecture on the case study.

## Evidence policy

No 97.3% Recall@5; use documented metrics only (`docs/evidence/recall-benchmark-investigation.md`).