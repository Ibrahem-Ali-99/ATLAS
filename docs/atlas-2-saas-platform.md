# ATLAS 2.0 Stage 3 — Self-Service SaaS and Subscription Lifecycle

Status date: 2026-12-01
Branch: `feature/atlas-2-saas-platform`
Base: `8ea545e2c97fc8a9d3a67b3204ef6e1bd9fa70cc`

## Delivered

Stage 3.1 adds a real, server-authoritative account and workspace lifecycle:

- Opt-in registration with Argon2 password hashing, generic duplicate-account responses, persistent flow throttling, and sandbox verification email delivery.
- Hashed, expiring, revocable, one-time email verification tokens. Correct-password login and workspace creation require a verified email.
- Password-reset token supersession and invitation email delivery through the existing sandbox transport. Invitation tokens are not returned in non-test environments.
- Atomic, idempotent workspace provisioning with an admin membership, onboarding setup, agent configuration, free sandbox subscription, and audit events.
- A canonical three-step onboarding experience for company profile, locale/goals, review, and initialized workspace access.
- Server-side membership isolation for multiple workspaces and visitor restrictions on account and workspace creation.
- A disposable browser proof covering registration, verification, onboarding, screenshots, initialized workspace navigation, and teardown.

Registration remains disabled by default in `.env.example` and operational `.env`; it is enabled only in disposable test/e2e environments. Paid billing, public inference, live external delivery, and public deployment remain disabled.

## Qualification evidence

| Gate | Result | Actual result |
| --- | --- | --- |
| Backend regression | Pass | `631 passed, 4 skipped, 0 failed` on isolated `atlas_test`; skips are explicit Ollama/final-evaluation/live-provider opt-ins. |
| Stage 3.1 backend scenarios | Pass | `16 passed`; registration, verification, expiry, resend, duplicate privacy, CSRF, atomic provisioning, idempotency, onboarding persistence, isolation, visitor restriction, and sandbox invitation delivery. |
| Backend Ruff | Pass | `ruff check app tests`: all checks passed. |
| Backend formatting | Pass | `ruff format --check app tests`: all files formatted after the final remediation. |
| Backend mypy | Pass | `Success: no issues found in 235 source files`. |
| Migration | Pass | `2 passed`; disposable migration database only. Repository head: `20261130_0063`. |
| Canonical frontend lint | Pass | `npm run lint` passed with no reported errors. |
| Canonical frontend unit tests | Pass | `6 passed, 0 failed, 0 skipped`. |
| Canonical frontend typecheck | Pass | `npm run typecheck` passed. |
| Canonical frontend build | Pass | `next build` passed; `/register` and `/verify-email` generated. |
| Canonical Playwright | Pass | `19 passed, 0 failed`; includes the new self-service browser flow and all existing canonical release gates. |
| Configuration contracts | Pass | Compose config passed for development, staging, production, and portfolio; isolated contracts passed staging `3`, production `10`, portfolio `12`. |
| PostgreSQL/pgvector | Pass | `atlas-postgres-1` healthy; PostgreSQL `17.11`; `pg_isready` and metadata query passed on host port `5434`. |
| JavaScript dependency audit | Pass | `npm audit --audit-level=high`: `0 vulnerabilities`. |
| Python dependency audit | Pass | Locked strict hash-verified `pip-audit`: `No known vulnerabilities found`. |
| Credential scan | Pass | GitHub CI run `81` used pinned Gitleaks `v8.30.1` and completed with no leaks after the disposable fixture allowlist correction. |
| Isolated deployment proof | Pass | Disposable e2e database and API/web process completed migration, health, authentication, verification email, onboarding, workspace initialization, and teardown. |
| GitHub CI | Pass | [Run 81](https://github.com/Ibrahem-Ali-99/ATLAS/actions/runs/46626682332) for commit `534b28869358f659ff4883115cb57184d7f00742` completed successfully; API, canonical web, browser, containers, dependency-audit, secrets, and retained legacy-web all passed. |

## Defect remediation

One genuine regression was found during qualification: the new onboarding completion prerequisites rejected a legacy seeded-workspace workflow test. The boundary was corrected so self-service workspaces require the new profile/team/goals fields, while legacy seeded workspaces remain resumable. No test was weakened.

The browser proof initially used `example.test`, which Pydantic correctly rejects as a reserved email domain; the fixture was changed to `example.com`. The verification-token parser was tightened to URL-safe token characters, and the proof then passed.

CI then exposed two genuine qualification findings: `cross-spawn` was upgraded from vulnerable `7.0.6` to `7.1.2` in the canonical lockfile, and the exact fictional browser-test credential was documented in the existing narrow Gitleaks placeholder allowlist. The final dependency and credential scans passed; no scanner was disabled.

Generated `.next-e2e-rebuild` TypeScript references and four pre-existing portfolio intelligence screenshots were restored after browser execution. No portfolio media, backups, credentials, Harbor data, operational database, or unrelated project was changed.

## Security and lifecycle boundaries

The API remains the authorization boundary: a path organization id is never trusted without a membership lookup, idempotency keys are required for provisioning, CSRF is required for cookie-authenticated writes, verification/reset tokens are stored as hashes, and sensitive flow responses avoid account enumeration. Verification email links use the first configured local/private frontend origin and sandbox delivery in qualification.

## Stage 3.2 — Subscription Lifecycle, Entitlements and Usage Metering

Stage 3.2 is implemented on top of the Stage 3.1 workspace lifecycle. The
server is authoritative for persisted plan state, effective entitlements,
period boundaries, usage reservations, and provider-event ordering:

- `OrganizationSubscription` now persists cancellation, scheduled plan and
  interval changes, pending checkout state, usage periods, and the latest
  provider event marker.
- `billing_usage_ledger` records idempotent reserved/completed/released usage
  events with logical operation identifiers, period bounds, provenance, and
  positive-quantity constraints.
- Seats are consumed on invitation acceptance, storage excludes archived and
  failed documents, workflow-definition allowances are separate from the
  bounded concurrent-execution safeguard, and Assistant/agent logical
  requests cannot double-count operational traces.
- Sandbox upgrades apply immediately; downgrades and interval changes are
  scheduled at period end. Cancellation/resume is persisted and provider
  webhook reconciliation ignores stale events.
- The canonical Billing workspace now renders plan comparison, usage and
  remaining allowances, feature restrictions, pending/scheduled state, and
  sandbox lifecycle controls. The browser harness pins billing to sandbox
  mode, so no paid billing or live provider call is part of qualification.

### Stage 3.2 qualification evidence

| Gate | Result | Actual result |
| --- | --- | --- |
| Complete backend regression | Pass | `639 passed, 4 skipped, 0 failed` from `643` collected tests on disposable `atlas_test`; skips are explicit connected ATLAS 2.0/Ollama/final-evaluation/live-provider opt-ins. |
| Stage 3.2 billing scenarios | Pass | `8 passed`; idempotent logical metering, reservation release/replay, quota enforcement, feature matrix, unified workflow allowance, storage accounting, seat acceptance, and sandbox lifecycle. |
| Alembic migration | Pass | `2 passed`; isolated migration database upgraded/downgraded/re-upgraded. Head: `20261201_0064`. |
| Backend static analysis | Pass | Ruff check passed; `331 files already formatted`; mypy reported no issues across `235` source files. |
| Canonical frontend | Pass | Lint, typecheck, and production build passed; unit suite `6 passed, 0 failed`. |
| Canonical Playwright | Pass | `20 passed, 0 failed`; includes Stage 3.2 plan/usage/sandbox upgrade-downgrade-cancel-resume reload proof and the existing release/onboarding/visitor gates. |
| Environment contracts | Pass | Development/staging/production/portfolio Compose config passed; isolated contract suites passed staging `3`, production `10`, portfolio `12`. |
| Dependency/security checks | Pass | npm audit found `0 vulnerabilities`; Python pip-audit found no known vulnerabilities. Manual tracked-source scan found only the fictional `sk_live_disposable` test fixture; pinned Gitleaks remains a GitHub CI gate. |
| Isolated container deployment | Pass | `atlas-prod-stack-proof` used disposable volumes and an explicit private network; compose, migrations, health, HTTPS/public route smoke, anonymous isolation, private-service publication, API/web restart recovery, and teardown passed. Live project markers were unchanged and only proof volumes were removed. |

### Stage 3.2 defects corrected

Qualification corrected the persisted subscription/usage model and its call
sites rather than weakening acceptance criteria. It also corrected the
one-time verification effect replay found by the browser suite, restored the
explicit live-customer-messaging safeguard in Billing, pinned E2E billing to
the sandbox provider, and hardened the isolated deployment proof against the
host's exhausted default Docker address pool. No Assistant or RAG algorithm
was modified, no live external operation was enabled, and no portfolio,
Harbor, operational, backup, credential, or unrelated project data was
changed.

Stage 3.2 is **accepted within the bounded private sandbox qualification
scope**. Real payment collection, paid billing, public inference, live
external delivery, public deployment, and Stage 3.3 remain outside this
qualification.

## Stage 3.3 — SaaS administration, lifecycle integrity, and integrated acceptance

Stage 3.3 extends the qualified Stage 3.1 and 3.2 surfaces. It does not
replace billing, authentication, Assistant, RAG, or Automation Studio.

Workspace administration now exposes locale, currency, subscription/usage
restrictions, invitation cancel, and a bounded audit activity view. Membership
lifecycle adds explicit invitation revocation (`revoked_at`) instead of marking
superseded invitations as accepted. Seat consumption remains on acceptance and
is checked against the locked subscription before the membership row is
inserted.

Workspace lifecycle is `active` or `suspended`. Permanent deletion is
unsupported. Suspension blocks authenticated writes, invitations, knowledge
ingestion, Assistant requests, new automation, scheduled/event dispatch, and
Intelligence Center detection. GET reads, leave, and billing cancel/resume
remain available. Restoration does not change the subscription. In-progress
runs are not reversed.

Platform operators are persisted in `platform_operators` and may also be
bootstrapped from `ATLAS_PLATFORM_OPERATOR_EMAILS` for existing accounts.
Creating a workspace, changing a plan, or editing a route cannot grant this
role. Operator HTTP lives under `/api/v1/platform/*` and is authorized
independently of organization membership. Operators see aggregate metrics,
a bounded organization directory, usage/restriction diagnostics, health
classified as healthy/degraded/unavailable/disabled/unknown, and
suspend/restore with a required reason. Actions persist in
`platform_admin_events`. Operators cannot impersonate customers, retrieve
documents, conversations, or credentials, or execute SQL.

Sandbox billing periods remain fixed 30-day and 365-day durations. Product
allowances remain UTC calendar-month windows independent of billing interval.
Those sandbox durations are not Stripe-authoritative renewal dates.

Parallel quota tests use independent SQLAlchemy sessions and a two-thread
barrier: distinct intelligence requests, duplicate operation identity,
invitation acceptance, shared workflow activation, storage allocation, and a
subscription-transition race. Shared `subscription_plans` entitlements are
restored after each test so mutated limits cannot leak.

### Platform operator provisioning

Operators are stored in `platform_operators`. An existing verified account can
be granted by inserting that row, or by listing the account email in
`ATLAS_PLATFORM_OPERATOR_EMAILS`. The first authenticated check for a listed
email persists the grant and an audit event. There is no public operator
registration. Revocation deletes the operator row and records
`platform_operator_revoked`. Organization administrators cannot grant this
role through workspace settings, invitations, or request payloads.

### Aggregate metric definitions

| Metric | Definition |
| --- | --- |
| registered_accounts | Count of user rows. |
| verified_accounts | Users with a recorded `email_verified_at`. |
| organization_count | Count of organizations. |
| active_organizations | Organizations with `lifecycle_status=active`. |
| suspended_organizations | Organizations with `lifecycle_status=suspended`. |
| membership_count | Count of membership rows. |
| subscription_distribution | Counts of current `plan_code` values. These are not MRR or ARR. |
| sandbox_recurring_value_note | Explicit label that sandbox catalog amounts are not commercial revenue. |
| active_workflow_definitions | Active legacy plus Studio definitions. |
| pending_approvals | Approvals still awaiting a decision. |
| recent workflow and failure counts | Bounded recent `workflow_runs` totals, not invented growth. |

Registered accounts are not active users. The overview does not report MAU.

### Suspension enforcement

Suspended workspaces refuse authenticated writes except leave and billing
cancel/resume. GET reads continue. New invitations, knowledge ingestion,
Assistant requests, new automation, scheduled and event dispatch, and
Intelligence Center detection are skipped or refused. Existing sessions keep
the cookie but mutating workspace calls fail. Restoration does not change the
subscription or membership roles. Completed mutations are not reversed.
Permanent deletion is unsupported.

### Remaining limitations

Commercial billing remains sandbox-only. Live Stripe, live email/WhatsApp,
public inference, public registration, and public deployment stay disabled.
MFA and enterprise SSO are not implemented. Customer impersonation, arbitrary
SQL, credential retrieval, and unrestricted tenant-content support consoles
are not provided.
