# ATLAS 2.0 Stage 5 — Product experience and portfolio presentation

Status date: 2026-12-03
Branch: `feature/atlas-2-product-experience`
Base: `01e6f77324a9b8881dc58fd9df2441fb159811dd`
Alembic head: `20261203_0066` (unchanged)

## Visual audit

UI1 remains `design-reference/ATLAS Workspace Overview.zip` (extracted under
`design-reference/figma-original/`). The canonical client is
`apps/web-rebuild`. The archive is a visual reference only; hardcoded Harbor
prototype records are not imported. Live inspection used Playwright against
the disposable e2e application; there is no separate browser MCP in this
environment.

Prioritized findings and corrections:

| Priority | Finding | Correction |
| --- | --- | --- |
| P0 | Public site still read as a Harbor-only product | Independently developed positioning; four industry packs; fictional-data labels |
| P0 | Dashboard claimed “five stages” regardless of pack | Stage count comes from stored pipeline; opportunity wording |
| P1 | Industry metrics mixed with generic counts | Separate industry metric row; skip duplicate inquiry count |
| P1 | Intelligence cards hid lifecycle and supporting records | Lifecycle badge, entity labels, “why it matters” |
| P1 | Studio template copy still said “six” templates | Count from server registry; loading copy until the registry arrives |
| P1 | React Flow parent height warning | Explicit 620px canvas height |
| P1 | Site nav hid product links at 980px | Wrapped header/nav instead of hiding |
| P1 | Demo and case-study titles inherited the 11-character hero width | Hero-only constraint; prose titles up to 22 characters |
| P2 | Knowledge/CRM empty states were filter-oriented | Distinct empty vs filtered copy and a primary next action |
| P2 | Getting started stayed after completion | Hidden when every step is done |
| P2 | Studio on a phone-width canvas | Documented laptop/desktop limitation |
| P2 | Profile and workspace settings opened the same section | Profile opens Account; workspace settings open Organization |

## Interactive visitor experience

The live visitor path remains one Harbor & Co. organization (`harbor-visitor-*`).
Supporting three industry workspaces in that path would duplicate provisioning
and cleanup. Professional Services, Real Estate, and Digital Agency are
presented as screenshot walkthroughs on `/demo` using stored qualification
captures. Public inference, live messaging, and checkout stay refused.

## Showcase journeys

1. **Professional Services** — inquiry, qualification, proposal, onboarding
   approval, insight. Won is not delivery.
2. **Real Estate** — property inquiry, preferences, qualification, viewing
   coordination task, pipeline, metrics. Viewing tasks are not calendar bookings.
3. **Digital Agency** — project inquiry, budget, proposal, approved onboarding,
   persisted task, insight. Won is not delivery.

## Performance

Local Playwright `page.goto` timings (Chromium, disposable e2e API, n=1):

| Route | Time |
| --- | --- |
| `/site` | 650 ms |
| `/demo` | 91 ms |
| `/login` | 148 ms |

Method: `Date.now()` around `page.goto` in `e2e/stage5-product-experience.spec.ts`.
These are not hosted production measurements. No cross-workspace cache was added.
Hero LCP image on `/site` uses `priority` so the first product shot is eager.

## Screenshots

Stored under `docs/evidence/stage-5/` from the canonical Playwright run. Earlier
Stage 3 and Stage 4 captures were not overwritten.

## Proposed Stage 6 showcase sequence

1. Product landing (`product-landing.png`)
2. Demo walkthroughs (`demo-walkthroughs.png`)
3. Sign-in (`sign-in.png`)
4. Workspace dashboard (`workspace-dashboard.png`)
5. CRM (`crm-pipeline.png`)
6. Assistant grounded reply (`assistant.png`)
7. Intelligence Center (`intelligence-center.png`)
8. Automation Studio templates and editor (`automation-studio.png`, `automation-studio-editor.png`)
9. Approvals (`approvals.png`)
10. Industry settings (`workspace-settings.png`)
11. Billing sandbox (`billing-usage.png`)
12. Platform operator surface (`platform-administration.png`)
13. Technical case study (`case-study.png`)

Do not record the final showcase video in Stage 5.

## Remaining limitations

- No formal accessibility assessment or WCAG claim.
- Automation Studio editing is not a supported phone-width workflow.
- Unrestricted intelligence quality targets remain unmet.
- Isolated production and portfolio proofs for the ATLAS 2.0 candidate are recorded in `docs/atlas-2-release.md`.
