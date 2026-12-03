# ATLAS release handoff

This handoff is for another developer reproducing the local release candidate.
It contains no credentials. Use fictional data and keep external effects off.

## Clone and configure

```powershell
git clone <repository-url> ATLAS
Set-Location ATLAS
git checkout feature/atlas-2-release
Copy-Item .env.example .env
```

Replace `ATLAS_SECRET_KEY` in `.env` with a random value of at least 32
characters. Keep provider keys empty for deterministic local qualification.
Do not commit `.env`, staging env files, portfolio env files, database dumps,
uploads, or backup archives.

## Start a local fictional workspace

```powershell
uv sync --directory apps\api
npm ci --prefix apps\web-rebuild
.\scripts\start-dev.ps1
```

Open `http://127.0.0.1:3000`. The API is on `127.0.0.1:8000` and PostgreSQL
uses host port `5434`. Use `.\\scripts\\diagnose-dev.ps1` for redacted health
diagnostics and `.\\scripts\\stop-dev.ps1` to stop only ATLAS infrastructure
services without removing volumes.

For synthetic accounts, run from `apps/api`:

```powershell
uv run --frozen python -m app.scripts.seed
```

The seed is local-only, idempotent, and refuses production/public-demo mode.

## Migrations and checks

```powershell
uv run --project apps/api --frozen alembic upgrade head
uv run --project apps/api --frozen alembic current
.\scripts\verify-release.ps1
```

The current code head is `20261203_0066`; the operational database used during
qualification remains at `20261126_0055`. `verify-release.ps1` accepts
`feature/atlas-2-release` and the preserved `feature/atlas-product-readiness`
branch, uses disposable
databases and the canonical `apps/web-rebuild` checks. The retained `apps/web`
package is checked by its non-blocking CI job and is not the deployment client.

## Deployment proofs

Run only from a clean tree and never against a live visitor environment:

```powershell
uv run --project apps/api --frozen python infrastructure\production\prove_stack.py
uv run --project apps/api --frozen python infrastructure\portfolio\prove.py
uv run --project apps/api --frozen python infrastructure\production\drill_restore.py
```

Each proof uses namespaced disposable resources and must report owned-resource
cleanup. Do not run global Docker cleanup. Do not point proofs at `atlas`,
`atlas_harbor`, `atlas-staging`, or any unrelated project.

## Inference and external effects

Local qualification uses deterministic providers and local Ollama embeddings.
Private Groq use is optional, bounded, and requires an explicit owner-approved
credential; it does not imply paid billing or public inference. Keep public
inference, live email, campaigns, WhatsApp, Google Calendar writes, Stripe live
keys, and n8n delivery disabled. Approval-controlled actions may be exercised
only with sandbox or deterministic fixtures.

## Backup, restore, and future controlled deployment

Before a real migration, take a logical encrypted backup and confirm
`backup_ok`. Keep production secrets and the backup passphrase outside the
archive. Apply migrations only during an owner-approved maintenance window,
then verify `/api/v1/ready`, the exact Alembic revision, authentication, tenant
isolation, knowledge metadata, inference safeguards, login limits, and key
business records. A failed migration is recovered by restoring the backup to a
new Compose project, not by deleting an operational volume. See
[production.md](production.md), [recovery.md](recovery.md), and
`infrastructure/production/migrate.py --plan`.

## Common startup problems

- Port conflict: run `.\\scripts\\diagnose-dev.ps1`; do not start duplicate API or
  web processes on ports 8000/3000.
- Database unavailable: confirm Docker and the healthy `atlas-postgres-1`
  service; do not reset or truncate operational databases.
- Migration mismatch: inspect `alembic current` and `alembic heads`; use a
  disposable database for rehearsal.
- Empty knowledge search: confirm Ollama and the configured embedding model,
  then inspect the document job state; do not claim an answer without evidence.
- Authentication failure: confirm the seeded local password and cookie/CSRF
  origin; never copy production secrets into local fixtures.
- Proof cleanup issue: inspect only the proof project names printed by the
  script and leave unrelated Docker projects untouched.

## Owner-controlled next steps

Review the release candidate, final CI run, capability matrix, intelligence
limitations, and deployment prerequisites. The owner may later approve a pull
request merge, a controlled hosted migration, or portfolio publication. None of
those actions is authorized by this handoff.
