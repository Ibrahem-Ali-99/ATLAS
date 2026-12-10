# ATLAS showcase — final release preparation

**Branch:** `feature/engineering-showcase`  
**Status:** Ready for publication approval (no commit/push/deploy performed).

## Fixture regeneration (2026-12-10)

| Item | Value |
|------|--------|
| `captured_at` | `2026-12-10T12:22:09.962219+00:00` |
| `source_commit` | `098a89640df7be60c58282a45cddc48032f175d0` |
| GET responses | **44** |
| `stream_replays` | **15** |
| `miss_count` | **0** |
| `studio_approval_rejection` | `failure_state: rejected`, `error_code: approval_rejected` |
| SHA-256 | See `showcase/fixtures/manifest.json` → `fixture_sha256` |

Recorder: `uv run --directory apps/api python -m app.scripts.record_showcase_fixture` against Postgres `127.0.0.1:5434`.

## Visual acceptance evidence

| Asset | Path |
|--------|------|
| Contact sheet (HTML) | `docs/evidence/visual-acceptance/contact-sheet.html` |
| Manifest | `docs/evidence/visual-acceptance/manifest.json` |
| Desktop 1440×900 | `docs/evidence/visual-acceptance/desktop-1440x900/*.png` |
| Mobile 390×844 | `docs/evidence/visual-acceptance/mobile-390x844/*.png` |

Capture: `npm run capture:visual-acceptance --prefix apps/web-rebuild`

## Design direction

Summit Command (Direction B) — unchanged. Figma reference: [ATLAS Showcase — Direction B](https://www.figma.com/design/mc2Alne71h78IjqWigKjSO).

## Verification (fresh run)

| Check | Result |
|-------|--------|
| `npm run build` | Pass |
| `npm run build:showcase` | Pass |
| `npm run typecheck` | Pass |
| `npm run lint` | Pass |
| `npm run test:unit` | 6/6 |
| `npm run test:showcase` | 3/3 + fixture SHA contract |
| `validate_showcase_fixture` | OK (44 responses) |
| `npm run e2e:showcase` | **16/16** (incl. full axe + color-contrast) |
| Gitleaks fixtures + `.showcase/out` | **0 leaks** |

## Accessibility

- Axe runs with **no disabled rules**; CI gates **critical** and **serious** violations.
- Color-contrast fixes applied to marketing evidence strip, workspace badges, and agent-run inspector copy.
- Narrow documented moderate exception: `docs/evidence/a11y-exceptions.md` (React Flow `landmark-unique` on Automation Studio).

## Portfolio imagery

Removed obsolete `apps/web-rebuild/public/portfolio/07-workflows.png`. Marketing uses `07-automation-studio.png`.

## Remaining limitations

- API pytest suite not re-run in this pass (prior evidence: 782 passed, 5 skipped). Re-run `uv run --directory apps/api pytest` before merge if required.
- Showcase remains static-only on GitHub Pages (no live inference or external mutations).
- `source_commit` in manifest reflects recording-time HEAD; update after you commit this work.

## Publication

Await explicit approval before commit, push, merge, or GitHub Pages deploy.