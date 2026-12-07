# Architecture

ATLAS 2.0 is a modular monolith. One FastAPI process owns identity, CRM, knowledge, the Assistant, Intelligence Center detection, Automation Studio execution, approvals, billing entitlements, and industry configuration. The canonical client is `apps/web-rebuild`. PostgreSQL with pgvector is the system of record. n8n, live email, WhatsApp, Google Calendar, Stripe, and a connected chat model are optional integrations. They are not required to install the product, and the default configuration does not enable live external operations.

An inquiry can be investigated from retrieved documents and CRM rows. A consequential CRM write, customer message, or external action stops on a stored approval. Automation Studio executes a published graph inside the API. The legacy workflow tables and the optional n8n callback path remain for the earlier lead and follow-up flows. Where a stage note below says a runtime was not enabled yet, the later stage section is the current behavior.

## Current topology

```mermaid
flowchart LR
  browser[Browser]
  web[Next.js canonical client]
  api[FastAPI modular monolith]
  db[(PostgreSQL and pgvector)]
  files[Upload storage]
  browser --> web
  web -->|same origin /api| api
  api --> db
  api --> files
```

Optional integrations sit beside that core. A missing provider fails closed. It does not become part of the mandatory install.

```mermaid
flowchart TD
  api[FastAPI]
  llm[Private chat or embedding provider]
  smtp[Sandbox or approved email]
  stripe[Sandbox billing provider]
  n8n[Optional n8n]
  calendar[Optional calendar provider]
  api -.-> llm
  api -.-> smtp
  api -.-> stripe
  api -.-> n8n
  api -.-> calendar
```

Identity and tenant authorization:

```mermaid
flowchart TD
  cookie[HttpOnly session cookie]
  user[User row]
  membership[Membership in the path organization]
  role[Admin or staff role]
  operator[Platform operator row]
  cookie --> user
  user --> membership
  membership --> role
  user --> operator
```

A path organization id is a lookup key. The server loads the membership for the authenticated user. Platform operator authority is a separate persisted row. A workspace administrator does not inherit it.

Intelligence and evidence:

```mermaid
flowchart LR
  question[Assistant question]
  retrieval[Tenant retrieval]
  evidence[Document and CRM evidence]
  answer[Grounded answer or refusal]
  detector[Rule-based detectors]
  insight[Intelligence Center insight]
  question --> retrieval --> evidence --> answer
  records[Stored CRM and tasks] --> detector --> insight
```

Deterministic qualification uses the `double` provider. A private provider is used only when configured. Detector output is rule-based. Neither one is an unrestricted model-quality claim.

Automation Studio and approval:

```mermaid
flowchart TD
  template[Governed template]
  draft[Draft graph]
  published[Immutable published version]
  run[Durable run]
  approval[Approval for a consequential step]
  result[Persisted business result]
  template --> draft --> published --> run
  run --> approval --> result
```

Billing enforcement reads the organization subscription and the usage ledger. Sandbox mode does not create a live charge. Industry configuration writes tenant-scoped pack state, typed CRM fields, and dashboard calculations. Applying a pack does not activate a workflow.

## Backend

`apps/api` is a FastAPI application. HTTP routes live under `/api/v1`. Domain code lives in `app/domains/identity`, `app/domains/crm`, `app/domains/knowledge`, `app/domains/assistant`, `app/domains/agents`, `app/domains/approvals`, and `app/domains/automation`. Shared configuration, database sessions, logging, errors, and session cookies live in `app/core`. OpenAI-compatible chat and embedding clients, the SMTP transport, the simulated calendar, and the n8n client live in `app/integrations`. The read-only MCP server is `python -m app.mcp_server`. The API launches that process with the project virtualenv's Python, or with `ATLAS_MCP_PYTHON` when that interpreter is set. Startup refuses to serve if the selected interpreter cannot import the MCP package.

n8n is an external workflow runner. It receives lead events and calls ATLAS webhooks. n8n answers that delivery before it calls back, so a restart marks an accepted lead run `needs_attention` until the matching callback completes it. The scheduled follow-up lists organization-scoped leads and opens a pending approval. It does not send email. LangGraph still owns inquiry reasoning and the approval pause. Lead scores, analytics, and local traces are stored for the caller's organization. Success and failure of an external action are stored on the execution record.

Webhook signing secrets are sealed with a key derived from `ATLAS_SECRET_KEY` before they are stored. The create response returns the secret once. Later reads, including the automations snapshot, do not include it. Rotating `ATLAS_SECRET_KEY` makes an existing sealed secret unreadable until the integration key is created again. A value stored before sealing still verifies, and it should be replaced.

The webhook rate limit counts requests in the API process that received them. The default is 30 requests per minute for each integration key and is not shared with another process. Login throttles are stored in PostgreSQL since migration `20261129_0059`, so they survive a process restart. The login address is the TCP peer, not `X-Forwarded-For`.

`ATLAS_PUBLIC_DEMO=true` refuses a paid model key, live email, an n8n URL, and the development seed. The seed also refuses `ATLAS_ENVIRONMENT=production` because it resets the example passwords.

## Authorization

A session cookie identifies the user. Organization access is loaded from `memberships` for that user. A path organization id is only a lookup key. Roles are `admin` and `staff` on the membership row. CRM, knowledge, assistant, agent, and approval routes require that membership. Mutations also require the CSRF token. Conversations are limited to the user who created them. The assistant can read CRM records and cannot change them. Approving or rejecting an agent action requires the admin role. The agent graph has no approval tool.

## Data

PostgreSQL is provided by the `pgvector/pgvector` image. Migration `0001` enables `vector` and creates the identity tables. `0002` adds companies, contacts, leads, inquiries, and interactions. `0003` adds documents and chunks, including a `vector(1536)` embedding and a full-text `search_vector`. `0004` adds conversations, messages, and message sources. `0005` adds agent runs, agent events, and approvals. `0006` adds the `needs_attention` approval status. `0007` adds webhook keys, workflow runs, execution intents, email deliveries, and simulated calendar bookings. LangGraph also creates its own checkpoint tables in the same database the first time a run starts.

Document files are stored on disk under `ATLAS_STORAGE_DIR`, or `var/atlas-storage` when that setting is empty. Ingestion runs after the upload response, extracts PDF or text content, chunks it with page numbers when the extractor provides them, and writes embeddings. On startup the API indexes documents still marked pending or processing. Replacement of chunks and the ready status commit together, so a repeated run does not duplicate passages. A failed reindex keeps the previous chunks when they exist.

Retrieval mixes cosine distance and Postgres full-text rank, and it only returns chunks from the caller's organization. `ATLAS_MAX_COSINE_DISTANCE` defaults to 0.55, where distance is 1 - cosine similarity. Neighbors farther than that are not candidates. A returned chunk is kept as model context when it shares a content word with the query, or when a vector-only neighbor is at or below distance 0.45. A full-text match is one way that shared wording is detected. One content word is enough, so a question with extra unmatched words can still return the passage it names. That line sits between measured relevant paraphrases (0.37–0.43) and an unsupported address question (0.48) for nomic-embed-text. Rank position alone does not put a neighbor into that context. Stored citations are chosen later, from the answer text. The same rule applies at 768 and 1536 dimensions.

## Models

Chat and embeddings use configurable OpenAI-compatible HTTP endpoints (`ATLAS_LLM_*` and `ATLAS_EMBEDDING_*`). `openai` and `groq` share the chat client. `openai` and `ollama` share the embedding client. `double` is the deterministic stand-in. Stored widths are 1536 (`chunks.embedding`) and 768 (`chunks.embedding_768`). A query uses the column that matches `ATLAS_EMBEDDING_DIMENSIONS` and the stored `embedding_model`. Responses must contain one vector of the configured width per input, ordered by the provider's `index`. Token counts are stored on the local trace when the provider includes a `usage` object. The chat request does not ask the stream for usage, so an OpenAI chat trace often has no token count. An embedding response that includes usage is stored against the embedding model, and a chat chunk that includes usage is stored against the chat model. Cost is stored only when both prices are configured. An empty API key returns `llm_unconfigured` or `embedding_unconfigured`. Retrieved document and CRM rows are context for the model. A stored citation is a row that contains a number, code, email, or distinctive word the answer states. Retrieval rank is not a citation. The model does not choose the stored ids. A specific fact that appears in none of the supplied rows is replaced, in the stored message, with a sentence that the fact could not be confirmed, and no citation is stored. When retrieved rows are present, the server reads the model stream and does not send those tokens. It checks the completed draft, then emits the stored text in `done`. The client shows a checking state and does not render that draft. A turn with no retrieved rows can still send tokens as they arrive. If neither documents nor CRM records match, the assistant stores a refusal and does not call the model.

## Provenance

Business records carry `origin`: `operational`, `demo`, `evaluation`, or `unknown`. The value is stored on the row. An organization is not itself one of those kinds, because one tenant can hold all four. A document or CRM name is not used to choose an origin. Migration `20261122_0011` adds the column and sets every existing row to `unknown`. It does not relabel historical rows. A user create defaults to `operational` unless the request names another origin. An agent run copies the inquiry. An approval copies the run. A lead created by that approval copies the approval. Updating a lead does not change its origin. An n8n callback updates workflow status and leaves the lead origin in place. Reindexing a document changes chunks and status, not origin. New seed rows are written as `demo`. A row the seed already found is left as stored. Analytics, workflow history, monitoring lists, and the agent-run list default to `operational`. `scope=all` includes every origin. `scope=unknown` is the legacy view.

## Agent

An agent run loads one inquiry for the caller's organization, asks the configured chat model for a JSON classification, and reads company knowledge and CRM through MCP. The chat client reads server-sent `data:` lines and keeps `choices[0].delta.content`. A non-empty `data:` payload other than `[DONE]` must be JSON, or the call fails. Empty `data:` lines, comments, and events with no text are ignored. Tool-call fragments are ignored. The classification must be one JSON object, with an optional markdown fence, or the run fails. MCP tools return JSON text. A non-JSON tool body fails the call. The MCP server process is bound to that organization. Its tools are `find_contact`, `get_lead`, and `search_company_knowledge`. The knowledge event keeps every tool hit. `evidence` is the subset whose text contains a fact from the classification. That subset does not change the proposal or the approval pause. They do not accept an organization id and they do not write. If the chat key is empty, the run is stored as failed with `llm_unconfigured` and no classification is invented.

The graph then proposes a lead create or update, a customer response, and an appointment. Those proposals are approval rows with a hash of the payload. The run pauses. An admin approves or rejects with the CSRF token. A lead create or update commits the CRM row and the `executed` approval in one transaction. A crash before that commit leaves the approval `approved` and writes nothing. A row already stuck in `executing` from an older process is marked `needs_attention` and is not applied again.

A customer response or appointment is an external action. Approval first stores an execution intent with the payload and a stable idempotency key. One worker claims it. SMTP delivery uses Mailpit or another local server while email mode is `sandbox`. A timeout is `needs_attention` and is not sent again. A refused connection can be tried twice. The calendar adapter in this release is `simulation`: bookings are rows in ATLAS, with no provider event id, and can be cancelled. A rejected or expired approval creates no intent and sends nothing. This is at-least-once delivery with reconciliation. It is not an exactly-once guarantee.

`ATLAS_APPROVAL_TTL_HOURS` defaults to 24. Tool reads retry up to three times. CRM writes are not retried.

## Lead scores, analytics, and diagnostics

Lead scoring trains on a documented synthetic dataset (`lead-synthetic-1`). The label uses a hidden budget band that is not a model feature, and lead status is not a feature. Logistic regression and a shallow decision tree are compared with a referral rule on a held-out fold. The served probability is sigmoid-calibrated on the training fold when that fit succeeds. The artifact lives under `var/atlas-models`, outside the upload directory, and the API does not return its path. A stored prediction is advisory. It does not change the lead, create an approval, or authorize an external action. The score is a synthetic-data demonstration, not a measurement of real conversion. The explanation describes the model that produced the label. A decision tree contributes the splits on the served path. Logistic coefficients are shown only when that model is the one being served. Uploaded documents are not loaded as model artifacts.

Analytics reads the caller's organization. Conversion is won divided by won plus lost. Open leads are excluded, and the rate is absent when that denominator is zero. The lead trend is the last 30 UTC days, including days with zero. There is no revenue metric.

Operation traces are stored locally. Langfuse export runs only when both keys are set, and a Langfuse failure leaves the local row in place with status `unavailable`. Token cost is stored only when the provider reported usage and both prices are configured. Traces omit prompt text, document text, and credential fields. The evaluation suite is a versioned set of deterministic checks. Its results are not live-model accuracy.

## Frontend

`apps/web-rebuild` is the canonical Next.js App Router client of the API and the client used by staging, production, and portfolio Compose. Authenticated pages call `/api/v1/auth/me`. CRM, knowledge, the assistant, agent runs, approvals, workflows, analytics, and monitoring call the organization routes with the session cookie. Workflows shows automation status, recent runs, sandbox email, and simulated bookings. It does not embed the n8n editor. Analytics and overview counts come from the analytics endpoint. An organization with no leads or inquiries sees an empty state. `apps/web` is retained as a legacy client while useful coverage is migrated; it is not a deployment target.

The Stage 2.1 Automation Studio is a separate tenant-scoped design surface in
`apps/web-rebuild`. Its React Flow canvas persists typed graph JSON through the
FastAPI Automation Studio API. PostgreSQL owns draft and published version
records; the server registry and validator are authoritative. Legacy
`workflow_definitions` remain intact and are exposed only as read-only
compatibility data. Stage 2.1 did not enable a graph runtime. Stage 2.2, documented below, is the current bounded runtime.

## Engineering standards

Ruff, mypy, pytest, ESLint, the Next.js build, TypeScript, and gitleaks run in `.github/workflows/ci.yml` and `scripts/check.ps1`. The canonical browser walkthrough is `npm run e2e` in `apps/web-rebuild`; retained legacy checks run separately in `apps/web`. Deployment, the demo script, and the case study are in `docs/deployment.md`, `docs/demo.md`, and `docs/case-study.md`.

## Diagrams

```mermaid
flowchart LR
  browser[Browser]
  web[Next.js]
  api[FastAPI]
  db[(PostgreSQL)]
  n8n[n8n]
  mail[Sandbox SMTP]
  browser --> web
  browser --> api
  api --> db
  api --> n8n
  api --> mail
```

## Stage 2.2 durable automation execution

The canonical Automation Studio runtime is a separate bounded execution path
from the legacy workflow compatibility layer. An activated workflow pins an
immutable executable graph version; `automation_studio_runs` is the durable
run state and `automation_studio_steps` is the durable per-node state. The
worker leases, resumes, retries, and recovers these records before processing
legacy scheduled work. CRM, inbox, and intelligence event adapters dispatch
only to tenant-scoped active Studio workflows.

The runtime is a sequential DAG interpreter with no user code evaluation,
loops, live external delivery, or provider calls. Validation enforces bounded
configuration, safe references, one trigger, explicit branch paths, terminal
nodes, causal depth, step count, idempotency, and approval precedence.
Approval records bind to the exact consequential operation payload and resume
verifies the payload hash before mutation.

Stage 2.3 adds a governed template catalog above this runtime. Each template
declares its supported trigger, required business data, user configuration,
permissions, approval boundary, and limitations. Server-side instantiation
deep-copies only allowlisted configuration into a graph; credentials and
arbitrary integration references are rejected. Run responses include the
immutable version graph that produced the run, allowing the canonical UI to
render historical execution accurately while step history exposes persisted
inputs, outputs, failures, retries, and approval references.

## Stage 3.1 self-service identity and workspace lifecycle

Self-service registration is an explicit configuration switch and is disabled
by default. Registration creates an Argon2-hashed password and an unverified
user, then delivers only a sandbox verification message. Verification tokens
are stored as SHA-256 hashes with expiry, revocation, and one-use state. Login
and workspace creation require `email_verified_at`; generic responses and a
persistent database-backed flow limiter avoid account enumeration and restart
reset loopholes.

Workspace creation is a single transaction keyed by a required
`Idempotency-Key`. It creates the organization, admin membership, onboarding
setup, agent configuration, free sandbox subscription, provisioning record,
and audit events together. The frontend never assigns a workspace id from
client input: after verification and login, the API session determines whether
the user needs the three-step onboarding screen. All organization routes still
resolve membership server-side, including users with multiple workspaces.

The onboarding UI persists company profile, team size, timezone, locale,
currency, description, and bounded business goals before entering the canonical
workspace shell. Invitation and password-recovery delivery use the existing
sandbox transport; no live external delivery is enabled by Stage 3.1.

## Stage 3.2 subscription and usage authority

Subscription state is persisted per organization in `OrganizationSubscription`.
The API resolves the effective plan from active subscription state, keeps
pending checkout and period-end changes distinct from entitlements, and
reconciles provider events by monotonic creation time plus event id. Product
allowance accounting is recorded in `billing_usage_ledger` with a unique
event key, logical operation id, reservation state, period bounds, and
provenance. Row locking serializes concurrent reservations for the same
organization; released reservations are not replayable under the same event
key. Seats, non-archived document bytes, logical AI requests, and active
workflow definitions are measured separately from the internal concurrent
workflow execution safeguard. Sandbox transitions are deterministic and
never grant live external operations or public inference.

## Stage 3.3 administration and workspace lifecycle

`Organization.lifecycle_status` is `active` or `suspended`. Membership
authorization still resolves from the session user and path organization id.
Suspended workspaces reject mutating member requests except leave and billing
cancel/resume. Background workers and Intelligence Center detection skip
suspended organizations. Permanent customer-data deletion is not implemented.

Periodic Intelligence detection is scheduled from persisted runs. Each worker
checks every 30 seconds, and a workspace runs only when its last periodic run
is at least five minutes old, under the workspace's detection lock. Additional
API processes sharing a database therefore add no periodic runs. A secondary
loopback API for verification starts through `app.scripts.qualification_api`,
which skips startup recovery and background workers entirely.

Platform operators are a separate persisted identity (`platform_operators`).
They are provisioned by an existing-account grant or by listing emails in
`ATLAS_PLATFORM_OPERATOR_EMAILS`. Organization administrators never inherit
this capability. Platform routes under `/api/v1/platform` expose aggregate
metrics, a paginated directory, authorized metadata, health, and audited
suspend/restore. Customer business records stay out of that directory.

Audit events for workspace actions remain in `audit_events`. Platform
administrative actions are stored in `platform_admin_events` with actor,
target organization, reason, before/after state, and outcome.

A persisted platform-operator row is authoritative. After `revoked_at` is
set, bootstrap emails in `ATLAS_PLATFORM_OPERATOR_EMAILS` do not regrant
access on that database. Remove the email from the environment as well so a
fresh database does not bootstrap the grant again.

## Stage 4.1 industry configuration

Industry packs are versioned Pydantic documents in
`app/domains/industry/catalog.py`. Applying a pack writes
`organization_industry_state`, additive pipeline stages when none exist,
tenant-scoped CRM field definitions, and detector-setting overlays. Pack
application does not instantiate or activate Automation Studio workflows.
Existing customized pipelines conflict rather than being replaced. Custom
field values are JSON with a closed set of field types. Dashboard metrics use a
closed `calculation_type` registry. The catalog ships `general-business`,
`professional-services`, `real-estate`, and `digital-agency` at version 1.0.
Incompatible pack switching is not supported. The public site and visitor
demo present one interactive Harbor workspace plus screenshot walkthroughs of
the industry packs. Additional packs can be added to the same registry without
a second application.

```mermaid
flowchart TD
  inquiry[Inquiry]
  agent[LangGraph agent]
  mcp[MCP read tools]
  approval[Stored proposal]
  admin[Admin decision]
  crm[CRM write]
  workflow[n8n and sandbox email]
  inquiry --> agent
  agent --> mcp
  agent --> approval
  approval --> admin
  admin --> crm
  crm --> workflow
```
