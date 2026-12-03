# ATLAS 2.0 Stage 4 — Industry Solutions

Status date: 2026-12-03
Branch: `feature/atlas-2-industry-solutions`
Alembic head: `20261203_0066` (unchanged in Stage 4.2)

## Delivered

Stage 4 adds a reusable, server-owned industry configuration architecture and
three complete industry packs on top of General Business. It does not create
separate industry applications. Packs are declarative configuration applied to
the existing CRM, Automation Studio, Intelligence Center, knowledge, and
dashboard surfaces.

Stage 4.1 delivered the engine and Professional Services. Stage 4.2 adds Real
Estate and Digital Agency through the same registry, a bounded dashboard
calculation catalog, one additional viewing-coordination template, optional
fictional workspaces, integrated journeys, and cross-industry isolation proofs.

## Pack inventory

| Pack | Version | Purpose |
| --- | --- | --- |
| `general-business` | 1.0 | Default compatible workspace. No industry custom fields. |
| `professional-services` | 1.0 | Advisory inquiry through proposal and engagement onboarding. |
| `real-estate` | 1.0 | Property advisory inquiry, qualification, viewing coordination, offer follow-up. |
| `digital-agency` | 1.0 | Project inquiry, discovery, proposal, and client onboarding. |

Packs live in `apps/api/app/domains/industry/catalog.py`. Tenant state is
`organization_industry_state` and `industry_application_events`. Custom field
definitions and values stay tenant-scoped.

## Pack contract

| Field | Rule |
| --- | --- |
| `id` | Stable identifier from the four built-in packs |
| `version` | Major.minor string recorded on the workspace |
| `pipeline` | Stage keys, labels, positions, optional probability; won/lost preserved |
| `fields` | Typed definitions; `native=true` documents existing CRM columns |
| `automation_templates` | Catalog ids only; nothing is activated on apply |
| `detector_settings` | Threshold overlays for existing detectors |
| `dashboard_metrics` | `calculation_type` from a closed registry, window, missing-data behavior |

Unknown pack ids return `unknown_industry_pack`. Mismatched versions return
`invalid_pack_version`. Pipeline mismatches return `industry_pack_conflict`
and leave existing stages unchanged. Incompatible pack switching is not
supported: a workspace that already has a different pipeline cannot apply
another pack without resolving that conflict explicitly.

## Dashboard calculation registry

Supported `calculation_type` values:

| Type | Source |
| --- | --- |
| `inquiry_count` | Inquiry rows for the organization |
| `qualified_lead_count` | Non-archived leads with status `qualified` |
| `open_stage_count` | Non-archived opportunities in `stage_key` |
| `won_count` | Opportunities in stage `won` |
| `open_pipeline_value` | Sum of `opportunity.value` by currency excluding won/lost |
| `overdue_task_count` | Incomplete workflow tasks with `due_at` in the past |
| `onboarding_task_count` | Incomplete tasks whose title contains `onboarding` |
| `lead_opportunity_conversion` | Distinct leads with an opportunity divided by non-archived leads; null when there are no leads |

There is no arbitrary SQL, user-defined formula, or unrestricted field
expression. Pipeline amounts are never labeled revenue.

## Application lifecycle

1. Preview (`POST .../industry/preview`) reports conflicts and idempotency.
2. Apply during new workspace provisioning is transactional with organization
   creation (`commit=False` until the provisioning transaction commits).
3. Re-applying the same pack version is idempotent when there is no conflict.
4. Existing workspaces are not migrated automatically. General Business remains
   the default for new workspaces that omit `industry_pack_id`.
5. Applying a pack never instantiates or activates workflows.

## Professional Services pack 1.0

Pipeline: New inquiry, Qualified, Discovery consultation, Proposal
preparation, Proposal sent, Negotiation, Won, Lost.

Native CRM columns reused: lead `source`; opportunity `expected_close_date`,
`value`, `currency`, `stage`; company `industry`. Pack extensions include
requested service, estimated budget, urgency, engagement type, and proposal
status.

Recommended templates: `inquiry-review`, `qualified-lead-follow-up`,
`overdue-opportunity-follow-up`, `client-onboarding-checklist`.

## Real Estate pack 1.0

The pack represents a property advisory or brokerage, not a listing
marketplace, property-management system, or ownership register.

Pipeline: New inquiry, Qualified buyer or tenant, Property matching, Viewing
scheduled, Viewing completed, Offer or negotiation, Won, Lost. Won means the
opportunity closed, not that a legal sale completed.

| Entity | Native CRM columns reused | Pack extensions |
| --- | --- | --- |
| Lead | `source` | inquiry_type, property_type, preferred_location, budget_min, budget_max, bedrooms, desired_move_in_date, qualification_status, viewing_preference |
| Opportunity | `expected_close_date`, `value`, `currency`, `stage` | property_reference, viewing_status, next_viewing_date, offer_status, transaction_category |

Budget lower bound cannot exceed upper bound. `property_reference` is a
free-text label, not availability. `next_viewing_date` is a requested date, not
a confirmed ATLAS appointment or live calendar booking.

Recommended templates: `inquiry-review`, `qualified-lead-follow-up`,
`viewing-coordination-task`, `overdue-opportunity-follow-up`.
`viewing-coordination-task` creates an internal task after a lead becomes
qualified. It does not book an appointment.

Dashboard metrics: open property inquiries, qualified leads, opportunities in
`viewing_scheduled`, opportunities in `offer_negotiation`, open pipeline value,
won opportunities, overdue follow-up tasks.

Knowledge guidance covers inquiry procedures, viewing coordination, agency
policies, buyer qualification, FAQs, and internal follow-up. Documents are
fictional internal guidance, not legal advice or contracts.

Optional fixture: `uv run python -m app.scripts.seed_real_estate`
(Oakline Property Advisors). Ordinary onboarding does not insert this data.

## Digital Agency pack 1.0

The pack represents client acquisition and account onboarding for a digital
services agency. It is not a project-management, time-tracking, or accounting
platform. Winning an opportunity is not project delivery.

Pipeline: New project inquiry, Qualified, Discovery, Scope preparation,
Proposal sent, Contract negotiation, Won, Lost.

| Entity | Native CRM columns reused | Pack extensions |
| --- | --- | --- |
| Lead | `source` | requested_service, project_type, estimated_budget, desired_launch_date, existing_website, urgency, qualification_status |
| Opportunity | `expected_close_date`, `value`, `currency`, `stage` | engagement_type, service_package, scope_status, proposal_status, expected_kickoff_date, client_onboarding_status |
| Company | `industry` | company_size, client_category, account_type |

Custom fields reject credential-shaped values. Do not store website passwords
or API keys.

Recommended templates: `inquiry-review`, `qualified-lead-follow-up`,
`overdue-opportunity-follow-up`, `client-onboarding-checklist`. Onboarding
remains behind human approval.

Dashboard metrics: open project inquiries, qualified leads, proposals in
`proposal_sent`, open pipeline value, won opportunities, overdue follow-up
tasks, pending onboarding tasks, lead-to-opportunity conversion.

Optional fixture: `uv run python -m app.scripts.seed_digital_agency`
(Pixelwright Studio).

## Executable automation inventory

| Template | Trigger | Effect |
| --- | --- | --- |
| `inquiry-review` | New inquiry | Internal review task |
| `lead-approval` | New lead | Approval then owner assignment |
| `scheduled-pipeline-review` | Schedule | Internal pipeline review task |
| `qualified-lead-follow-up` | Lead qualified | Internal follow-up task |
| `overdue-opportunity-follow-up` | Overdue insight | Internal follow-up task |
| `client-onboarding-checklist` | Manual | Human approval then onboarding task |
| `viewing-coordination-task` | Lead qualified | Internal viewing-coordination task (not a calendar booking) |
| `workflow-failure-investigation` | Insight | Internal investigation task |
| `approval-escalation` | Insight | Internal escalation task |

Live email, WhatsApp, calendar, and payment operations remain disabled.
Repeated runs do not duplicate consequential effects beyond existing Studio
idempotency. Packs never auto-activate workflows.

## Intelligence Center

Existing detector families are reused. Packs overlay
`inquiry_response_hours`, `stalled_opportunity_days`,
`follow_up_inactivity_days`, and `approval_wait_hours` when no detector
config exists yet. Insights originate from persisted inquiries, leads,
opportunities, approvals, and tasks. Viewing-specific wording is used only
when the opportunity stage or viewing fields support it. There is no property
valuation or delivery-risk prediction model.

## Cross-industry isolation

Field definitions and values are organization-scoped. Real Estate keys such as
`inquiry_type` do not appear on Digital Agency or Professional Services
workspaces. Dashboard calculations query only the authorized organization.
Recommended templates are catalog documents instantiated per tenant.
Knowledge guidance does not change document authorization. A user with two
memberships must address each organization id; records are not readable across
tenants. Workspace switching in the client reloads catalog-driven fields,
pipeline labels, and metrics from the selected organization.

## Security and entitlements

Industry packs do not bypass membership, suspension, visitor restrictions,
seat/storage/workflow quotas, intelligence request accounting, provider
restrictions, or human approval. Administrator-only apply remains in place.
Revoked platform operators stay revoked even when the bootstrap email list
still contains their address. Secret-shaped custom field values are rejected.

## Standalone reproduction

1. Continue from `feature/atlas-2-industry-solutions`.
2. From `apps/api`, run `uv run alembic upgrade head` (head `20261203_0066`).
3. Use deterministic providers (`double`) and sandbox billing.
4. Ordinary onboarding creates General Business unless another pack is selected.
5. Optional fixtures (not used by self-service unless these scripts run):
   - `uv run python -m app.scripts.seed_professional_services`
   - `uv run python -m app.scripts.seed_real_estate`
   - `uv run python -m app.scripts.seed_digital_agency`

No paid credentials are required for the deterministic core journeys. Do not
run the optional fixtures against production or public demo.

## Remaining limitations

- Packs are not a public marketplace or unrestricted schema designer.
- Incompatible pack switching is not supported.
- Real Estate is not a property inventory, marketplace, or legal closing system.
- Digital Agency is not project delivery, timesheets, or revenue accounting.
- Requested viewing dates are not confirmed appointments; live calendar booking
  remains disabled.
- Pipeline value is not transaction revenue.
- Isolated production/portfolio Docker proofs were not repeated in Stage 4.2;
  schema was unchanged from Stage 4.1 (`20261203_0066`).
