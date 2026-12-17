# Durable knowledge-ingestion worker

Document uploads and reindex requests create an `ingestion_jobs` row in the same database transaction as the document state. The API no longer performs indexing in a request-bound `BackgroundTasks` callback.

Start one worker from `apps/api` with:

```powershell
.\.venv\Scripts\python.exe -m app.scripts.knowledge_worker
```

The worker claims queued jobs with PostgreSQL `FOR UPDATE SKIP LOCKED`, leases each claim for 60 seconds, and records a heartbeat. Expired leases are eligible for recovery. Definitive failures retry with bounded exponential backoff up to three attempts, then become `failed` with a sanitized message. Successful jobs become `succeeded` after the document reaches `ready`.

Inspect a document job through the organization-scoped endpoint:

```text
GET /api/v1/organizations/{organization_id}/documents/{document_id}/job
```

The endpoint returns status, attempts, timestamps, and safe failure text only. It does not return document contents, provider credentials, or embedding payloads.

Runtime multi-worker, crash/restart, and tenant-isolation verification requires the disposable PostgreSQL environment; it must not be run against staging.

## Replacement and failure semantics (Phase 3.2)

- Replacing a document's content stages the new file at a versioned path
  (`<name>.v<N>`) and records `source_metadata.pending_replacement`. The old chunks and file are
  not touched. The document is `pending` (hidden from search) while indexing runs.
- On success, one transaction swaps the chunks and applies the new filename, hash, version and
  storage path; the retired file is removed after commit.
- If indexing fails, the previous version stays searchable and the document message reads
  "Replacement not indexed: ... The previous version is still searchable." After the final
  attempt the staged file is discarded. A job whose document ends with an error is reported as
  `retrying`/`failed`, never `succeeded`.
- A document with a pending replacement is busy (409 `document_busy`) for further edits.
- Plain `.txt` is split on ALL-CAPS and short numbered headings (falls back to one block).
  Chunk text is embedded and full-text indexed together with its section path; stored content
  and citations are unchanged.
