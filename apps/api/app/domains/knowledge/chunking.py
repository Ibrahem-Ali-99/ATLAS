from dataclasses import dataclass

from app.domains.knowledge.extract import TextBlock

CHUNK_SIZE = 800
CHUNK_OVERLAP = 100
MAX_CHUNKS = 2000


@dataclass(frozen=True)
class TextChunk:
    index: int
    page_number: int | None
    content: str
    section_path: str | None = None
    source_locator: str | None = None
    strategy: str = "fixed"


def embedding_text(section_path: str | None, content: str) -> str:
    """Text embedded for a chunk: its heading path, then its content.

    A section such as "Late fees" rarely repeats the scope stated by its document
    ("euro accounts"). The heading path carries that scope into the vector. The stored
    chunk content, and therefore every citation, stays exactly as written.
    """

    return f"{section_path}\n{content}" if section_path else content


def chunk_pages(pages: list[tuple[int | None, str]]) -> list[TextChunk]:
    return chunk_blocks([TextBlock(page, text) for page, text in pages])


def chunk_blocks(blocks: list[TextBlock], *, strategy: str = "fixed") -> list[TextChunk]:
    if strategy not in {"fixed", "section"}:
        raise ValueError(f"Unknown chunking strategy: {strategy}")
    size = CHUNK_SIZE if strategy == "fixed" else 1200
    overlap = CHUNK_OVERLAP if strategy == "fixed" else 120
    chunks: list[TextChunk] = []
    for block in blocks:
        page_number, text = block.page_number, block.text
        normalized = " ".join(text.split())
        if not normalized:
            continue
        start = 0
        while start < len(normalized):
            end = min(start + size, len(normalized))
            if end < len(normalized):
                space = normalized.rfind(" ", start, end)
                if space > start:
                    end = space
            piece = normalized[start:end].strip()
            if piece:
                chunks.append(
                    TextChunk(
                        index=len(chunks),
                        page_number=page_number,
                        content=piece,
                        section_path=block.section_path,
                        source_locator=block.source_locator,
                        strategy=strategy,
                    )
                )
            if len(chunks) > MAX_CHUNKS:
                raise ValueError("Document is too long to index")
            if end >= len(normalized):
                break
            next_start = end - overlap
            if next_start <= start:
                next_start = end
            start = next_start
    return chunks
