from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from app.core.errors import AppError
from app.domains.knowledge.chunking import chunk_blocks
from app.domains.knowledge.extract import TextBlock, extract_blocks
from app.domains.knowledge.retrieval import decompose_query


def test_markdown_keeps_heading_provenance() -> None:
    blocks = extract_blocks(
        "policy.md",
        b"# Access policy\n\n## Visitors\n\n- Badges are required.\n",
    )
    assert blocks[-1].section_path == "Access policy > Visitors"
    pieces = chunk_blocks(blocks, strategy="section")
    assert pieces[-1].source_locator == "section:2"
    assert pieces[-1].strategy == "section"


def test_csv_is_row_addressable_and_utf8_bounded() -> None:
    blocks = extract_blocks("rates.csv", b"Lane,Rate\nNorth,12\nSouth,14\n")
    assert [block.source_locator for block in blocks] == ["row:2", "row:3"]
    assert "Lane: North" in blocks[0].text
    with pytest.raises(AppError, match="UTF-8"):
        extract_blocks("rates.csv", b"Lane,Rate\n\xff,12")


def test_docx_paragraphs_and_tables_are_extracted_without_external_resolvers() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Operations</w:t></w:r></w:p>
        <w:p><w:r><w:t>Badges are required.</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Lane</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
      </w:body>
    </w:document>"""
    payload = BytesIO()
    with ZipFile(payload, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)
    blocks = extract_blocks("policy.docx", payload.getvalue())
    assert blocks[1].section_path == "Operations"
    assert blocks[-1].source_locator == "table:1:row:1"


def test_query_decomposition_is_conservative() -> None:
    assert decompose_query("cold storage") == ["cold storage"]
    assert decompose_query("What is the storage limit and what is the cancellation window?") == [
        "What is the storage limit",
        "what is the cancellation window",
    ]
    assert decompose_query("what is this") == ["what is this"]


def test_fixed_chunking_remains_backward_compatible() -> None:
    pieces = chunk_blocks([TextBlock(None, "a " * 500)])
    assert pieces[0].strategy == "fixed"
    assert len(pieces[0].content) <= 800
