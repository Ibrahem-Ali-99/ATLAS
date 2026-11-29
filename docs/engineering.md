# Engineering evidence

Numbers below are from commands run on this workstation. They are not a hosted load test.

## Quality checks

`.\scripts\check.ps1` runs Ruff, format, mypy, pytest, ESLint, the Next.js production build, TypeScript, and gitleaks. On 22 Nov 2026 that script reported 90 pytest tests passed, mypy clean for 94 files, and gitleaks with no leaks. The browser test is not part of that script. An earlier `npm run e2e` run passed in 17.8 seconds and was not repeated in this pass.

`npm run e2e` in `apps/web-rebuild` is the canonical browser test. It uses a disposable `atlas_e2e_*` database and deterministic providers. It does not call a paid model. The normal browser environment is separate: 127.0.0.1:3000 → 127.0.0.1:8000 → PostgreSQL host port 5434. The retained `apps/web` suite is legacy coverage and is not a release gate. The current release head is `20261129_0059`; the operational database remains deliberately preserved at `20261126_0055` until an owner-approved migration window.

GitHub Actions contains jobs for the API, the web build, the browser test, the container builds, and gitleaks. A green local run is not a green GitHub run.

## Benchmark

`uv run python scripts/benchmark.py` from `apps/api` times health, a CRM list, retrieval, and an agent run against `atlas_test` with deterministic providers. The printed JSON includes `"live_model": false`. The helper now enables its explicit deterministic worker mode, uses a unique fixture per run, and waits for durable ingestion before retrieval. A Phase 4 run recorded health 6.60 ms, CRM list 38.14 ms, retrieval 2,042.70 ms, agent-to-approval 2,881.11 ms, and a 267,026,432-byte host working set. A separate fresh rehearsal probe measured 30 sequential health/CRM iterations: p50/p95 1.95/2.26 ms and 8.53/9.46 ms respectively, with three PostgreSQL connections observed. These are local Windows measurements, not hosted capacity guarantees. Repeat them before calling a difference a regression.

HTTP timings against `http://127.0.0.1:8000/api/v1/health` include the client. They are separate from the in-process figure.

## Evaluation

The stored evaluation method is `deterministic_double`. It checks the agent path with stand-ins. It is not live-model accuracy. The lead-score report keeps the held-out comparison from the synthetic training set. The served explanation matches the served model.

A later configuration check read the local settings and printed only whether keys were present. `ATLAS_LLM_API_KEY`, `ATLAS_EMBEDDING_API_KEY`, and both Langfuse keys were unset. No live embedding or chat request was sent.

## Failure handling

An interrupted agent run is marked failed with `interrupted` on startup. An email whose send result is unknown is not sent again. An SMTP timeout and an n8n timeout are not retried. A missing n8n callback stays incomplete. A Langfuse export failure keeps the local trace. Empty model keys fail the call instead of inventing an answer.

## Phase 5.1 qualification notes

The authoritative API static-analysis scope is `uv run --frozen ruff check app
tests`, `uv run --frozen ruff format --check app tests`, and `uv run --frozen
mypy` from `apps/api`. These passed in the locked environment. Broad
`ruff check .` and `mypy .` are diagnostic-only scopes here because they include
auxiliary migrations and test files outside the configured CI package scope;
their findings are recorded in `docs/product-readiness.md` and are not hidden
with suppressions.

The fresh retrieval proof uses a disposable database and current HTTP upload /
ingestion paths. It must verify ready documents, chunk metadata, embedding
model/dimension, raw candidates, selected evidence, and query latency before
any quality conclusion is drawn. Existing Phase 2E.1 artifacts are immutable
historical evidence and must not be overwritten or used for held-out tuning.
