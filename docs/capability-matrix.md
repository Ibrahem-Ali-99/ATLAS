# ATLAS capability matrix

## ATLAS 2.0 release candidate

Status for `atlas-2.0.0-rc.1` on `feature/atlas-2-release`. A control in the
interface is not proof of an unrestricted production capability. Commercial
billing is sandbox-qualified. Unrestricted model intelligence remains unmet.

| Capability | Classification | Boundary |
| --- | --- | --- |
| Dashboard | Implemented and qualified | Canonical workspace overview and analytics routes. Representative browser coverage is in the canonical Playwright suite. |
| CRM | Implemented and qualified | Companies, contacts, leads, inquiries, interactions, and opportunities are tenant-scoped and covered by API regression plus representative browser flows. |
| Inbox | Implemented and qualified | Organization-scoped inbox, assignment, archive, and approval boundaries. Live customer messaging is not enabled. |
| Knowledge | Qualified within bounded deterministic scope | Ingestion, fingerprints, archive, and search are qualified. Connected embedding quality depends on the configured provider. |
| Assistant | Qualified within bounded deterministic scope | Routing, grounding, citations, refusal, and CRM context are qualified with deterministic providers. This is not unrestricted model quality. |
| Agent runs | Qualified within bounded deterministic scope | Runs pause for approval. Unrestricted autonomous execution is unsupported. |
| Intelligence Center | Qualified within bounded deterministic scope | Eight proactive detector families over stored records. Detection is rule-based, not a model-quality claim. |
| Automation Studio | Implemented and qualified | Nine executable templates, immutable published versions, durable runs, and approval-gated CRM mutations. External delivery and provider inference from a graph are unsupported. |
| Legacy workflows | Implemented and qualified | The earlier two-path workflow model remains. It is not the visual editor. |
| Approvals | Implemented and qualified | Admin decision, payload hash, and staff restriction. |
| Analytics | Implemented and qualified | Stored metrics and opportunity export. Currencies are not combined. Production-scale reporting was not measured. |
| Industry configuration | Implemented and qualified | Four packs: General Business, Professional Services, Real Estate, and Digital Agency. Packs do not auto-activate workflows. |
| Self-service onboarding | Implemented and qualified | Opt-in registration, verification, and workspace provisioning. Disabled by default for operational deployments. |
| Memberships | Implemented and qualified | Server-loaded membership, admin and staff roles, invitations, and revoked access. |
| Billing and entitlements | Sandbox-qualified | Plan state, usage ledger, and quota enforcement. No live Stripe charge. |
| Workspace administration | Implemented and qualified | Settings, members, suspension, and industry configuration for the signed-in workspace. |
| Platform administration | Implemented and qualified | Separate persisted operator role, directory, and audited suspend/restore. |
| Integrations | Provider-dependent | Adapters exist. Live email, WhatsApp, Google Calendar, n8n delivery, and paid inference are disabled by default. |
| Restricted visitor experience | Restricted | One fictional Harbor workspace, session expiry, and disabled public inference, billing, and external operations. Other industries are screenshot walkthroughs. |
| Deployment | Qualified within isolated proofs | Single-origin Compose for production-like and portfolio modes. No public host was created for this candidate. |
| Backup and recovery | Qualified within isolated proofs | Encrypted disposable backup and restore. This is not an enterprise RPO/RTO certification. |

## Historical matrix through 29 November 2026

The table below is the earlier candidate record. It is not the ATLAS 2.0
classification above. Later stage sections in this file remain part of the
historical evidence trail.

| Capability | Current status | Evidence and boundary |
| --- | --- | --- |
| Dashboard | Implemented and verified | Canonical workspace navigation and seeded overview/analytics browser cases in `apps/web-rebuild/e2e/release-gate.spec.ts` and `phase5-acceptance.spec.ts`; API analytics routes in `apps/api/app/api/v1/intelligence.py`. |
| CRM | Implemented with partial verification | Company, contact, lead, inquiry, interaction, opportunity, archive, restore, and conversion routes exist in `apps/api/app/api/v1/crm.py`; regression coverage is in `apps/api/tests/test_crm.py` and `test_crm_profile.py`. The final browser gate verifies representative CRM lifecycle states, not every field and failure permutation. |
| Companies | Implemented and verified | Create/read/update/archive/restore API paths and the canonical created-company persistence test. |
| Contacts | Implemented with partial verification | CRUD and organization-scoped routes are implemented and covered by backend authorization/CRM tests; no separate final browser proof covers every contact form state. |
| Leads | Implemented and verified for core lifecycle | Lead CRUD, conversion, interactions, scoring, and organization scoping are covered by CRM and business-integrity tests. |
| Lead scoring | Implemented, advisory, partially verified | Stored prediction and training/evaluation routes exist in `app/api/v1/intelligence.py`; scores do not authorize or execute business actions. Production-scale model quality was not measured. |
| Opportunities | Implemented and verified for representative lifecycle | CRUD, archive/restore, pipeline stages, analytics, and canonical CSV export are covered by `test_crm.py`, `test_analytics_reports.py`, and the browser release gate. |
| Tasks | Implemented with partial verification | Workflow and follow-up task persistence is covered by automation/workflow tests and the Phase 5 browser gate; broad scheduling and failure-state coverage is not claimed. |
| Inbox | Implemented with partial verification | Organization-scoped inbox, assignment, archive, contact/lead linking, CRM intake, drafts, and approval boundaries are implemented in `app/api/v1/inbox.py` and covered by inbox tests. Legacy visual coverage is historical. |
| Website chat | Implemented and restricted | Public widget routes store visitor conversations and enforce origin/session isolation; `test_webchat_handoff.py`, public-demo tests, and the canonical visitor browser proof cover the restricted path. Live customer messaging is not enabled. |
| Knowledge management | Implemented and deterministically verified | PDF/text ingestion, DOCX/CSV/Markdown probe coverage, fingerprints, structured metadata, archive/restore, replacement indexing, and search are covered by knowledge tests and the fresh Phase 5.1 retrieval report. |
| Assistant | Deterministically verified; provider-dependent | Routing, grounding, citations, refusal, CRM context, and approval boundaries are covered by assistant tests and canonical browser tests. The bounded Groq smoke call proves connectivity only; registered intelligence thresholds remain unmet. |
| Agent runs | Implemented with partial verification | Agent run persistence, events, proposals, pause/resume, and scoped tools exist in `app/api/v1/agents.py`; approval and security tests cover representative runs. Unrestricted autonomous execution is not supported. |
| Workflows | Implemented and verified for the supported two-path model | Draft, validate, activate/pause, matching/otherwise branches, preview, approval, task execution, and duplicate-action protection are covered by workflow tests and the canonical browser gate. |
| Automation Studio | Implemented for bounded executable nodes | Canonical React Flow editor, registry-driven palette, nine governed templates, durable runs, approval-gated CRM mutations, and design-only external nodes. Unrestricted graph execution remains unavailable. |
| Approvals | Implemented and verified | Admin approval/rejection, payload invalidation, execution boundaries, and staff restrictions are covered by `test_approvals.py`, business-integrity tests, and browser acceptance. |
| Analytics | Implemented and verified for stored metrics | Date ranges, comparisons, pipeline totals, campaign metrics, and opportunity CSV export are covered by `test_analytics_reports.py` and the browser gate. Currency totals are not combined. |
| Reporting | Implemented with partial verification | Analytics export is implemented; there is no claim of a separate enterprise reporting product or production-scale reporting benchmark. |
| Appointments | Implemented and verified for the ATLAS calendar path | Availability, approval, execution, cancellation, and export are covered by calendar/automation tests and the Phase 5 acceptance record. Google Calendar remains provider-dependent and was not requalified in this closure pass. |
| Payments and subscriptions | Implemented and verified in sandbox/test mode | Canonical plan comparison, persisted lifecycle state, scheduled downgrade/cancellation, feature matrix, usage ledger, idempotency, quota enforcement, and Stripe test-mode contracts are covered by `test_billing_stage32.py` and `stage32-billing.spec.ts`. No live charge or paid billing was enabled. |
| Integrations | Implemented with partial/provider-dependent verification | Credential encryption, enable/disable/revoke, email, WhatsApp, Google, n8n, chat, and embedding adapters exist. Connected provider evidence is historical and configuration-specific; live external operations remain disabled. |
| Memberships | Implemented and verified for core roles | Tenant membership lookup, admin/staff permissions, invitations, and object authorization are covered by identity, authorization, invitation, and browser tests. |
| Workspace administration | Implemented with partial verification | Organization settings, members, onboarding, provider status, and administrative controls exist; the final browser gate verifies representative settings/member views rather than every administrative permutation. |
| Public website | Implemented and locally verified | `/`, `/demo`, `/case-study`, and `/login` are served by `apps/web-rebuild` with independently developed positioning, four industry packs, and stored application screenshots. Isolated portfolio Docker proof remains Stage 6. No external publication occurred. |
| Portfolio visitor experience | Implemented and locally verified under restrictions | One interactive Harbor visitor (`harbor-visitor-*`) plus screenshot walkthroughs for Professional Services, Real Estate, and Digital Agency. Public inference, payments, email, campaigns, WhatsApp, Google Calendar, and n8n remain disabled. |
| Self-service registration | Implemented and verified | Opt-in registration, generic duplicate handling, Argon2 passwords, persistent throttling, and sandbox verification email are covered by `test_saas_onboarding_stage31.py` and the canonical browser flow. Disabled by default for operational deployments. |
| Email verification and recovery | Implemented and verified | Hashed, expiring, revocable one-time verification tokens; verified-login boundary; password-reset supersession; sandbox-only delivery. |
| Workspace provisioning | Implemented and verified | Atomic idempotent organization, admin membership, onboarding, agent configuration, free sandbox plan, and audit initialization; server-authorized tenant isolation. |
| SaaS onboarding | Implemented and verified | Canonical three-step registration-to-workspace flow with persisted company profile, bounded goals, and optional industry-pack selection in `apps/web-rebuild`. General Business remains the default. |

## Not accepted or not measured

- The registered intelligence thresholds are not met. Phase 2E.1 recorded 200
  attempted cases, 100 provider-blocked cases, factual accuracy `0.0483`, and
  citation precision/coverage `0`; the fresh Phase 5.1 probe reported Recall@5
  `0.75` against a registered target of `0.90`.
- Complete connected adversarial intelligence qualification, production-scale
  performance, formal penetration testing, enterprise certification, public
  deployment, and real external business operations were not measured or are
  not authorized.
- Provider-dependent features are qualified only for the specific deterministic,
  sandbox, local Ollama, or bounded private-provider evidence named in the
  linked records.
## Stage 1.6 integrated qualification

The integrated Stage 1.6 pack qualified the existing request interpretation,
retrieval/evidence, typed tools, calculations, proactive detectors, Assistant
investigation, approval proposals, visible execution, tenant isolation, and
analytics boundaries in a fresh fictional workspace. The 67-case frozen pack
and flagship journey passed; unrestricted intelligence quality and live
external operations remain outside the acceptance boundary.

## Stage 2.2 Automation Studio

| Capability | Status | Boundary |
| --- | --- | --- |
| Visual workflow design | Available | Canonical `apps/web-rebuild` editor with immutable graph versions |
| Durable workflow execution | Available for bounded nodes | Activated executable version, persisted runs/steps, worker recovery |
| CRM mutation nodes | Approval-gated | Exact operation payload hash; tenant-scoped CRM service |
| Event triggers | Available | New inquiry/lead, lead state change, scheduled, intelligence insight |
| External delivery/provider inference | Not available | Draft-only or unavailable; no public or paid operations |
| Arbitrary code/loops | Not available | Strict DAG validator and bounded step/causal limits |

## Stage 2.3 Automation Studio product acceptance

| Capability | Status | Boundary |
| --- | --- | --- |
| Governed template library | Available | Nine executable families with explicit setup, permissions, approvals, and limitations, including viewing coordination |
| Template configuration | Available | Allowlisted fields only; credential-shaped configuration rejected |
| Execution debugging | Available | Immutable pinned graph, persisted step input/output/error, attempts, and approval references |
| Run history filters | Available | Tenant-scoped server-side state and trigger filters with bounded polling |
| External actions and provider inference | Not available | Internal tasks/drafts only; no paid/public inference or live delivery |
| Stage 3.3 work | Implemented in sandbox qualification | Workspace administration, invitation revoke, workspace suspend/restore, restricted platform operators, parallel quota tests, and integrated resource-limit-to-upgrade coverage. Commercial billing remains sandbox-only. |
| Industry configuration | Implemented for Stage 4 | Versioned packs, preview/apply lifecycle, tenant-scoped typed CRM fields, bounded dashboard calculations, and four built-in packs: General Business, Professional Services, Real Estate, and Digital Agency. |

## Stage 5 product experience

| Capability | Status | Boundary |
| --- | --- | --- |
| Visual consistency | Improved in canonical client | Shared tokens, dashboard pack eyebrow, Intelligence lifecycle presentation, Studio template loading, site heading widths |
| Interactive visitor | One live Harbor workspace | Industry packs are documented on `/demo` with stored screenshots; extra visitor workspaces are not provisioned |
| Accessibility | Partial improvements | Focus names, wrapped public nav, documented Studio viewport limit; no WCAG certification |
