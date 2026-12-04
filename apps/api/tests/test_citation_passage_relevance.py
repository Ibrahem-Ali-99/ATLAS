"""Passage-level citation must match the asked fact, not merely the document title."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.assistant.service import (
    _citation_from_excerpt,
    _deterministic_isolated_answer,
)
from app.domains.identity.models import MembershipRole
from app.domains.knowledge.retrieval import RetrievedChunk
from app.integrations.language import get_chat_client, get_embedding_client
from tests.ai_clients import HashEmbeddingClient
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_assistant import _process_ingestion
from tests.test_crm import _csrf, _org

WAREHOUSE_MULTI = (
    "Summit Lane Group provides ambient, chilled, and bonded storage. "
    "Cold-chain cargo uses the chilled bays with temperature logging. "
    "The onboarding checklist covers contract review, site survey, and access credentials. "
    "Standard onboarding takes 10-15 business days after contract review."
)

CONSULT = (
    "Consultation requests must be acknowledged within one business day. "
    "Escalations use the duty manager rota."
)

FOLLOW = (
    "Customer follow-ups must be completed within 48 hours of the last reply. "
    "Use email unless the customer prefers phone."
)

CONFLICT_A = "Dock appointments require 24 hours notice for overnight receiving."
CONFLICT_B = "Dock appointments require 72 hours notice for overnight receiving."


class _EchoChat:
    def ensure_configured(self) -> None:
        return None

    def complete(self, system: str, user: str) -> str:
        return "I will rely on the stored records."

    def stream(self, system: str, user: str) -> Iterator[str]:
        yield self.complete(system, user)


def _chunk(title: str, content: str, *, chunk_id: str = "1") -> RetrievedChunk:
    import uuid

    return RetrievedChunk(
        document_id=uuid.uuid4(),
        chunk_id=uuid.UUID(int=int(chunk_id)),
        chunk_index=int(chunk_id),
        document_title=title,
        content=content,
        page_number=1,
        score=0.1,
        confidence=0.9,
    )


def test_citation_prefers_cold_chain_sentence_over_onboarding_in_same_document() -> None:
    question = (
        "According to Warehouse service overview, cite how cold-chain cargo is handled "
        "in chilled bays."
    )
    answer = _citation_from_excerpt(
        question, [_chunk("Warehouse service overview", WAREHOUSE_MULTI)]
    )
    lowered = answer.casefold()
    assert "chilled bays" in lowered or "temperature logging" in lowered
    assert "onboarding checklist" not in lowered
    assert "contract review" not in lowered


def test_citation_abstains_when_document_lacks_requested_fact() -> None:
    question = "Cite the overnight dock booking notice period for refrigerated trailers."
    answer = _citation_from_excerpt(
        question, [_chunk("Warehouse service overview", WAREHOUSE_MULTI)]
    )
    assert "onboarding checklist" not in answer.casefold()
    assert "could not find" in answer.casefold() or "company document" in answer.casefold()


def test_citation_selects_onboarding_when_that_is_asked() -> None:
    question = "According to Warehouse service overview, cite the onboarding checklist steps."
    answer = _citation_from_excerpt(
        question, [_chunk("Warehouse service overview", WAREHOUSE_MULTI)]
    )
    lowered = answer.casefold()
    assert "onboarding checklist" in lowered
    assert "temperature logging" not in lowered


def test_citation_rejects_similar_terms_from_wrong_document() -> None:
    question = "Cite how cold-chain cargo is handled in chilled bays."
    answer = _citation_from_excerpt(
        question,
        [
            _chunk("Marketing flyer", "Our brand story mentions chilled drinks and cargo bikes."),
            _chunk("Warehouse service overview", WAREHOUSE_MULTI, chunk_id="2"),
        ],
    )
    lowered = answer.casefold()
    assert "warehouse service overview" in lowered
    assert "cargo bikes" not in lowered
    assert "temperature logging" in lowered or "chilled bays" in lowered


def test_compare_two_policy_documents_keeps_both_facts() -> None:
    question = (
        "Compare the consultation response policy and the follow-up standards "
        "on how quickly we respond to customers."
    )
    answer = _deterministic_isolated_answer(
        question,
        [
            _chunk("Consultation response policy", CONSULT),
            _chunk("Follow-up standards", FOLLOW, chunk_id="2"),
        ],
    )
    lowered = answer.casefold()
    assert "business day" in lowered or "acknowledg" in lowered
    assert "48 hour" in lowered or "follow" in lowered


def test_paraphrased_cold_chain_question_still_selects_relevant_sentence() -> None:
    question = "How does the warehouse overview say refrigerated cargo is kept in cool storage?"
    answer = _citation_from_excerpt(
        question, [_chunk("Warehouse service overview", WAREHOUSE_MULTI)]
    )
    lowered = answer.casefold()
    assert "chilled" in lowered or "temperature" in lowered or "cold" in lowered
    assert "onboarding checklist" not in lowered


def test_connected_assistant_cites_relevant_warehouse_passage(
    client: TestClient, db: Session
) -> None:
    admin = make_user(db, "ada@example.com")
    atlas = make_organization(db, "Atlas Demo", "atlas-demo")
    make_membership(db, admin, atlas, MembershipRole.admin)
    client.app.dependency_overrides[get_embedding_client] = lambda: HashEmbeddingClient()
    client.app.dependency_overrides[get_chat_client] = lambda: _EchoChat()
    ada = login(client, "ada@example.com", PASSWORD)
    headers = _csrf(ada)
    org = _org(ada)
    uploaded = client.post(
        f"/api/v1/organizations/{org}/documents",
        files={
            "file": (
                "warehouse-service-overview.txt",
                WAREHOUSE_MULTI.encode(),
                "text/plain",
            )
        },
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    _process_ingestion()
    created = client.post(
        f"/api/v1/organizations/{org}/conversations",
        json={"title": "Cold-chain cite"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    reply = client.post(
        f"/api/v1/organizations/{org}/conversations/{created.json()['id']}/messages",
        json={
            "content": (
                "According to Warehouse service overview, cite how cold-chain cargo "
                "is handled in chilled bays."
            )
        },
        headers=headers,
    )
    assert reply.status_code == 200, reply.text
    message = reply.json()["message"]
    content = message["content"].casefold()
    assert message["sources"], message
    assert "onboarding checklist" not in content
    assert "chilled" in content or "temperature" in content or "cold" in content
