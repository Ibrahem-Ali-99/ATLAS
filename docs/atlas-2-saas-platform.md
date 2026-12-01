# ATLAS 2.0 Stage 3.1 — Self-Service SaaS Onboarding and Workspace Lifecycle

Status date: 2026-12-01
Branch: `feature/atlas-2-saas-platform`
Base: `1f7e7724d76141b04813ab3ea05b52c1918ec5c8`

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

Stage 3.2 is not started. Subscription checkout, paid plans, public inference, live email/WhatsApp/Google/n8n delivery, public deployment, and Assistant/RAG algorithm changes remain outside this stage.
