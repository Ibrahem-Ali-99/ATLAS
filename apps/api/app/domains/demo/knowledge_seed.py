"""Shared fictional knowledge ingestion for optional industry fixtures."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.knowledge.models import Chunk, Document, DocumentStatus
from app.domains.knowledge.vectors import store_chunk_embedding
from app.domains.provenance.origin import Origin
from app.integrations.doubles import hash_embedding


def ingest_demo_documents(
    db: Session,
    organization_id: uuid.UUID,
    uploaded_by: uuid.UUID,
    documents: list[tuple[str, str, str]],
    *,
    origin: Origin = Origin.demo,
    created_at: Mapping[str, datetime] | None = None,
) -> None:
    settings = get_settings()
    root = Path(settings.upload_storage_dir).expanduser().resolve()
    existing = {
        row.title
        for row in db.scalars(select(Document).where(Document.organization_id == organization_id))
    }
    for title, filename, body in documents:
        if title in existing:
            continue
        payload = body.encode()
        document_id = uuid.uuid4()
        path = (root / str(organization_id) / str(document_id)).resolve()
        stamped = (created_at or {}).get(title)
        document = Document(
            id=document_id,
            organization_id=organization_id,
            uploaded_by=uploaded_by,
            title=title,
            filename=filename,
            media_type="text/plain",
            byte_size=len(payload),
            storage_path=str(path),
            status=DocumentStatus.ready,
            origin=origin,
            content_sha256=hashlib.sha256(payload).hexdigest(),
        )
        if stamped is not None:
            document.created_at = document.updated_at = stamped
        db.add(document)
        db.flush()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        indexed_text = f"{title}\n\n{body}"
        chunk = Chunk(
            organization_id=organization_id,
            document_id=document.id,
            chunk_index=0,
            page_number=1,
            content=body,
        )
        store_chunk_embedding(chunk, hash_embedding(body, settings.embedding_dimensions), settings)
        db.add(chunk)
        db.flush()
        db.execute(
            update(Chunk)
            .where(Chunk.id == chunk.id)
            .values(search_vector=func.to_tsvector("english", indexed_text))
        )
