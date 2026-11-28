from __future__ import annotations

import uuid

from app.domains.assistant.operations import needs_stored_excerpt
from app.domains.assistant.service import _complete_grounded_answer
from app.domains.knowledge.retrieval import RetrievedChunk


def _chunk(text: str, title: str = "policy") -> RetrievedChunk:
    identifier = uuid.uuid4()
    return RetrievedChunk(
        chunk_id=identifier,
        document_id=uuid.uuid4(),
        document_title=title,
        chunk_index=0,
        page_number=None,
        content=text,
        score=1.0,
        confidence=0.9,
    )


def test_grounded_completion_preserves_multiple_verified_facts() -> None:
    documents = [
        _chunk(
            "The current weekly rate is 24 pounds per pallet. "
            "The rate code is LFD-DRY-24 and it took effect on 1 April 2026."
        ),
        _chunk("The bonded yard is Dock 7 and holds 64 pallets."),
    ]
    answer = _complete_grounded_answer(
        "What is the current weekly rate and when did it start?",
        "The current weekly rate is 24 pounds per pallet.",
        documents,
    )
    assert "24 pounds" in answer
    assert "LFD-DRY-24" in answer
    assert "1 April 2026" in answer
    assert "dry-goods" not in answer


def test_grounded_completion_does_not_add_unrelated_document_facts() -> None:
    answer = _complete_grounded_answer(
        "Where is the bonded yard?",
        "The bonded yard is Dock 7.",
        [_chunk("The bonded yard is Dock 7. It holds 64 pallets.")],
    )
    assert "Dock 7" in answer
    assert "64 pallets" not in answer


def test_action_requests_do_not_search_documents_without_a_stored_fact_clause() -> None:
    assert not needs_stored_excerpt("Create a follow-up task for Meridian overflow.")
    assert needs_stored_excerpt(
        "Draft a follow-up for Meridian overflow and include the latest inquiry."
    )
