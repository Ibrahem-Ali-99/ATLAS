"""Conversational follow-up continuity without domain-specific special cases."""

import uuid

from app.domains.assistant.grounding import GroundedAnswer, build_evidence_pack, ground_response
from app.domains.assistant.rewrite import rewrite_question
from app.domains.knowledge.evidence import PassageView, select_answerable
from app.domains.knowledge.retrieval import RetrievedChunk

_PRIOR_USER = (
    "According to Warehouse service overview, "
    "how is cold-chain cargo handled in chilled bays?"
)
_PRIOR_ASSISTANT = (
    "Warehouse service overview states: "
    "Cold-chain cargo uses the chilled bays with temperature logging."
)


def test_elliptical_confirmation_is_rewritten_from_prior_user_turn() -> None:
    history = [("user", _PRIOR_USER), ("assistant", _PRIOR_ASSISTANT)]
    rewritten = rewrite_question(
        "Does temperature logging apply?",
        history,
        ["Warehouse service overview"],
    )
    lowered = rewritten.lower()
    assert "temperature logging" in lowered
    assert any(term in lowered for term in ("warehouse", "cold", "chilled", "cargo", "overview"))


def test_self_contained_question_is_not_rewritten_as_follow_up() -> None:
    history = [
        ("user", "What does the Marrow bonded yard hold?"),
        ("assistant", "42 pallets."),
    ]
    assert rewrite_question("What is the weekly rate?", history, []) == "What is the weekly rate?"


def test_applicability_question_accepts_qualitative_procedure_passage() -> None:
    passage = PassageView(
        "overview",
        "overview",
        "Cold-chain cargo uses the chilled bays with temperature logging.",
    )
    found = select_answerable("Does temperature logging apply for chilled cargo?", [passage])
    assert [item.key for item in found] == ["overview"]


def test_numeric_temperature_question_still_requires_a_magnitude() -> None:
    qualitative = PassageView(
        "overview",
        "overview",
        "Cold-chain cargo uses the chilled bays with temperature logging.",
    )
    numeric = PassageView(
        "temp",
        "temp",
        "The frozen paint store is held at minus 4 degrees Celsius.",
    )
    assert select_answerable("What temperature is the freezer kept at?", [qualitative]) == []
    found = select_answerable("What temperature is the freezer kept at?", [numeric])
    assert [item.key for item in found] == ["temp"]


def test_follow_up_deterministic_answer_reuses_cited_passage() -> None:
    from app.domains.assistant.service import _deterministic_isolated_answer

    history = [("user", _PRIOR_USER), ("assistant", _PRIOR_ASSISTANT)]
    rewritten = rewrite_question(
        "Does temperature logging apply?",
        history,
        ["Warehouse service overview"],
    )
    chunk = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        document_title="Warehouse service overview",
        chunk_index=0,
        page_number=1,
        content=(
            "Summit Lane Group provides ambient, chilled, and bonded storage. "
            "Cold-chain cargo uses the chilled bays with temperature logging. "
            "The onboarding checklist covers contract review."
        ),
        score=1.0,
        confidence=0.9,
    )
    answer = _deterministic_isolated_answer(rewritten, [chunk])
    lowered = answer.lower()
    assert "temperature logging" in lowered
    assert "warehouse service overview" in lowered


def test_grounding_accepts_supported_polarity_without_treating_yes_as_entity() -> None:
    organization_id = uuid.uuid4()
    chunk = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        document_title="Warehouse service overview",
        chunk_index=0,
        page_number=1,
        content="Cold-chain cargo uses the chilled bays with temperature logging.",
        score=1.0,
        confidence=0.9,
    )
    pack = build_evidence_pack(organization_id, [chunk])
    result = ground_response(
        "Does temperature logging apply?",
        "Yes, temperature logging applies for cold-chain cargo in the chilled bays.",
        pack,
    )
    assert isinstance(result, GroundedAnswer)
    abstention = "I could not confirm that against the company records."
    assert not result.final_response.startswith(abstention)
    assert "temperature logging" in result.final_response.lower()
