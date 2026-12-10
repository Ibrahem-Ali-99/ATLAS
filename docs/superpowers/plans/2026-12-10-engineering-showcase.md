# Engineering showcase implementation plan

**Goal:** Ship static GitHub Pages showcase with recorded Summit Lane fixtures.

**Global constraints:** Zero recurring cost; Apache-2.0; no legacy `apps/web` edits; preserve backend and portfolio Compose.

## Baseline (recorded)

| Item | Value |
| --- | --- |
| Source branch | `fix/product-quality-and-reliability` |
| Source commit | `098a89640df7be60c58282a45cddc48032f175d0` |
| Implementation branch | `feature/engineering-showcase` |
| CI (existing) | `.github/workflows/ci.yml` — API, web-rebuild, Playwright, containers |

## Completed work

- [x] Fixture recorder and Summit Lane seed path
- [x] Showcase transport, state, banner
- [x] `npm run build:showcase`
- [x] `showcase-pages.yml` (manual)
- [x] `docs/SHOWCASE.md`, case study evidence, 97.3% investigation
- [x] `LICENSE` (Apache-2.0)

## Verification checklist

- [x] `uv run pytest` in `apps/api` (787 collected; full run passed in implementation session)
- [x] `npm run test:unit`, `lint`, `build`, `typecheck` in `apps/web-rebuild`
- [x] `validate_showcase_fixture` + `test:showcase` + `build:showcase` + `e2e:showcase`
- [x] `gitleaks` wired in `showcase-pages.yml` (local CLI not installed on dev host)
- [x] Serve `pages-root` under `/ATLAS` (see `docs/SHOWCASE.md`)
- [x] Screenshots in `docs/evidence/showcase-screenshots/`