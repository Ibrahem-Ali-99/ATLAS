# ATLAS 2.0 release candidate

Release identifier: `atlas-2.0.0-rc.1`  
Branch: `main` (qualified on `feature/atlas-2-release` before consolidation)  
Git tag: `v2.0.0-rc.1` on the consolidated main commit when published  
Canonical frontend: `apps/web-rebuild`  
Migration head: `20261203_0066`  
Operational database: left at `20261126_0055`  
Legacy client: `apps/web`, retained, CI job non-blocking

This identifier labels the qualified release candidate. It is not a public commercial deployment or an authorization for live billing or public inference.

## What this candidate includes

ATLAS keeps CRM, inquiries, knowledge, assistant investigation, proactive insights, visual automation, human approval, industry configuration, and sandbox billing in one multi-tenant application. Four industry packs ship in the catalog. Nine Automation Studio templates can be instantiated and executed inside the API. Eight detector families read stored workspace activity. Five structured business reasoning journeys remain covered by the existing evaluation contracts.

Connected model quality is provider-dependent. Deterministic tests do not establish unrestricted model reasoning. Commercial billing is sandbox-only.

## Supported installation

Prerequisites used for the isolated qualification on this Windows host:

- Windows 11
- Docker 29.4.3 and Docker Compose v5.1.3
- Python 3.12.13 and uv 0.12.1
- Node.js v26.13.1 and npm 11.20.0

A separate physical machine was not used. The completed reproduction below is an isolated clean-checkout qualification on this host, not an independent machine certification.

Ports for local developer mode:

| Service | Address |
| --- | --- |
| Canonical web | `http://127.0.0.1:3000` |
| API | `http://127.0.0.1:8000` |
| PostgreSQL | `127.0.0.1:5434` |
| Mailpit UI / SMTP | `http://127.0.0.1:8025` / port 1025 |
| n8n | `http://127.0.0.1:5678` |

Playwright uses disposable ports 3012 and 8012 and a database named `atlas_e2e_` plus 32 hex characters.

## Quick start

```powershell
git clone https://github.com/Ibrahem-Ali-99/ATLAS.git
Set-Location ATLAS
git checkout main
Copy-Item .env.example .env
# Replace ATLAS_SECRET_KEY with a random string of at least 32 characters.
uv sync --directory apps\api --frozen
npm ci --prefix apps\web-rebuild
.\scripts\start-dev.ps1
uv run --directory apps\api python -m app.scripts.seed
```

Open `http://127.0.0.1:3000`. Stop only ATLAS infrastructure with `.\scripts\stop-dev.ps1`. Diagnose with `.\scripts\diagnose-dev.ps1`. The seed refuses production and public-demo mode. Optional fictional industry workspaces are documented in the root README. Do not seed an operational database.

Host migrations, from `apps/api` against the database named in the gitignored `.env`:

```powershell
uv run --frozen alembic upgrade head
uv run --frozen alembic current
```

Do not run that upgrade against the preserved operational database until the owner schedules it. Qualification uses disposable databases.

## Operating modes

| Mode | Inference | Billing and external effects |
| --- | --- | --- |
| Local developer | Empty keys fail closed. Set `ATLAS_LLM_PROVIDER=double` for deterministic answers. A private OpenAI-compatible or Groq key in `.env` enables connected chat for that process only. | Sandbox billing and sandbox SMTP. |
| Deterministic qualification | Tests force `double` or an in-process fixture. No credential is required. | No external side effects. |
| Private production-like | Production refuses `double`. Connected inference requires a configured provider. | Public inference and live billing stay off unless the host configuration explicitly enables them. |
| Restricted portfolio visitor | Visitor sessions use the deterministic stand-in even when the process has a model key. | Public inference, paid billing, live email, WhatsApp, calendar bookings, and external workflow calls are disabled. |

Never describe deterministic provider text as live model performance.

## Environment matrix

Safe defaults in the tracked examples. Real credentials belong only in gitignored files.

| Setting | Safe default | Effect when changed |
| --- | --- | --- |
| `ATLAS_ENVIRONMENT` | `development` | `production` rejects a placeholder secret and the deterministic chat provider. |
| `ATLAS_PUBLIC_DEMO` | `false` | `true` refuses paid model keys, live email, n8n, and the development seed. |
| `ATLAS_SELF_SERVICE_REGISTRATION_ENABLED` | `false` | Opens opt-in registration. Keep false on an operational deployment. |
| `ATLAS_LLM_API_KEY` and embedding keys | empty | A private provider is used only after a key and provider are set. |
| `ATLAS_PUBLIC_INFERENCE_ENABLED` | `false` | Public visitor inference stays off. |
| `ATLAS_PUBLIC_LLM_AUTHORIZED` | `false` | A second explicit authorization is required before public inference. |
| `ATLAS_BILLING_PROVIDER` | sandbox in examples and tests | Sandbox does not create a live charge. |
| `ATLAS_EMAIL_MODE` | `sandbox` | Live delivery also requires `ATLAS_EMAIL_LIVE_ENABLED=true` and approval. |
| `ATLAS_COOKIE_SECURE` | `false` for local HTTP | Must be `true` behind HTTPS. |
| `ATLAS_PLATFORM_OPERATOR_EMAILS` | empty | Does not grant operator access by itself after a persisted revocation. |

Tracked examples: `.env.example`, `apps/web/.env.example`, `infrastructure/staging/.env.example`, `infrastructure/production/.env.example`, `infrastructure/portfolio/.env.example`.

## Checks

```powershell
.\scripts\verify-release.ps1
uv run --directory apps\api --frozen pytest
uv run --directory apps\api --frozen ruff check app tests
uv run --directory apps\api --frozen ruff format --check app tests
uv run --directory apps\api --frozen mypy
npm run test:unit --prefix apps\web-rebuild
npm run lint --prefix apps\web-rebuild
npm run build --prefix apps\web-rebuild
npm run typecheck --prefix apps\web-rebuild
npm run e2e --prefix apps\web-rebuild
```

`verify-release.ps1` refuses a dirty tree and any branch other than `main`, `feature/atlas-2-release`, or the preserved `feature/atlas-product-readiness` branch. It does not stop the developer servers on ports 3000 and 8000.

Isolated deployment and recovery commands, only against their own project names:

```powershell
uv run --project apps/api --frozen python infrastructure\production\prove_stack.py
uv run --project apps/api --frozen python infrastructure\portfolio\prove.py
uv run --project apps/api --frozen python infrastructure\production\drill_restore.py
uv run --directory apps\api python -m app.scripts.stage6_migration_rehearsal
```

## Qualification recorded for this candidate

These commands were run on the release working tree before implementation commit `47abb404309ec0c8cf0a85f0107d3957ad651e85`. The clean-checkout row was completed from that commit and is recorded here. GitHub CI on the pushed commit is the remote confirmation.

| Check | Result |
| --- | --- |
| Clean checkout | Isolated `git clone --no-local` of `47abb404309ec0c8cf0a85f0107d3957ad651e85` into a temporary directory. The tree had no `node_modules` and no virtual environment. `uv sync --frozen` installed 111 packages. `npm ci` installed 386 packages and reported 0 vulnerabilities. A disposable database migrated to `20261203_0066`. `GET /api/v1/health` and `GET /api/v1/ready` returned 200 on port 8096. That database and the temporary tree were removed. |
| Backend regression | 684 passed, 4 skipped, 0 failed |
| Evaluation contracts | 10 passed |
| Ruff check and format | Passed |
| mypy | Passed, 256 source files |
| Canonical unit tests | 6 passed |
| Canonical lint and typecheck | Passed |
| Canonical production build | Passed, output directory `.next-release-check` |
| Canonical Playwright | 29 passed |
| Migration rehearsal | Disposable database upgraded from `20261126_0055` to `20261203_0066`. One user, organization, membership, company, lead, inquiry, interaction, document, workflow definition, workflow run, subscription, and audit event were preserved. Intelligence, Automation Studio, usage ledger, platform audit, and industry tables existed after the upgrade. The database was dropped. The operational database was not used. |
| Backup and restore | `drill_restore ok=true`, head `20261203_0066`, downgrade `20261203_0065`, upload SHA-256 matched, archive encrypted, owned resources removed. |
| Production proof | Isolated project `atlas-prod-stack-proof` on ports 19480/19443. Preflight, compose, Caddy, restart, private-service publication check, and smoke passed. Owned volumes were removed. |
| Portfolio proof | Isolated project `atlas-portfolio-proof` on ports 19380/19343. Smoke was empty, the document was ready, Harbor was restored inside `atlas-demo`, and private services stayed unpublished. |
| npm audit | 0 vulnerabilities at high or above for `apps/web-rebuild` |
| Locked Python audit | `pip-audit` 2.10.1 reported no known vulnerabilities |
| gitleaks | No leaks found, 284 commits |
| Performance | Five local samples. Landing median/p95 179/826 ms. Demo 104/135 ms. Login 148/198 ms. Direct API readiness 4/5 ms, analytics 72/85 ms, CRM leads 14/14 ms, intelligence 13/15 ms, studio runs 21/23 ms, billing 37/39 ms, industry 18/19 ms. Visitor provisioning, three samples, median/p95 637/652 ms. This is a disposable local acceptance process, not hosted capacity. |

The portfolio proof observed a start-time change on an unrelated non-ATLAS container during the run. The proof's ATLAS project check remained unchanged, and that container was not removed.

## Known limitations

- Unrestricted intelligence thresholds remain unmet. Deterministic assistant tests and rule-based detectors are not a general reasoning certification.
- Commercial billing is sandbox-qualified. No live charge is part of this candidate.
- The operational database was not upgraded.
- Formal accessibility certification, formal penetration testing, and hosted production capacity were not measured.
- The portfolio visitor path provisions one fictional Harbor workspace. The other industry packs are shown from stored screenshots.
- No public deployment, release tag, or default-branch merge is included.

## Upgrade and rollback

For a future owner-approved window: back up the target database, rehearse `20261126_0055` to `20261203_0066` on a copy, then run `alembic upgrade head` during maintenance. Rollback of the application is a restore of that backup onto a new database plus the previous application revision. Do not downgrade a populated production database in place without that restore. Revision `20261123_0015` remains a manual-downgrade revision.

Preserved branch heads:

| Branch | Commit |
| --- | --- |
| `feature/atlas-product-readiness` | `d66fae5b61d77cf3b8ae5adf8d344731c292915c` |
| `feature/atlas-2-intelligence` | `df787b67696b539c64e3fb2249c6d79a39c559c2` |
| `feature/atlas-2-automation-studio` | `1f7e7724d76141b04813ab3ea05b52c1918ec5c8` |
| `feature/atlas-2-saas-platform` | `df7553c059cc6777c2db52554d1218ffd797332f` |
| `feature/atlas-2-industry-solutions` | `01e6f77324a9b8881dc58fd9df2441fb159811dd` |
| `feature/atlas-2-product-experience` | `7c5b475d8d678de981913e2c95ee0d9159c98b07` |
