"""Phase 3.2: replacement indexing, job truthfulness and duplicate detection."""

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.identity.models import MembershipRole
from app.domains.knowledge.models import (
    Chunk,
    Document,
    DocumentStatus,
    IngestionJob,
    IngestionJobStatus,
)
from app.domains.knowledge.retrieval import search_chunks
from app.domains.knowledge.service import claim_ingestion_job, run_ingestion_job
from app.integrations.language import get_embedding_client
from tests.ai_clients import HashEmbeddingClient
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf, _org


class BrokenEmbedder:
    """Provider outage: every call fails with an application error."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise AppError(502, "embedding_unavailable", "The embedding provider is unavailable")


class FlakyEmbedder(HashEmbeddingClient):
    def __init__(self, failures: int) -> None:
        self.failures = failures

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.failures > 0:
            self.failures -= 1
            raise AppError(502, "embedding_unavailable", "The embedding provider is unavailable")
        return super().embed(texts)


def _run(embedder: object) -> IngestionJob | None:
    worker_id = f"p32-{uuid.uuid4()}"
    job = claim_ingestion_job(worker_id)
    if job is None:
        return None
    run_ingestion_job(job, worker_id, embedder)  # type: ignore[arg-type]
    return job


def _setup(client: TestClient, db: Session) -> tuple[str, dict[str, str], str]:
    client.app.dependency_overrides[get_embedding_client] = lambda: HashEmbeddingClient()
    user = make_user(db, "p32@example.com")
    org = make_organization(db, "P32", f"p32-{uuid.uuid4().hex[:8]}")
    make_membership(db, user, org, MembershipRole.admin)
    session = login(client, "p32@example.com", PASSWORD)
    headers = _csrf(session)
    root = _org(session)
    uploaded = client.post(
        f"/api/v1/organizations/{root}/documents",
        files={"file": ("policy.txt", b"The harbour gate code is ALPHA-7731.", "text/plain")},
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    _run(HashEmbeddingClient())
    return root, headers, uploaded.json()["id"]


def _search(db: Session, root: str, query: str) -> list[str]:
    org_id = db.scalar(select(Document.organization_id).limit(1))
    assert org_id is not None
    return [row.content for row in search_chunks(db, org_id, query, HashEmbeddingClient(), limit=5)]


def test_failed_replacement_keeps_the_previous_version_searchable(
    client: TestClient, db: Session
) -> None:
    root, headers, document_id = _setup(client, db)
    replaced = client.post(
        f"/api/v1/organizations/{root}/documents/{document_id}/content",
        files={"file": ("policy.txt", b"The harbour gate code is BRAVO-9942.", "text/plain")},
        headers=headers,
    )
    assert replaced.status_code == 200, replaced.text
    # Exhaust every retry with a provider outage.
    for _ in range(3):
        _run(BrokenEmbedder())
        job = db.scalar(select(IngestionJob))
        assert job is not None
        db.refresh(job)
        job.next_attempt_at = job.created_at
        db.commit()
    db.expire_all()
    document = db.get(Document, uuid.UUID(document_id))
    job = db.scalar(select(IngestionJob))
    assert document is not None and job is not None
    assert document.status == DocumentStatus.ready, document.error_message
    assert document.error_message and "previous version" in document.error_message
    assert job.status == IngestionJobStatus.failed
    assert document.version_number == 1
    assert any("ALPHA-7731" in text for text in _search(db, root, "harbour gate code"))
    assert not any("BRAVO-9942" in text for text in _search(db, root, "harbour gate code"))
    preview = client.get(f"/api/v1/organizations/{root}/documents/{document_id}/preview")
    assert "ALPHA-7731" in preview.json()["excerpt"]
    stored = Path(document.storage_path)
    assert stored.read_bytes() == b"The harbour gate code is ALPHA-7731."
    assert not list(stored.parent.glob(f"{stored.name}.v*"))


def test_replacement_retries_and_swaps_atomically_once_the_provider_recovers(
    client: TestClient, db: Session
) -> None:
    root, headers, document_id = _setup(client, db)
    client.post(
        f"/api/v1/organizations/{root}/documents/{document_id}/content",
        files={"file": ("policy.txt", b"The harbour gate code is BRAVO-9942.", "text/plain")},
        headers=headers,
    )
    flaky = FlakyEmbedder(failures=1)
    _run(flaky)
    db.expire_all()
    job = db.scalar(select(IngestionJob))
    assert job is not None and job.status == IngestionJobStatus.retrying
    # Between attempts the old version is still the searchable one.
    assert any("ALPHA-7731" in text for text in _search(db, root, "harbour gate code"))
    job.next_attempt_at = job.created_at
    db.commit()
    _run(flaky)
    db.expire_all()
    document = db.get(Document, uuid.UUID(document_id))
    assert document is not None and document.status == DocumentStatus.ready
    assert document.error_message is None and document.version_number == 2
    texts = _search(db, root, "harbour gate code")
    assert any("BRAVO-9942" in text for text in texts)
    assert not any("ALPHA-7731" in text for text in texts)
    count = db.scalar(
        select(func.count()).select_from(Chunk).where(Chunk.document_id == document.id)
    )
    assert count == 1  # no duplicate or partially visible chunks
    assert Path(document.storage_path).read_bytes() == b"The harbour gate code is BRAVO-9942."


def test_failed_reindex_is_not_reported_as_a_successful_job(
    client: TestClient, db: Session
) -> None:
    root, headers, document_id = _setup(client, db)
    marked = client.post(
        f"/api/v1/organizations/{root}/documents/{document_id}/reindex", headers=headers
    )
    assert marked.status_code == 200
    _run(BrokenEmbedder())
    db.expire_all()
    job = db.scalar(select(IngestionJob))
    document = db.get(Document, uuid.UUID(document_id))
    assert job is not None and document is not None
    assert job.status in {IngestionJobStatus.retrying, IngestionJobStatus.failed}
    assert job.error_message
    assert document.status == DocumentStatus.ready  # the previous index stays searchable
    assert any("ALPHA-7731" in text for text in _search(db, root, "harbour gate code"))


def test_a_document_with_a_pending_replacement_is_busy(client: TestClient, db: Session) -> None:
    root, headers, document_id = _setup(client, db)
    first = client.post(
        f"/api/v1/organizations/{root}/documents/{document_id}/content",
        files={"file": ("policy.txt", b"The harbour gate code is BRAVO-9942.", "text/plain")},
        headers=headers,
    )
    assert first.status_code == 200
    second = client.post(
        f"/api/v1/organizations/{root}/documents/{document_id}/content",
        files={"file": ("policy.txt", b"The harbour gate code is CHARLIE-1.", "text/plain")},
        headers=headers,
    )
    assert second.status_code == 409 and second.json()["error"]["code"] == "document_busy"


def test_duplicate_detection_uses_stored_digests_not_file_reads(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, headers, _document_id = _setup(client, db)
    reads = {"count": 0}
    original = Path.read_bytes

    def counting(self: Path) -> bytes:
        reads["count"] += 1
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", counting)
    again = client.post(
        f"/api/v1/organizations/{root}/documents",
        files={"file": ("copy.txt", b"The harbour gate code is ALPHA-7731.", "text/plain")},
        headers=headers,
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "duplicate_document"
    assert reads["count"] == 0
