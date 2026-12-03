"""Regression checks for owner-review knowledge failures."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.assistant.planner import isolated_knowledge_query, plan_request
from app.domains.identity.models import Organization
from app.domains.knowledge.retrieval import decompose_query, search_chunks
from app.integrations.language import OpenAICompatibleEmbeddingClient


@pytest.fixture
def review_org(db: Session) -> Organization:
    row = db.scalar(select(Organization).limit(1))
    if row is None:
        pytest.skip("organization required")
    return row


def test_compare_question_decomposes_into_two_document_asks() -> None:
    fragments = decompose_query(
        "Compare the consultation response policy and the follow-up standards "
        "on how quickly we respond to customers."
    )
    assert len(fragments) == 2
    assert "follow-up" in fragments[1].casefold()


def test_named_warehouse_overview_beats_cold_chain_policy_match(
    db: Session, review_org: Organization
) -> None:
    settings = get_settings()
    embedder = OpenAICompatibleEmbeddingClient(
        api_key="review",
        base_url=settings.embedding_base_url,
        model=settings.embedding_model,
        dimensions=settings.embedding_dimensions,
    )
    question = "What does the warehouse service overview say about cold-chain handling?"
    rows = search_chunks(db, review_org.id, question, embedder, limit=3, pipeline="answerable")
    if not rows:
        pytest.skip("review knowledge not provisioned")
    assert rows[0].document_title.casefold().startswith("warehouse")


def test_isolated_cite_query_avoids_thread_pollution() -> None:
    question = "Cite one internal document that mentions onboarding checklist steps."
    query = isolated_knowledge_query(question)
    assert query is not None
    assert "onboarding" in query and "checklist" in query
    history = [("user", "Are there any overdue tasks I should look at first?")]
    decision = plan_request(question, history)
    assert decision.tools == [("search_knowledge", {"query": query})]


def test_policy_follow_up_uses_stripped_document_query() -> None:
    question = (
        "You mentioned cold-chain handling — how quickly must consultations be "
        "acknowledged under our policy?"
    )
    query = isolated_knowledge_query(question)
    assert query is not None
    assert "consultation" in query.casefold()
    assert "cold" not in query.casefold()
