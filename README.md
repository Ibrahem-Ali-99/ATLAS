# ATLAS 2.0

ATLAS is a multi-tenant business workspace. It keeps customer records, documents, operational insights, and approved follow-up in one organization so a team can investigate a request and carry the next step through a controlled workflow.

A workspace can receive an inquiry, file it against a company and lead, and ask the Assistant to answer from retrieved documents and CRM rows. The Intelligence Center raises rule-based findings from stored activity. Automation Studio runs a published visual workflow inside ATLAS. A consequential change, customer message, or external action stops for an administrator approval. Industry packs change pipeline labels, typed CRM fields, dashboard calculations, and recommended templates without creating a second product. General Business, Professional Services, Real Estate, and Digital Agency ship in the catalog.

The implementation is one FastAPI process and the canonical Next.js client in `apps/web-rebuild`, with PostgreSQL and pgvector. `apps/web` remains a retained legacy client and is not the deployed product. Live model calls, live email, live billing, and external workflow delivery stay off until an operator configures them. Deterministic provider output is a qualification stand-in, not live model performance.

Release identifier: `atlas-2.0.0-rc.1` (Git tag `v2.0.0-rc.1` on `main` when published). This is a release candidate, not a public commercial deployment.

[Release candidate](docs/atlas-2-release.md) · [Historical candidate record](docs/release-candidate.md) · [Release handoff](docs/release-handoff.md) · [Capability matrix](docs/capability-matrix.md) · [Architecture](docs/architecture.md) · [Deployment](docs/deployment.md) · [Provider activation](docs/provider-activation.md) · [Public showcase](docs/SHOWCASE.md)

## Engineering showcase (GitHub Pages)

**Live site:** [https://ibrahem-ali-99.github.io/ATLAS/](https://ibrahem-ali-99.github.io/ATLAS/) — marketing pages plus an interactive Summit Lane workspace backed by **56** recorded API responses (`showcase/fixtures/snapshot.json`). Approve/reject and new Assistant turns are simulated in the browser session only; reload restores the snapshot.

The static showcase uses the canonical client (`apps/web-rebuild`), deterministic `double` fixtures, and the experience-recovery module shell (Overview-aligned headings and metrics across CRM, campaigns, monitoring, Automation Studio, and the rest of the desk). It does not run FastAPI, PostgreSQL, or paid inference on Pages.

Build: `npm run build:showcase --prefix apps/web-rebuild` (set `SHOWCASE_BASE_PATH=/ATLAS` for production). Record or refresh fixtures: `uv run --directory apps/api python -m app.scripts.record_showcase_fixture`. Validate: `uv run --directory apps/api python -m app.scripts.validate_showcase_fixture`. Capture marketing screenshots: `npm run capture:showcase-screenshots --prefix apps/web-rebuild`. CI publishes via `.github/workflows/showcase-pages.yml` on `main`. Details: [docs/SHOWCASE.md](docs/SHOWCASE.md) and [docs/evidence/experience-recovery-qualification.md](docs/evidence/experience-recovery-qualification.md).

## Product overview

Current portfolio captures for the public showcase are under `docs/evidence/showcase-screenshots/` (generated from the static build) and `apps/web-rebuild/public/portfolio/` (embedded on the landing page). Historical Stage 6 captures remain in `docs/evidence/stage-6/`. All images are viewport captures of the canonical client on fictional Summit Lane data, not a separate mock UI.

## Operating modes

| Mode | What it is for | Model behavior | External effects |
| --- | --- | --- | --- |
| Local developer | Host API and canonical web app, disposable fictional workspaces | Empty keys fail closed. `double` is the deterministic stand-in. A private provider works only when its key is set in the gitignored `.env`. | Sandbox billing and sandbox SMTP. Live email, WhatsApp, Stripe charges, public inference, and external workflow delivery stay off. |
| Deterministic qualification | Tests, Playwright, and evaluation contracts | `double` and fixture data. No private credential is required. | No external side effects. Disposable databases only. |
| Private production-like | `infrastructure/compose.production.yaml` on an owner-controlled host | Production refuses `double`. A connected model runs only when that host is configured with a provider. | No live operations by default. Public inference and paid billing remain disabled until explicitly configured. |
| Restricted portfolio visitor | One fictional Harbor workspace per visitor session | Visitor chat uses the deterministic stand-in even if the process has a model key. | Public inference, paid billing, live email, WhatsApp, calendar bookings, and external workflow calls are disabled. |

Do not point qualification commands at the operational database, Harbor data, or staging volumes.

## Stack

- Next.js 16, React 19, TypeScript, Tailwind CSS 4, shadcn-style UI, TanStack Query
- FastAPI, Pydantic v2, SQLAlchemy 2, Alembic
- PostgreSQL with pgvector
- Password hashing: `pwdlib` with Argon2
- Session cookies: `itsdangerous` signed HttpOnly cookies plus server-side session rows

## Prerequisites

- Docker with Docker Compose
- [uv](https://docs.astral.sh/uv/) and Python 3.12
- Node.js 22 or newer

## Local development

From the repository root in PowerShell:

```powershell
Copy-Item .env.example .env
# Replace ATLAS_SECRET_KEY in .env with a random string of at least 32 characters.
uv sync --directory apps\api
npm ci --prefix apps\web-rebuild
.\scripts\start-dev.ps1
```

Open http://127.0.0.1:3000. This is the canonical local browser origin. The host API uses http://127.0.0.1:8000 and PostgreSQL is published on 127.0.0.1:5434. Use `.\scripts\diagnose-dev.ps1` for redacted port, Docker, Compose, and readiness diagnostics. Use `.\scripts\stop-dev.ps1` to stop only the ATLAS infrastructure services; it preserves volumes and databases. API docs are at http://127.0.0.1:8000/docs when `ATLAS_ENVIRONMENT` is not `production`.

`apps/web-rebuild` is the canonical product frontend and deployment client. `apps/web` is retained as a legacy development/test client while its useful coverage is migrated; it is not the staging, production, or portfolio image. Container startup, health checks, and a single-origin hosting layout are in `docs/deployment.md`. Do not start the Compose `api` or `web` services while the host processes above are using ports 8000 and 3000.

Normal development intentionally reserves host port 5434 to keep the application database separate from the default PostgreSQL port. Do not change only one of `POSTGRES_PORT` and `ATLAS_DATABASE_URL`; the startup script rejects a mismatch. The API container still reaches Postgres on the internal Docker port 5432.

Mailpit accepts sandbox SMTP on port 1025 and shows the mailbox at `http://127.0.0.1:8025`. n8n listens on port 5678. An API process on the host dispatches lead events to `http://127.0.0.1:5678/webhook/atlas-lead`. The Compose API service uses `http://n8n:5678/webhook/atlas-lead` on the Docker network. n8n calls the host API at `http://host.docker.internal:8000`. Import `infrastructure/n8n/lead-processing.json` and `infrastructure/n8n/follow-up.json`, then copy the ATLAS webhook key into `ATLAS_HOOK_KEY_ID` and `ATLAS_HOOK_SECRET` for the scheduled follow-up. The daily schedule and the manual trigger both enter the same signer. This n8n release starts `n8n execute` from a manual trigger, not from the schedule node. The webhook rate limit is counted inside each API process and is not shared across instances. Leave `ATLAS_EMAIL_MODE` as `sandbox` unless live delivery is explicitly enabled. ATLAS reserves appointments locally until a workspace connects Google Calendar. Approved Google appointments check availability and create a private event.

The API container can be started with `docker compose up --build api` after `.env` exists. On startup it initialises an empty database. It does not upgrade a database that already holds data: back that up, then start the container once with `ATLAS_AUTO_MIGRATE=true`. Uploads are stored in the `atlas_uploads` volume. The seed command stays manual because it resets the three synthetic passwords. It also inserts clearly synthetic CRM rows for Atlas Demo and Northwind.

## Documents and the assistant

Uploads accept PDF and UTF-8 text files up to `ATLAS_MAX_UPLOAD_BYTES` (10 MiB by default). Chat and embeddings are OpenAI-compatible HTTP calls. OpenAI remains available with `gpt-4o-mini` and `text-embedding-3-small` at `https://api.openai.com/v1`. That embedding model returns 1536 values and uses `chunks.embedding`.

Groq can serve chat without an OpenAI key. In the gitignored `.env`, set `ATLAS_LLM_PROVIDER=groq`, `ATLAS_LLM_BASE_URL=https://api.groq.com/openai/v1`, `ATLAS_LLM_MODEL` to a chat model the account can call, and `ATLAS_LLM_API_KEY` to the key. `.env.example` leaves the key empty. Do not commit it or paste it into chat. `ATLAS_PUBLIC_DEMO=true` refuses to start when a model key is set, and it refuses the Groq client.

Ollama can serve embeddings locally. Install it from https://ollama.com/download, then run `ollama serve` and `ollama pull nomic-embed-text`. On the host, set `ATLAS_EMBEDDING_PROVIDER=ollama`, `ATLAS_EMBEDDING_BASE_URL=http://127.0.0.1:11434/v1`, `ATLAS_EMBEDDING_MODEL=nomic-embed-text`, and `ATLAS_EMBEDDING_DIMENSIONS=768`. A container reaches Ollama on the host at `http://host.docker.internal:11434/v1`. Ollama does not use an API key. A stopped server returns `embedding_unavailable`. The API does not fall back to hash embeddings.

`nomic-embed-text` returns 768 values. Those are stored in `chunks.embedding_768` with the model name. The 1536 column is left in place, so existing rows are not dropped or padded. Search compares a query only with chunks from the configured model and width. A 1536 row with no model name is the legacy index and is not compared with a 768 query. Switching models does not reindex on startup. Build a replacement index in Integrations > Embeddings to switch the active model. The existing index stays searchable during the build. Pending or processing documents are still resumed on startup, and a failed reindex keeps the earlier chunks when they exist.

`ATLAS_MAX_COSINE_DISTANCE` defaults to `0.55`. That value is pgvector cosine distance, equal to 1 - cosine similarity. Neighbors farther than that are dropped before ranking. A passage is cited when it shares a content word with the question, or when it shares no words and its distance is at or below 0.45. One shared word is enough, so an ambiguous question such as "public code" can still cite a brochure that contains those words. The 0.45 line was measured with `nomic-embed-text`: relevant paraphrases landed around 0.37–0.43, an exact code with no other wording around 0.47, and an unsupported home-address question around 0.48. It is not a universal boundary for every document or for 1536-wide OpenAI vectors. A weak paraphrase inside 0.45 can still be cited, and the model may answer from that passage. A question with no evidence is refused and does not call the model.

Leave provider keys empty until a provider is configured. Put real keys only in the gitignored `.env`, then restart the API process. Empty keys return an error. The API does not invent a successful answer or a citation. Deterministic providers (`double`) cover tests and are not live accuracy. More setup detail is in `docs/deployment.md`.

The assistant answers from retrieved document excerpts and from CRM records it is allowed to read. Citations are the retrieved rows, shown separately as company documents or CRM records. A question with no matching records gets an explicit refusal and does not call the model.

## Agent runs and approvals

From Agent Runs, choose an inquiry and start a run. The agent classifies it, searches company documents, and looks up the contact through a read-only MCP server bound to the current organization. It then stores proposed actions and pauses. An admin approves or rejects each one in Approvals. Resume the run to apply the approved payload. Rejected actions do not write. An approved customer response is sent through the configured email mode, which is sandbox SMTP unless live delivery is turned on, and stored as an email interaction. An approved appointment becomes an ATLAS reservation or a private Google Calendar event, and a CRM call interaction. Neither one runs before approval.

`ATLAS_APPROVAL_TTL_HOURS` defaults to 24. Changing the stored payload after it was proposed invalidates that approval. An empty `ATLAS_LLM_API_KEY` fails the run with `llm_unconfigured` instead of inventing a classification.

## Synthetic local accounts

The seed is idempotent. Running it again updates the same rows and resets those passwords to the values in `.env`. It refuses to run when `ATLAS_ENVIRONMENT=production` or `ATLAS_PUBLIC_DEMO=true`.

| Email | Organization | Role |
| --- | --- | --- |
| `admin@example.com` | Atlas Demo | admin |
| `staff@example.com` | Atlas Demo | staff |
| `outsider@example.org` | Northwind | admin |

Passwords come from `SEED_*_PASSWORD` in `.env`. The checked-in example uses `change-me-admin`, `change-me-staff`, and `change-me-outsider`. Change them before any shared environment. The admin account is not a member of Northwind.

## Tests and quality checks

Start Postgres first. The suite uses databases `atlas_test` and `atlas_migration_test`, created automatically. It truncates only `atlas_test`.

From the repository root, `.\scripts\check.ps1` runs the API and web checks. It also runs gitleaks, through a local install or Docker. GitHub Actions runs the same checks on push and pull request. Install the local hooks once with `uvx pre-commit install` (requires `uv` and Node.js).

```powershell
cd apps\api
uv run ruff check app tests
uv run ruff format --check app tests
uv run mypy
uv run pytest
```

Canonical frontend checks, from `apps\web-rebuild`. `next build` must run before `tsc` on a clean checkout because Next generates `next-env.d.ts` and `.next/types`.

```powershell
npm run test:unit --prefix apps\web-rebuild
npm run lint --prefix apps\web-rebuild
npm run build --prefix apps\web-rebuild
npm run typecheck --prefix apps\web-rebuild
npm run e2e --prefix apps\web-rebuild
```

The canonical Playwright suite starts an isolated API/database and does not call a paid model. The retained `apps\web` package has its own historical unit, lint, typecheck, build, and browser commands; CI keeps that coverage in a non-blocking job, but it is not the deployment client or the canonical release gate.

## Demonstration

`uv run python -m app.scripts.seed` from `apps/api` creates the fictional General Business workspaces Atlas Demo and Northwind and resets the three development passwords. It is idempotent. It refuses `ATLAS_ENVIRONMENT=production` and `ATLAS_PUBLIC_DEMO=true`. It does not run during ordinary self-service registration. The walkthrough, including what is deterministic, sandbox, or simulated, is `docs/demo.md`.

Optional fictional industry workspaces, also refused in production and public-demo mode:

```powershell
uv run --directory apps\api python -m app.scripts.seed_professional_services
uv run --directory apps\api python -m app.scripts.seed_real_estate
uv run --directory apps\api python -m app.scripts.seed_digital_agency
```

Those commands create Meridian Advisory (`owner@meridian.example`), Oakline Property Advisors (`owner@oakline.example`), and Pixelwright Studio (`owner@pixelwright.example`). Passwords come from `ATLAS_MERIDIAN_PASSWORD`, `ATLAS_OAKLINE_PASSWORD`, and `ATLAS_PIXELWRIGHT_PASSWORD`. The scripts do not print them. They are not required to start the application, and they must not be aimed at an operational database. Harbor visitor data is provisioned by the portfolio path and is not required for this local setup.

## Security boundaries in this release

- Passwords are hashed with Argon2. The API does not return password hashes. Unknown, wrong, and inactive accounts share one login error.
- Failed logins are limited per email and per direct client address inside this process. A second process does not share the counters.
- The session cookie is HttpOnly and SameSite=Lax. `ATLAS_COOKIE_SECURE` must be true in production, and a placeholder secret is rejected there.
- Logout revokes the server session. A signed cookie whose session row is missing or revoked is rejected.
- State-changing requests other than login require the CSRF token returned by login and `/api/v1/auth/me`.
- Organization routes load the membership for the authenticated user. They do not treat a client-supplied organization id or role as authorization.
- `ATLAS_PUBLIC_DEMO=true` refuses paid model keys, live email, an n8n URL, and the development seed.
- Uploaded files must be PDF or TXT. Model artifacts are loaded only from the model directory, not from uploads.

Webhook callbacks are rate limited inside each API process. The seeded passwords in `.env.example` are for local development. Playwright covers the canonical signed-in workspace in `apps/web-rebuild/e2e` with deterministic providers. The retained `apps/web/e2e` suite is historical/legacy coverage and is not a release gate. That is not a penetration test. `docs/case-study.md` records the engineering limits.

## Layout

```text
apps/api          FastAPI application, migrations, and tests
apps/web-rebuild  Canonical Next.js dashboard and deployment client
apps/web           Retained legacy Next.js client and migrated coverage
infrastructure    Compose services and Postgres init SQL
scripts           Seed wrapper and local quality checks
.github           CI
automation        Reserved
evaluation        Reserved
docs              Architecture and deployment notes
```
