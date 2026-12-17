"""Passages with equal relevance come back in one defined order, not in storage order.

The order is: newer document first, then position within the document.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.identity.models import MembershipRole
from app.domains.knowledge import retrieval
from app.domains.knowledge.models import Chunk, Document, DocumentStatus
from app.domains.knowledge.vectors import store_chunk_embedding
from tests.factories import make_membership, make_organization, make_user

# One query term set, equal length, different customers: tied on rank, not near-duplicates.
NEWER_FIRST = "Cold storage bay serves frozen seafood importers."
NEWER_SECOND = "Cold storage bay serves bonded liquor wholesalers."
OLDER = "Cold storage bay serves seasoned timber merchants."


class _OneVector:
    def embed(self, texts: list[str]) -> list[list[float]]:
        width = get_settings().embedding_dimensions
        return [[1.0] + [0.0] * (width - 1) for _ in texts]


@pytest.fixture
def library(db: Session) -> uuid.UUID:
    user = make_user(db, "ties@example.com")
    organization = make_organization(db, "Tie Freight", "tie-freight")
    make_membership(db, user, organization, MembershipRole.admin)
    documents = {}
    for key, month in (("older", 1), ("newer", 2)):
        document = Document(
            organization_id=organization.id,
            uploaded_by=user.id,
            title=f"{key}-notes",
            filename=f"{key}.txt",
            media_type="text/plain",
            byte_size=1,
            storage_path=f"test/{key}",
            status=DocumentStatus.ready,
            created_at=datetime(2026, month, 1, tzinfo=UTC),
        )
        db.add(document)
        db.flush()
        documents[key] = document
    # Stored in the opposite of the expected order.
    for key, index, content in (
        ("older", 0, OLDER),
        ("newer", 1, NEWER_SECOND),
        ("newer", 0, NEWER_FIRST),
    ):
        chunk = Chunk(
            organization_id=organization.id,
            document_id=documents[key].id,
            chunk_index=index,
            content=content,
        )
        store_chunk_embedding(chunk, _OneVector().embed([content])[0], get_settings())
        db.add(chunk)
        db.flush()
    db.execute(update(Chunk).values(search_vector=func.to_tsvector("english", Chunk.content)))
    db.commit()
    return organization.id


@pytest.mark.parametrize("pipeline", ["lexical", "dense"])
def test_tied_passages_ignore_storage_order(
    db: Session, library: uuid.UUID, pipeline: retrieval.PipelineName
) -> None:
    def found() -> list[str]:
        rows = retrieval.search_chunks(
            db, library, "cold storage bay", _OneVector(), pipeline=pipeline
        )
        return [row.content for row in rows]

    expected = [NEWER_FIRST, NEWER_SECOND, OLDER]
    assert found() == expected
    # Rewriting a row moves it in PostgreSQL's storage; the answer must not move with it.
    db.execute(update(Chunk).where(Chunk.content == NEWER_FIRST).values(page_number=1))
    db.commit()
    assert found() == expected


def test_tied_fragments_keep_question_order_not_random_ids(
    db: Session, library: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample = retrieval.search_chunks(db, library, "cold storage bay", _OneVector())[0]
    low = replace(sample, chunk_id=uuid.UUID(int=1), content="asked first")
    high = replace(sample, chunk_id=uuid.UUID(int=2), content="asked second")
    monkeypatch.setattr(retrieval, "decompose_query", lambda _query: ["one", "two"])
    monkeypatch.setattr(
        retrieval,
        "search_chunks",
        lambda _db, _org, query, _embedder, **_kw: [low if query == "one" else high],
    )

    rows = retrieval.search_chunks_multi(db, library, "one and two", _OneVector())

    assert [row.content for row in rows] == ["asked first", "asked second"]
