import hashlib
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.errors import AppError
from app.domains.knowledge.chunking import chunk_blocks, embedding_text
from app.domains.knowledge.extract import extract_blocks, extract_text
from app.domains.knowledge.models import (
    Chunk,
    Document,
    DocumentStatus,
    IngestionJob,
    IngestionJobStatus,
)
from app.domains.knowledge.vectors import (
    index_identity,
    lock_embedding_index,
    store_chunk_embedding,
)
from app.domains.provenance.origin import Origin
from app.integrations.language import EmbeddingClient, get_embedding_client
from app.integrations.resolver import resolve_settings

logger = structlog.get_logger(__name__)
ALLOWED_TYPES = {
    "application/pdf",
    "text/plain",
    "text/markdown",
    "text/csv",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",
}


def list_documents(
    db: Session,
    organization_id: uuid.UUID,
    *,
    q: str | None,
    page: int,
    page_size: int,
    status: DocumentStatus | None = None,
    file_type: str | None = None,
    include_archived: bool = False,
) -> tuple[list[Document], int]:
    from app.domains.crm.service import page_bounds

    safe_page, safe_size = page_bounds(page, page_size)
    query = select(Document).where(Document.organization_id == organization_id)
    if not include_archived:
        query = query.where(Document.archived_at.is_(None))
    if q and q.strip():
        term = q.strip()
        query = query.where(
            or_(
                Document.title.icontains(term, autoescape=True),
                Document.filename.icontains(term, autoescape=True),
            )
        )
    if status is not None:
        query = query.where(Document.status == status)
    if file_type is not None:
        query = query.where(
            func.lower(Document.filename).endswith(f".{file_type}", autoescape=True)
        )
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = db.scalars(
        query.order_by(Document.created_at.desc(), Document.id.desc())
        .offset((safe_page - 1) * safe_size)
        .limit(safe_size)
    ).all()
    return list(rows), int(total)


def get_document(db: Session, organization_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    document = db.scalar(
        select(Document).where(
            Document.id == document_id, Document.organization_id == organization_id
        )
    )
    if document is None:
        raise AppError(404, "not_found", "Resource not found")
    return document


def store_upload(
    db: Session,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    filename: str,
    media_type: str,
    payload: bytes,
    origin: Origin = Origin.operational,
) -> Document:
    safe_name = _accepted_upload(filename, media_type, payload)
    digest = hashlib.sha256(payload).hexdigest()
    duplicate = _duplicate_document(db, organization_id, digest)
    if duplicate is not None:
        raise AppError(
            409,
            "duplicate_document",
            f"This file is already in the library as {duplicate.title}",
        )
    document = Document(
        organization_id=organization_id,
        uploaded_by=user_id,
        title=Path(safe_name).stem[:200] or safe_name[:200],
        filename=safe_name[:255],
        media_type=_media_type_for(safe_name, media_type),
        byte_size=len(payload),
        storage_path="",
        status=DocumentStatus.pending,
        origin=origin,
        content_sha256=digest,
        document_type=_document_type(safe_name),
        source_metadata={"format": _document_type(safe_name), "parser_version": "phase2b-1"},
    )
    db.add(document)
    db.flush()
    path = _storage_path(organization_id, document.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    document.storage_path = str(path)
    db.add(
        IngestionJob(
            organization_id=organization_id,
            document_id=document.id,
            idempotency_key=f"document:{document.id}:v1",
        )
    )
    db.commit()
    db.refresh(document)
    return document


def delete_document(db: Session, organization_id: uuid.UUID, document_id: uuid.UUID) -> None:
    lock_embedding_index(db, organization_id)
    document = get_document(db, organization_id, document_id)
    path = Path(document.storage_path)
    db.execute(delete(IngestionJob).where(IngestionJob.document_id == document.id))
    db.delete(document)
    db.commit()
    _unlink_stored(path)


def archive_document(db: Session, organization_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    document = get_document(db, organization_id, document_id)
    if document.archived_at is not None:
        return document
    _require_idle(document)
    lock_embedding_index(db, organization_id)
    db.execute(delete(Chunk).where(Chunk.document_id == document.id))
    document.archived_at = datetime.now(UTC)
    db.commit()
    db.refresh(document)
    return document


def restore_document(db: Session, organization_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    document = get_document(db, organization_id, document_id)
    if document.archived_at is None:
        raise AppError(409, "document_active", "This document is already in the library")
    digest = _known_digest(document)
    if digest is not None:
        document.content_sha256 = digest
        duplicate = _duplicate_document(db, organization_id, digest, ignore_id=document.id)
        if duplicate is not None:
            raise AppError(
                409,
                "duplicate_document",
                f"The library already has this file as {duplicate.title}",
            )
    document.archived_at = None
    return mark_reindex(db, organization_id, document.id)


def replace_document(
    db: Session,
    organization_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    filename: str,
    media_type: str,
    payload: bytes,
) -> Document:
    document = get_document(db, organization_id, document_id)
    if document.archived_at is not None:
        raise AppError(409, "document_archived", "Restore this document before replacing the file")
    _require_idle(document)
    safe_name = _accepted_upload(filename, media_type, payload)
    digest = hashlib.sha256(payload).hexdigest()
    if _known_digest(document) == digest:
        document.content_sha256 = digest
        db.commit()
        db.refresh(document)
        return document
    duplicate = _duplicate_document(db, organization_id, digest, ignore_id=document.id)
    if duplicate is not None:
        raise AppError(
            409,
            "duplicate_document",
            f"This file is already in the library as {duplicate.title}",
        )
    # Stage the new file beside the current one. Chunks, filename, digest and version stay
    # as they are until the worker has indexed the new file; then one transaction swaps
    # them. A failed replacement therefore leaves the previous version searchable.
    version = document.version_number + 1
    staged = _replacement_path(document, version)
    staged.parent.mkdir(parents=True, exist_ok=True)
    staged.write_bytes(payload)
    document.source_metadata = {
        **(document.source_metadata or {}),
        PENDING_KEY: {
            "version": version,
            "filename": safe_name[:255],
            "media_type": _media_type_for(safe_name, media_type),
            "document_type": _document_type(safe_name),
            "byte_size": len(payload),
            "sha256": digest,
        },
    }
    _queue_ingestion(db, document)
    db.commit()
    db.refresh(document)
    return document


def document_preview(
    db: Session, organization_id: uuid.UUID, document_id: uuid.UUID
) -> tuple[str, str, bool]:
    document = get_document(db, organization_id, document_id)
    stored = _stored_file(document.storage_path)
    if stored is None:
        raise AppError(404, "document_file_missing", "The stored file could not be read")
    pages = extract_text(document.filename, stored.read_bytes())
    text = "\n\n".join(page.strip() for _, page in pages if page.strip())
    limit = 4000
    return document.filename, text[:limit], len(text) > limit


def mark_reindex(db: Session, organization_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    document = get_document(db, organization_id, document_id)
    if document.archived_at is not None:
        raise AppError(409, "document_archived", "Restore this document before indexing it again")
    _queue_ingestion(db, document)
    db.commit()
    db.refresh(document)
    return document


def list_chunk_text(db: Session, organization_id: uuid.UUID, document_id: uuid.UUID) -> list[Chunk]:
    get_document(db, organization_id, document_id)
    return list(
        db.scalars(
            select(Chunk)
            .where(Chunk.document_id == document_id, Chunk.organization_id == organization_id)
            .order_by(Chunk.chunk_index.asc())
        ).all()
    )


def resume_incomplete_documents(embedder: EmbeddingClient | None = None) -> int:
    """Index documents still pending or processing after a restart.

    Chunks are replaced in the same transaction as the ready status, so a repeated
    run does not leave two copies of the same passage.
    """

    db = SessionLocal()
    try:
        document_ids = list(
            db.scalars(
                select(Document.id).where(
                    Document.status.in_([DocumentStatus.pending, DocumentStatus.processing])
                )
            ).all()
        )
    finally:
        db.close()
    db = SessionLocal()
    try:
        for document_id in document_ids:
            document = db.get(Document, document_id)
            if document is None:
                continue
            existing = db.scalar(
                select(IngestionJob).where(IngestionJob.document_id == document_id)
            )
            if existing is None:
                db.add(
                    IngestionJob(
                        organization_id=document.organization_id,
                        document_id=document_id,
                        idempotency_key=f"document:{document_id}:v1",
                    )
                )
            elif existing.status in {
                IngestionJobStatus.succeeded,
                IngestionJobStatus.failed,
            }:
                existing.status = IngestionJobStatus.queued
                existing.next_attempt_at = datetime.now(UTC)
                existing.error_message = None
                existing.lease_owner = None
                existing.lease_expires_at = None
            elif (
                existing.status == IngestionJobStatus.running
                and existing.lease_expires_at is not None
                and existing.lease_expires_at < datetime.now(UTC)
            ):
                existing.status = IngestionJobStatus.retrying
                existing.lease_owner = None
                existing.lease_expires_at = None
                existing.next_attempt_at = datetime.now(UTC)
        db.commit()
    finally:
        db.close()
    return len(document_ids)


def claim_ingestion_job(worker_id: str, lease_seconds: int = 60) -> IngestionJob | None:
    db = SessionLocal()
    try:
        now = datetime.now(UTC)
        job = db.scalar(
            select(IngestionJob)
            .where(
                IngestionJob.status.in_(
                    [
                        IngestionJobStatus.queued,
                        IngestionJobStatus.retrying,
                        IngestionJobStatus.running,
                    ]
                ),
                IngestionJob.next_attempt_at <= now,
                (IngestionJob.lease_expires_at.is_(None) | (IngestionJob.lease_expires_at < now)),
            )
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if job is None:
            db.rollback()
            return None
        if job.status == IngestionJobStatus.running and job.attempts >= job.max_attempts:
            _abandon(db, job)
            return None
        job.status = IngestionJobStatus.running
        job.attempts += 1
        job.lease_owner = worker_id
        job.lease_expires_at = now + timedelta(seconds=lease_seconds)
        job.heartbeat_at = now
        db.commit()
        db.refresh(job)
        return job
    finally:
        db.close()


def _abandon(db: Session, job: IngestionJob) -> None:
    """Stop retrying a job whose every attempt ended with its worker stopping."""

    job.status = IngestionJobStatus.failed
    job.lease_owner = None
    job.lease_expires_at = None
    job.error_message = "Indexing was interrupted on every attempt"
    document = db.get(Document, job.document_id)
    if document is not None:
        _record_failure(db, document, job.error_message)
        _discard_pending(document)
    db.commit()


@contextmanager
def _lease_renewed(job: IngestionJob, worker_id: str) -> Iterator[None]:
    """Keep the claim alive while indexing runs; it lapses if this process stops."""

    if job.lease_expires_at is None or job.heartbeat_at is None:
        yield
        return
    lease = job.lease_expires_at - job.heartbeat_at
    stop = threading.Event()

    def renew() -> None:
        while not stop.wait(lease.total_seconds() / 3):
            try:
                with SessionLocal() as db:
                    now = datetime.now(UTC)
                    db.execute(
                        update(IngestionJob)
                        .where(
                            IngestionJob.id == job.id,
                            IngestionJob.status == IngestionJobStatus.running,
                            IngestionJob.lease_owner == worker_id,
                        )
                        .values(lease_expires_at=now + lease, heartbeat_at=now)
                    )
                    db.commit()
            except Exception:
                logger.warning("knowledge_lease_renewal_failed", job_id=str(job.id))

    thread = threading.Thread(target=renew, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def retry_ingestion_job(
    db: Session, organization_id: uuid.UUID, document_id: uuid.UUID
) -> Document:
    document = get_document(db, organization_id, document_id)
    if document.archived_at is not None:
        raise AppError(409, "document_archived", "Restore this document before indexing it again")
    job = db.scalar(
        select(IngestionJob)
        .where(
            IngestionJob.document_id == document.id,
            IngestionJob.organization_id == organization_id,
        )
        .with_for_update()
    )
    if job is None:
        raise AppError(404, "ingestion_job_not_found", "No ingestion job exists for this document")
    if job.status not in {IngestionJobStatus.failed, IngestionJobStatus.retrying}:
        raise AppError(
            409,
            "ingestion_retry_not_allowed",
            "This ingestion job is not eligible for retry",
        )
    job.status = IngestionJobStatus.queued
    job.next_attempt_at = datetime.now(UTC)
    job.error_message = None
    job.lease_owner = None
    job.lease_expires_at = None
    document.status = DocumentStatus.pending
    document.error_message = None
    db.commit()
    db.refresh(document)
    return document


def run_ingestion_job(
    job: IngestionJob, worker_id: str, embedder: EmbeddingClient | None = None
) -> None:
    with _lease_renewed(job, worker_id):
        ingest_document(job.document_id, embedder, job_id=job.id, worker_id=worker_id)
    db = SessionLocal()
    try:
        document = db.get(Document, job.document_id)
        current = db.get(IngestionJob, job.id)
        if current is None:
            return
        now = datetime.now(UTC)
        owns_lease = db.scalar(
            select(IngestionJob.id).where(
                IngestionJob.id == job.id,
                IngestionJob.status == IngestionJobStatus.running,
                IngestionJob.lease_owner == worker_id,
                IngestionJob.lease_expires_at > now,
            )
        )
        if owns_lease is None:
            logger.warning("knowledge_ingestion_stale_completion", job_id=str(job.id))
            db.rollback()
            return
        current.lease_owner = None
        current.lease_expires_at = None
        current.heartbeat_at = now
        if (
            document is not None
            and document.status == DocumentStatus.ready
            and not document.error_message
        ):
            current.status = IngestionJobStatus.succeeded
            current.error_message = None
        else:
            current.error_message = (
                document.error_message
                if document and document.error_message
                else "Document was removed"
            )[:500]
            current.status = (
                IngestionJobStatus.failed
                if current.attempts >= current.max_attempts
                else IngestionJobStatus.retrying
            )
            current.next_attempt_at = datetime.now(UTC) + timedelta(
                seconds=min(300, 2**current.attempts)
            )
            if current.status == IngestionJobStatus.failed and document is not None:
                _discard_pending(document)
        db.commit()
    finally:
        db.close()


def ingest_document(
    document_id: uuid.UUID,
    embedder: EmbeddingClient | None = None,
    *,
    job_id: uuid.UUID | None = None,
    worker_id: str | None = None,
) -> None:
    db = SessionLocal()
    try:
        document = db.get(Document, document_id)
        if document is None:
            return
        document.status = DocumentStatus.processing
        document.error_message = None
        db.commit()
        pending = _pending(document)
        stored = _stored_file(
            str(_replacement_path(document, int(pending["version"])))
            if pending
            else document.storage_path
        )
        if stored is None:
            _record_failure(db, document, "The stored document could not be read")
            return
        payload = stored.read_bytes()
        source_name = str(pending["filename"]) if pending else document.filename
        source_type = str(pending["document_type"]) if pending else document.document_type
        blocks = extract_blocks(source_name, payload)
        try:
            strategy = (
                "section"
                if source_type in {"docx", "md", "markdown", "csv"}
                or any(block.section_path for block in blocks)
                else "fixed"
            )
            pieces = chunk_blocks(blocks, strategy=strategy)
        except ValueError:
            _record_failure(db, document, "Document is too long to index")
            return
        if not pieces:
            _record_failure(db, document, "No text could be extracted from the document")
            return
        resolved = resolve_settings(db, document.organization_id, "embedding")
        client = embedder or get_embedding_client(db, document.organization_id)
        vectors = client.embed(
            [embedding_text(piece.section_path, piece.content) for piece in pieces]
        )
        if len(vectors) != len(pieces) or any(
            len(vector) != resolved.embedding_dimensions for vector in vectors
        ):
            _record_failure(db, document, "The embedding provider returned an unexpected response")
            return
        lock_embedding_index(db, document.organization_id)
        db.expire_all()
        current = resolve_settings(db, document.organization_id, "embedding")
        if index_identity(current) != index_identity(resolved):
            raise AppError(
                409,
                "embedding_model_changed",
                "The workspace index changed during ingestion. Retry this document.",
            )
        db.execute(delete(Chunk).where(Chunk.document_id == document.id))
        for piece, vector in zip(pieces, vectors, strict=True):
            chunk = Chunk(
                organization_id=document.organization_id,
                document_id=document.id,
                chunk_index=piece.index,
                page_number=piece.page_number,
                content=piece.content,
                section_path=piece.section_path,
                source_locator=piece.source_locator,
                chunk_strategy=piece.strategy,
            )
            store_chunk_embedding(chunk, vector, resolved)
            db.add(chunk)
        db.flush()
        db.execute(
            update(Chunk)
            .where(Chunk.document_id == document.id)
            .values(
                search_vector=func.to_tsvector(
                    "english",
                    func.concat(
                        document.title,
                        "\n",
                        func.coalesce(Chunk.section_path, ""),
                        "\n",
                        Chunk.content,
                    ),
                )
            )
        )
        retired: Path | None = None
        if pending:
            retired = Path(document.storage_path) if document.storage_path else None
            document.filename = str(pending["filename"])
            document.media_type = str(pending["media_type"])
            document.document_type = str(pending["document_type"])
            document.byte_size = int(pending["byte_size"])
            document.content_sha256 = str(pending["sha256"])
            document.version_number = int(pending["version"])
            document.storage_path = str(stored)
            metadata = {**(document.source_metadata or {}), "format": document.document_type}
            metadata.pop(PENDING_KEY, None)
            document.source_metadata = metadata
        document.status = DocumentStatus.ready
        document.error_message = None
        if job_id is not None and worker_id is not None:
            lease_ok = db.scalar(
                select(IngestionJob.id).where(
                    IngestionJob.id == job_id,
                    IngestionJob.status == IngestionJobStatus.running,
                    IngestionJob.lease_owner == worker_id,
                    IngestionJob.lease_expires_at > datetime.now(UTC),
                )
            )
            if lease_ok is None:
                db.rollback()
                logger.warning("knowledge_ingestion_lease_lost", job_id=str(job_id))
                return
        db.commit()
        if retired is not None and retired != stored:
            _unlink_stored(retired)
    except AppError as exc:
        db.rollback()
        _fail_existing(db, document_id, exc.message)
    except Exception:
        logger.error("document_ingest_failed", document_id=str(document_id))
        db.rollback()
        _fail_existing(db, document_id, "Document processing failed")
    finally:
        db.close()


def _record_failure(db: Session, document: Document, message: str) -> None:
    indexed = (
        db.scalar(select(func.count()).select_from(Chunk).where(Chunk.document_id == document.id))
        or 0
    )
    document.status = DocumentStatus.ready if indexed else DocumentStatus.failed
    if indexed and _pending(document):
        message = f"Replacement not indexed: {message}. The previous version is still searchable."
    document.error_message = message[:500]
    db.commit()


def _fail_existing(db: Session, document_id: uuid.UUID, message: str) -> None:
    document = db.get(Document, document_id)
    if document is None:
        return
    _record_failure(db, document, message)


def _accepted_upload(filename: str, media_type: str, payload: bytes) -> str:
    settings = get_settings()
    safe_name = Path(filename).name.strip()
    if not safe_name or not safe_name.lower().endswith(
        (".pdf", ".txt", ".md", ".markdown", ".csv", ".docx")
    ):
        raise AppError(
            415,
            "unsupported_media",
            "Only PDF, TXT, Markdown, CSV, and DOCX documents can be uploaded",
        )
    normalized_type = media_type.split(";", 1)[0].strip().lower()
    if normalized_type not in ALLOWED_TYPES:
        raise AppError(
            415,
            "unsupported_media",
            "Only PDF, TXT, Markdown, CSV, and DOCX documents can be uploaded",
        )
    if not payload:
        raise AppError(422, "invalid_document", "The document is empty")
    if len(payload) > settings.max_upload_bytes:
        raise AppError(413, "document_too_large", "The document exceeds the upload size limit")
    extract_text(safe_name, payload)
    return safe_name


def _document_type(filename: str) -> str:
    return Path(filename).suffix.lower().removeprefix(".") or "unknown"


def _media_type_for(filename: str, supplied: str) -> str:
    normalized = supplied.split(";", 1)[0].strip().lower()
    if normalized != "application/octet-stream":
        return normalized
    return {
        ".pdf": "application/pdf",
        ".txt": "text/plain",
        ".md": "text/markdown",
        ".markdown": "text/markdown",
        ".csv": "text/csv",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    }.get(Path(filename).suffix.lower(), normalized)


def _known_digest(document: Document) -> str | None:
    if document.content_sha256:
        return document.content_sha256
    stored = _stored_file(document.storage_path)
    if stored is None:
        return None
    return hashlib.sha256(stored.read_bytes()).hexdigest()


def _duplicate_document(
    db: Session,
    organization_id: uuid.UUID,
    digest: str,
    *,
    ignore_id: uuid.UUID | None = None,
) -> Document | None:
    base = select(Document).where(
        Document.organization_id == organization_id,
        Document.archived_at.is_(None),
    )
    if ignore_id is not None:
        base = base.where(Document.id != ignore_id)
    match = db.scalars(base.where(Document.content_sha256 == digest).limit(1)).first()
    if match is not None:
        return match
    # Only documents stored before digests were recorded need their file hashed.
    for document in db.scalars(base.where(Document.content_sha256.is_(None))):
        current = _known_digest(document)
        if current is not None and document.content_sha256 is None:
            document.content_sha256 = current
        if current == digest:
            return document
    return None


PENDING_KEY = "pending_replacement"


def _pending(document: Document) -> dict[str, Any] | None:
    value = (document.source_metadata or {}).get(PENDING_KEY)
    return value if isinstance(value, dict) else None


def _replacement_path(document: Document, version: int) -> Path:
    base = _storage_path(document.organization_id, document.id)
    return base.with_name(f"{base.name}.v{version}")


def _discard_pending(document: Document) -> None:
    """Drop a replacement that exhausted its retries. The live version is untouched."""

    pending = _pending(document)
    if pending is None:
        return
    metadata = dict(document.source_metadata or {})
    metadata.pop(PENDING_KEY, None)
    document.source_metadata = metadata
    _unlink_stored(_replacement_path(document, int(str(pending["version"]))))


def _require_idle(document: Document) -> None:
    if document.status in {DocumentStatus.pending, DocumentStatus.processing} or _pending(document):
        raise AppError(
            409,
            "document_busy",
            "Wait until indexing finishes before changing this document",
        )


def _queue_ingestion(db: Session, document: Document) -> None:
    document.status = DocumentStatus.pending
    document.error_message = None
    existing = db.scalar(select(IngestionJob).where(IngestionJob.document_id == document.id))
    if existing is None:
        db.add(
            IngestionJob(
                organization_id=document.organization_id,
                document_id=document.id,
                idempotency_key=f"document:{document.id}:v1",
            )
        )
        return
    existing.status = IngestionJobStatus.queued
    existing.attempts = 0
    existing.next_attempt_at = datetime.now(UTC)
    existing.error_message = None
    existing.lease_owner = None
    existing.lease_expires_at = None


def _storage_path(organization_id: uuid.UUID, document_id: uuid.UUID) -> Path:
    root = get_settings().upload_storage_dir.resolve()
    path = (root / str(organization_id) / str(document_id)).resolve()
    if not path.is_relative_to(root):
        raise AppError(422, "invalid_document", "The document path is not allowed")
    return path


def _stored_file(storage_path: str) -> Path | None:
    if not storage_path:
        return None
    root = get_settings().upload_storage_dir.resolve()
    path = Path(storage_path).resolve()
    if not path.is_file() or not path.is_relative_to(root):
        return None
    return path


def _unlink_stored(path: Path) -> None:
    stored = _stored_file(str(path))
    if stored is not None:
        stored.unlink()
