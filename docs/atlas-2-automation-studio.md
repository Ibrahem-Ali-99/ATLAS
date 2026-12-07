# ATLAS 2.0 Stage 2.1 — Visual Automation Studio Foundation

Qualification date: 29 November 2026. Branch: `feature/atlas-2-automation-studio`.

Stage 2.1 adds a persistent visual workflow design surface to the canonical
`apps/web-rebuild` client. It does not add an unrestricted graph runtime,
external delivery, provider calls, or Stage 2.2 execution.

## Architecture

The editor uses the MIT-licensed `@xyflow/react` package with controlled nodes
and edges, custom node cards, handles, controls, minimap, and a server-owned
node registry. The official guidance is followed for stylesheet import,
controlled graph state, custom node types, and the `addEdge` utility:
<https://reactflow.dev/learn>, <https://reactflow.dev/api-reference/hooks/use-edges-state>,
<https://reactflow.dev/api-reference/utils/add-edge>.

Business graph data is separate from visual placement:

```json
{"schema_version":1,"nodes":[{"id":"task","type":"create_task","label":"Review","config":{},"ui":{"x":360,"y":140}}],"edges":[{"id":"edge-1","source":"trigger","target":"task","source_handle":null,"target_handle":null}]}
```

The API is under `/api/v1/organizations/{organization_id}/automation-studio`.
`automation_studio_workflows` stores tenant metadata and optimistic version
state. `automation_studio_versions` stores graph snapshots. Draft saves create
a new version, published versions cannot be overwritten, and duplicate/archive
operations are scoped to the authenticated organization. Existing
`workflow_definitions` are read-only compatibility data and are not rewritten.

## Registry and validation

The registry covers trigger, logic, CRM, intelligence, approval,
communication, integration, and control categories. Only structural nodes are
marked `supported`; draft-only and unavailable nodes are explicit. Server
validation checks schema bounds, node and edge references, unique ids, handles,
acyclic reachability, exactly one trigger, required configuration, bounded
schedules, credential-key exposure, unavailable integrations, and approval
precedence for consequential nodes. Warnings identify design-only nodes, while
errors block publishing.

The UI has starter templates for inquiry review and lead update with approval.
The palette and inspector are generated from the registry. Drag connections are
available on the canvas and an accessible inspector select supports the same
graph operation. The editor reports server validation issues and exposes the
design-only runtime boundary.

## Qualification record

| Gate | Result |
| --- | --- |
| Backend contract tests | `5 passed, 0 failed` on the disposable test database |
| Database migrations | `2 passed, 0 failed`; migration head `20261129_0061` |
| Complete backend regression | `558 collected; 554 passed, 4 skipped, 0 failed` |
| Backend static analysis | Ruff check/format and mypy passed (`234` source files) |
| Canonical frontend lint | Passed with no warnings after the Studio addition |
| Canonical frontend unit/typecheck/build | `6 passed, 0 failed`; typecheck and production build passed |
| Canonical browser suite | `17 passed, 0 failed, 0 skipped`; includes Studio create/configure/save/reload |
| React Flow dependency audit | Install completed; npm audit reported `0 vulnerabilities` |
| Python dependency audit | Locked CI-style pip-audit: `No known vulnerabilities found` |
| Credential scan | Gitleaks: `no leaks found` across `263 commits` |
| Isolated portfolio deployment proof | Passed: build, health, migrations, auth/routes, visitor isolation, safeguards, restart/restore, Harbor containment, and proof-owned cleanup |

Local server validation timing on the disposable development environment was
`0.063 ms` for 10 nodes, `0.082 ms` for 25 nodes, and `0.144 ms` for 50 nodes.
These are validator timings, not a claim about browser rendering or network
latency.
| Runtime boundary | No graph execution endpoint or live external action added |
| Data preservation | Legacy workflow definitions, operational DBs, Harbor, portfolio, backups, and credentials were not modified |

The exact GitHub CI run remains a final qualification gate. Stage 2.2 runtime
execution is not started by this stage.

## ATLAS 2.0 Stage 2.2 — Durable Workflow Execution Engine

Stage 2.2 extends the editor with a bounded, durable runtime. Activated runs
pin an immutable executable version and persist the run plus every node step in
`automation_studio_runs` and `automation_studio_steps`. The worker recovers
leased work, resumes pending runs, and enforces a 100-step run limit, causal
depth limit of 5, bounded retries, idempotency keys, tenant scope, and safe
trigger-input limits. User-supplied code, arbitrary loops, live outbound
delivery, and external provider calls remain unsupported.

The executable validator is stricter than the design validator: it rejects
unknown configuration, invalid field/reference targets, fan-in, ambiguous
paths, missing conditional branches, terminal exits with outgoing edges,
approval bypasses, unavailable nodes, and unsafe credential-shaped input.
Consequential CRM mutations are approval-bound to the exact operation payload;
approval resume verifies the stored payload hash before applying it. Rejection,
cancellation, retry, and duplicate delivery are explicit persisted states.
An internal task does not require approval by itself. When a graph places a
human approval node directly before `create_task`, as the client onboarding
checklist does, the task arguments are bound to that approval and recorded with
the `create_task` action. An approval whose payload changed or that expired
ends its run as `failed` without executing the bound operation.

Supported Stage 2.2 nodes are bounded triggers, conditions/branches, task
creation, lead updates/assignment behind approval, deterministic inquiry
classification and lead scoring, draft-only communication artifacts, human
approval, failure handling, and terminal controls. Email/calendar/webhook
delivery, n8n, risk detection, and provider-backed inference remain
design-only or unavailable.

The canonical UI now exposes activation, manual run input, persisted run
history, step state, approval binding, cancellation, retry, and bounded polling
of server state. It does not simulate progress. CRM, inbox, and intelligence
events dispatch into the runtime only for active workflows and retain their
existing legacy paths.

Stage 2.2 qualification results are recorded in `docs/product-readiness.md`
after the final regression, isolated deployment, dependency, secret, and CI
checks. The Stage 2.3 boundary remains explicit: no SaaS onboarding, public
deployment, paid inference, or external live actions are enabled.

## ATLAS 2.0 Stage 2.3 — Templates, debugging, and product acceptance

Stage 2.3 completes the bounded Automation Studio product surface without
replacing the Stage 2.2 runtime. Six executable template families are
available with explicit business outcome, required data, permissions,
approval, trigger, configuration, compatibility, and limitation metadata.
Instantiation uses an allowlisted server contract and never stores
credentials in a graph.

The canonical React Flow UI supports template search and categories, a
new-from-template lifecycle, immutable historical run graphs, state and
trigger filters, bounded polling, and persisted step inspection for input,
output, errors, attempts, and approval references. The browser qualification
covered draft save/reload and a template-to-publish/activate/run/inspect
journey. No arbitrary code, loops, external delivery, paid inference, or
public inference was enabled.

Stage 2.3 local qualification: backend `619 collected / 615 passed / 4
skipped / 0 failed`; automation group `66 passed`; migrations `2 passed`;
frontend unit `6 passed`; canonical Studio browser journeys `2 passed`;
Ruff, mypy, lint, typecheck, build, and high-severity npm audit passed. GitHub
Actions run [46416968898](https://github.com/Ibrahem-Ali-99/ATLAS/actions/runs/46416968898)
for commit `10075b351da504f3349be70756312aeea2da1f0e` completed successfully;
API, browser, web, containers, dependency-audit, secrets, and legacy-web all
passed. The repository Alembic head remains `20261129_0062`. Stage 3 is not
started.
