from app.domains.assistant.grounding import ground_response, parse_requested_information
from app.domains.knowledge.retrieval import RetrievedChunk, decompose_query
from app.scripts.evaluate_grounding_verifier import evaluate


def test_deterministic_verifier_qualification_set_has_no_known_confusion_errors() -> None:
    report = evaluate()

    assert report["cases"] == 40
    assert report["expected_supported"] == 22
    assert report["expected_unsupported"] == 18
    assert report["false_positive_rejection"] == 0
    assert report["false_negative_acceptance"] == 0
    assert report["conflicts_found"] == report["conflicts_expected"] == 1
    assert report["citation_correct"] == 40


def test_requirement_decomposition_preserves_context_and_noun_phrases() -> None:
    requirements = parse_requested_information(
        "What is the current Sable Meridian rate and its active policy code?"
    )
    assert len(requirements) == 2
    assert all("Sable Meridian" in item.question for item in requirements)
    assert [item.kind for item in requirements] == ["amount", "identifier"]

    terms = parse_requested_information("What are the terms and conditions?")
    assert len(terms) == 1


def test_historical_claims_match_mixed_archive_context() -> None:
    import uuid

    from app.domains.assistant.grounding import build_evidence_pack

    chunk = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        document_title="Sable policy archive",
        chunk_index=0,
        page_number=None,
        content=(
            "Policy archive: Sable Meridian's older storage credit policy was superseded "
            "by the active policy in 2025. Historical policy code: SABLE-CREDIT-41."
        ),
        score=0.8,
        confidence=0.9,
        source_locator="section:archive",
    )
    pack = build_evidence_pack(uuid.uuid4(), [chunk])

    result = ground_response(
        "Which storage credit policy was superseded, and what was its historical policy code?",
        "Sable Meridian superseded storage credit. Its code was SABLE-CREDIT-41.",
        pack,
    )

    assert result.status == "complete"
    assert "SABLE-CREDIT-41" in result.final_response


def test_retrieval_decomposition_avoids_bare_conjunction_splits() -> None:
    assert decompose_query("What are the terms and conditions?") == [
        "What are the terms and conditions?"
    ]
    fragments = decompose_query("What is the rate and what is the active code?")
    assert fragments == ["What is the rate", "what is the active code"]


def test_distinct_named_window_keeps_its_qualifier() -> None:
    assert decompose_query("Booking requirements and claims window for a new inbound load") == [
        "Booking requirements",
        "claims window for a new inbound load",
    ]
