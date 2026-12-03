# ATLAS 2.0 Stage 4.1 — Industry Configuration and Professional Services

Status date: 2026-12-03
Branch: `feature/atlas-2-industry-solutions`
Base: `df7553c059cc6777c2db52554d1218ffd797332f`

## Delivered

Stage 4.1 adds a reusable, server-owned industry configuration architecture
and one complete Professional Services pack. It does not create separate
industry applications. Real Estate and Digital Agency packs are out of scope.

An industry pack is versioned declarative configuration: identity, pipeline
stages, typed custom fields, recommended Automation Studio templates,
Intelligence Center detector settings, dashboard metric definitions,
knowledge guidance, onboarding checklist, terminology, capabilities, and
limitations. Packs live in `apps/api/app/domains/industry/catalog.py`. Tenant
state is stored in `organization_industry_state` and
`industry_application_events`. Built-in pack changes do not overwrite a
workspace that already customized a conflicting pipeline.

## Pack contract

| Field | Rule |
| --- | --- |
| `id` | Stable identifier (`general-business`, `professional-services`) |
| `version` | Major.minor string recorded on the workspace |
| `pipeline` | Stage keys, labels, positions, optional probability |
| `fields` | Typed definitions; `native=true` documents existing CRM columns |
| `automation_templates` | Catalog ids only; nothing is activated on apply |
| `detector_settings` | Threshold overlays for existing detectors |
| `dashboard_metrics` | Calculation, window, missing-data behavior |

Unknown pack ids return `unknown_industry_pack`. Mismatched versions return
`invalid_pack_version`. Pipeline mismatches return `industry_pack_conflict`
and leave existing stages unchanged.

## Application lifecycle

1. Preview (`POST .../industry/preview`) reports conflicts and idempotency.
2. Apply during new workspace provisioning is transactional with organization
   creation (`commit=False` until the provisioning transaction commits).
3. Re-applying the same pack version is idempotent when there is no conflict.
4. Existing workspaces are not migrated automatically. General Business remains
   the default for new workspaces that omit `industry_pack_id`.

## Professional Services pack 1.0

Pipeline: New inquiry, Qualified, Discovery consultation, Proposal
preparation, Proposal sent, Negotiation, Won, Lost. Won and lost keep existing
closed-opportunity semantics.

### Native versus pack fields

| Entity | Native CRM columns reused | Pack extensions |
| --- | --- | --- |
| Lead | `source` | requested_service, estimated_budget, desired_start_date, urgency, qualification_status |
| Opportunity | `expected_close_date`, `value`, `currency`, `stage` | service_category, engagement_type, proposal_status, expected_start_date, next_consultation_date |
| Company | `industry` | company_size, client_category |

Values are validated server-side. Secret-shaped strings are rejected.

### Executable automations

Recommended templates remain inactive until an administrator instantiates,
publishes, and activates them:

| Template | Trigger | Effect |
| --- | --- | --- |
| `inquiry-review` | New inquiry | Internal review task; approvals preserved |
| `qualified-lead-follow-up` | Lead state change to qualified | Internal follow-up task |
| `overdue-opportunity-follow-up` | Overdue follow-up condition | Internal task; duplicate effects avoided by runtime |
| `client-onboarding-checklist` | Manual | Human approval then onboarding task |

No external communications are sent.

### Intelligence Center

Existing detectors are reused. The pack sets `inquiry_response_hours`,
`stalled_opportunity_days`, `follow_up_inactivity_days`, and
`approval_wait_hours`. Insights originate from persisted inquiries, leads,
opportunities, approvals, and tasks.

### Dashboard metrics

Open inquiries, qualified leads, consultations scheduled, proposals awaiting
response, open pipeline value (by currency, not labeled revenue), won
opportunities, overdue follow-up tasks, active onboarding tasks, and
lead-to-opportunity conversion (null when there are no leads).

## Operator revocation

`is_platform_operator` treats a persisted `platform_operators` row as
authoritative. If `revoked_at` is set, the user is not an operator even when
the email remains in `ATLAS_PLATFORM_OPERATOR_EMAILS`. Safe revocation:

1. Revoke the persisted grant.
2. Remove the email from `ATLAS_PLATFORM_OPERATOR_EMAILS` so a new database
   without that row does not bootstrap the grant again.
3. Confirm `/api/v1/platform/overview` returns 403.

## Standalone reproduction

1. Continue from `feature/atlas-2-industry-solutions`.
2. From `apps/api`, run `uv run alembic upgrade head` (head `20261203_0066`).
3. Ordinary onboarding still creates General Business unless Professional
   Services is selected.
4. Optional fictional workspace (not used by self-service unless this script
   is run): `uv run python -m app.scripts.seed_professional_services`.
5. Use deterministic providers (`double`) and sandbox billing. No paid
   credentials are required for the core journey.

## Security boundaries

Industry packs are configuration. They do not bypass membership,
suspension, entitlements, provider restrictions, visitor restrictions, or
approvals. Cross-tenant field reads return 403/404. Repeated apply is
idempotent. Malicious labels are bounded by pack schema length limits.

## Qualification results

| Gate | Result |
| --- | --- |
| Backend regression | `671 passed, 4 skipped` |
| Stage 4.1 industry tests | Catalog, apply/idempotency, pipeline conflict, fields, tenant isolation, unknown pack/version, no auto-activate, operator revocation, suspend, default General Business, journey execution, local performance |
| Ruff / format / mypy | Passed (`250` mypy source files) |
| Evaluation contracts | `10 passed` (`PYTHONPATH=.`) |
| Canonical frontend unit tests | `6 passed` |
| Lint / typecheck / production build | Passed |
| Canonical Playwright | `26 passed` (retained 25-test baseline plus Stage 4.1 industry journey) |
| Migration | Disposable e2e and pytest databases upgraded through `20261203_0066` |
| Local performance | Preview+dashboard n=12 p50 `21.5 ms` p95 `25.6 ms`; pack apply `26.4 ms` |

Isolated production/portfolio Docker proofs were not repeated locally in this pass; schema change `20261203_0066` is covered by disposable migration tests and GitHub container jobs.

## Remaining limitations

- Real Estate and Digital Agency packs are not implemented.
- Packs are not a public marketplace or unrestricted schema designer.
- Opportunities are not a project-management system.
- Conversion is omitted when no leads exist; pipeline value is not revenue.
- Existing customized pipelines must be resolved explicitly; they are not
  auto-migrated.
