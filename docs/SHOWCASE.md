# Static engineering showcase

The GitHub Pages showcase is a **static export** of the canonical client in `apps/web-rebuild`. It reuses the marketing site, case study, and signed-in workspace UI. It does **not** run the FastAPI backend, PostgreSQL, or any paid inference.

Published URL: `https://ibrahem-ali-99.github.io/ATLAS/`

## What visitors see

| Shown | How |
| --- | --- |
| Product site, demo explainer, case study | Pre-rendered Next.js pages |
| Summit Lane Group workspace | Recorded API responses in `showcase/fixtures/snapshot.json` |
| Assistant, CRM, approvals, Studio, Intelligence | Same UI components; data from the snapshot |
| Approve / reject decisions, Assistant conversations | **Simulated** in this browser session only; lost on reload |
| Any other change | Refused with a "Nothing was saved" notice |

## What is not executed on GitHub Pages

- Live login, visitor sessions, or CSRF-backed mutations to a server
- Email, calendar, WhatsApp, billing checkout, n8n, or public LLM calls
- CRM writes, workflow workers, or agent checkpoints

Clone the repository and use `docs/deployment.md` and `scripts/start-dev.ps1` for the full stack.

## Record fixtures

Prerequisites: PostgreSQL with pgvector (local port 5434 in development), `uv sync` in `apps/api`.

```powershell
$env:SEED_ADMIN_EMAIL = "admin@example.com"
$env:SEED_ADMIN_PASSWORD = "change-me-admin"
$env:POSTGRES_HOST = "127.0.0.1"
$env:POSTGRES_PORT = "5434"
uv run --directory apps\api python -m app.scripts.record_showcase_fixture
```

This creates a disposable `atlas_e2e_*` database, seeds **Summit Lane Group** (`atlas-demo`) via `populate_review_flagship`, runs optional Summit prep, and records deterministic `double` provider responses.

Outputs:

- `showcase/fixtures/snapshot.json`
- `showcase/fixtures/manifest.json` (commit, timestamp, SHA-256)
- `showcase/fixtures/api-inventory.json`

Validate:

```powershell
uv run --directory apps\api python -m app.scripts.validate_showcase_fixture
```

## Build locally

```powershell
npm ci --prefix apps\web-rebuild
npm run build:showcase --prefix apps\web-rebuild
```

Artifacts: `apps/web-rebuild/.showcase/out`

Serve under `/ATLAS` (matches GitHub Pages project-site URLs):

```powershell
$root = "apps\web-rebuild\.showcase\pages-root"
New-Item -ItemType Directory -Force -Path "$root\ATLAS" | Out-Null
Copy-Item -Recurse -Force apps\web-rebuild\.showcase\out\* "$root\ATLAS\"
npx --yes serve $root -l 4173
```

Open `http://127.0.0.1:4173/ATLAS/site/`

Capture evidence screenshots (after `build:showcase`):

```powershell
npm run capture:showcase-screenshots --prefix apps/web-rebuild
```

Outputs land in `docs/evidence/showcase-screenshots/`.

## Publish (owner only)

1. Enable GitHub Pages → source **GitHub Actions**.
2. **A push to `main` publishes the site automatically** (`.github/workflows/showcase-pages.yml`), so
   review a change before merging it.
3. Running the workflow by hand on another branch validates and builds without deploying. Run by hand
   on `main`, it deploys.

## Evidence and benchmarks

Public metrics must match committed evaluation artifacts. See:

- `docs/assistant-rag-evaluation.md` — Plover Dock **92.86%** Recall@5, Orry Beacon **80.56%**
- `docs/evidence/recall-benchmark-investigation.md` — no support for a **97.3%** claim
- `evaluation/business-capabilities/` — 154 frozen cases
- `apps/api/app/domains/assistant/tools.py` — 23 business tools (`registry()`)

## Architecture notes

- Transport: `apps/web-rebuild/src/showcase/transport.ts` when `NEXT_PUBLIC_SHOWCASE_MODE=1`
- Cross-page simulations: `apps/web-rebuild/src/showcase/state.ts`
- Build driver: `apps/web-rebuild/showcase/build.mjs` (NEXUS-style copy + `output: "export"`)

Portfolio Compose (`infrastructure/compose.portfolio.yaml`) remains the optional **live** restricted demo; it is separate from this static showcase.