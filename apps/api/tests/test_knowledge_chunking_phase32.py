"""Phase 3.2: heading-aware plain text, indexed context and the lexical support check."""

import math

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.knowledge.chunking import chunk_blocks, embedding_text
from app.domains.knowledge.extract import extract_blocks
from app.domains.knowledge.retrieval import (
    SUPPORT_MIN_CHUNKS,
    search_chunks,
    support_coverage,
    term_document_frequencies,
)
from tests.ai_clients import HashEmbeddingClient
from tests.knowledge_eval import seed_knowledge_world

POLICY = b"""BILLING POLICY

1. Late fees
A late fee of 1.5 percent per month applies after 10 days.

2. Disputes
Raise a dispute in writing within 14 days.
"""


def test_numbered_plain_text_splits_into_sections_with_a_heading_path() -> None:
    blocks = extract_blocks("policy.txt", POLICY)
    assert [block.section_path for block in blocks] == [
        "BILLING POLICY",
        "BILLING POLICY > 1. Late fees",
        "BILLING POLICY > 2. Disputes",
    ]
    chunks = chunk_blocks(blocks, strategy="section")
    late = next(chunk for chunk in chunks if "late fee" in chunk.content)
    assert late.content.startswith("1. Late fees")
    assert "Disputes" not in late.content  # a chunk never straddles two sections
    assert embedding_text(late.section_path, late.content).startswith("BILLING POLICY > 1.")


def test_plain_text_without_headings_is_unchanged() -> None:
    body = b"The gate opens early. We keep the logs for two years. Nothing else is stated here."
    blocks = extract_blocks("note.txt", body)
    assert len(blocks) == 1 and blocks[0].section_path is None
    assert blocks[0].text == body.decode()


def test_sentences_and_list_items_are_not_mistaken_for_headings() -> None:
    body = (
        b"Notes\n\n1. Bring the delivery note to the gate, then wait for a door to be called.\n"
        b"2. The driver signs here.\n\nEnd of notes. All goods are counted twice.\n"
    )
    blocks = extract_blocks("notes.txt", body)
    assert len(blocks) == 1 and blocks[0].section_path is None


def test_embedding_text_leaves_citable_content_untouched() -> None:
    assert embedding_text(None, "plain") == "plain"
    assert embedding_text("A > B", "plain") == "A > B\nplain"


def test_support_coverage_weights_rare_terms() -> None:
    weights = {"carbon": math.log(46 / 0.5), "pallet": math.log(46 / 12.5)}
    same = lambda a, b: a == b  # noqa: E731
    assert support_coverage(["pallet", "rate"], weights, same) < 0.3
    assert support_coverage(["carbon", "pallet"], weights, same) == 1.0
    assert support_coverage(["anything"], {}, same) == 1.0


def test_library_statistics_and_the_support_check(client: TestClient, db: Session) -> None:
    world = seed_knowledge_world(client, db)
    total, frequency = term_document_frequencies(
        db, world.org_id, ["carbon", "cctv", "cctv", "bad term;", "pallet"]
    )
    assert total >= SUPPORT_MIN_CHUNKS
    assert frequency["carbon"] == 0 and frequency["cctv"] >= 2 and "bad term;" not in frequency
    # A question about something the library never mentions is not answered by the
    # organization name and a shared noun.
    embedder = HashEmbeddingClient()
    assert not search_chunks(
        db,
        world.org_id,
        "What are Northgate's carbon emissions per pallet?",
        embedder,
        pipeline="answerable",
    )
    assert search_chunks(
        db,
        world.org_id,
        "How long is CCTV footage kept for the high-value cage?",
        embedder,
        pipeline="answerable",
    )
