import csv
import re
import zipfile
from dataclasses import dataclass
from io import BytesIO, TextIOWrapper
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.errors import AppError


@dataclass(frozen=True)
class TextBlock:
    """A bounded source block with enough provenance for citations."""

    page_number: int | None
    text: str
    section_path: str | None = None
    source_locator: str | None = None


MAX_CSV_ROWS = 20_000
MAX_CSV_COLUMNS = 100
MAX_CELL_CHARS = 20_000
MAX_EXTRACTED_CHARS = 4_000_000
MAX_DOCX_ENTRY_BYTES = 8_000_000
MAX_DOCX_TOTAL_BYTES = 32_000_000
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_DOCX_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def extract_text(filename: str, payload: bytes) -> list[tuple[int | None, str]]:
    """Backward-compatible plain extraction used by previews and old callers."""

    return [(block.page_number, block.text) for block in extract_blocks(filename, payload)]


def extract_blocks(filename: str, payload: bytes) -> list[TextBlock]:
    lowered = filename.lower()
    if lowered.endswith(".pdf"):
        return _pdf_pages(payload)
    if lowered.endswith(".txt"):
        return _text_blocks(payload)
    if lowered.endswith((".md", ".markdown")):
        return _markdown_blocks(payload)
    if lowered.endswith(".csv"):
        return _csv_rows(payload)
    if lowered.endswith(".docx"):
        return _docx_blocks(payload)
    raise AppError(
        415,
        "unsupported_media",
        "Only PDF, TXT, Markdown, CSV, and DOCX documents can be uploaded",
    )


def _decode_text(payload: bytes) -> str:
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError(422, "invalid_document", "TXT documents must be UTF-8") from exc


def _pdf_pages(payload: bytes) -> list[TextBlock]:
    if not payload.startswith(b"%PDF"):
        raise AppError(422, "invalid_document", "The file is not a readable PDF")
    try:
        reader = PdfReader(BytesIO(payload))
    except PdfReadError as exc:
        raise AppError(422, "invalid_document", "The file is not a readable PDF") from exc
    pages: list[TextBlock] = []
    total = 0
    try:
        for index, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            total += len(text)
            if total > MAX_EXTRACTED_CHARS:
                raise AppError(422, "invalid_document", "The extracted document is too large")
            pages.append(TextBlock(index, text))
    except AppError:
        raise
    except Exception as exc:
        # The parser reads untrusted bytes and raises many unrelated exception types.
        raise AppError(422, "invalid_document", "The file is not a readable PDF") from exc
    return pages


_NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*)[.)]?\s+\S")
_HEADING_END = (".", "!", "?", ";", ",", ":")


def _plain_heading(line: str, previous_blank: bool) -> int | None:
    """Heading level of a plain-text line, or None.

    Recognised: an ALL-CAPS line (document or part title) and a short numbered line
    such as "3. Free time and detention". Anything that reads like a sentence is body text.
    """

    text = line.strip()
    if not text or len(text) > 90 or text.endswith(_HEADING_END):
        return None
    letters = [char for char in text if char.isalpha()]
    if len(letters) >= 4 and all(char.isupper() for char in letters):
        return 1
    match = _NUMBERED_HEADING.match(text)
    if match and previous_blank and len(text.split()) <= 10:
        return 2 + match.group(1).count(".")
    return None


def _text_blocks(payload: bytes) -> list[TextBlock]:
    """Split plain text at recognised headings so a chunk stays inside one section.

    Text with no recognisable heading stays one block, exactly as before.
    """

    text = _decode_text(payload)
    lines = text.splitlines()
    blocks: list[TextBlock] = []
    section: list[str] = []
    current: list[str] = []
    found = False
    previous_blank = True

    def flush() -> None:
        content = "\n".join(current).strip()
        if content:
            blocks.append(
                TextBlock(None, content, " > ".join(section) or None, f"section:{len(blocks) + 1}")
            )

    for line in lines:
        level = _plain_heading(line, previous_blank)
        if level is not None:
            found = True
            flush()
            section[:] = section[: level - 1]
            section.append(line.strip())
            current[:] = [line.strip()]
        elif line.strip():
            current.append(line.rstrip())
        previous_blank = not line.strip()
    flush()
    if not found:
        return [TextBlock(None, text)]
    if sum(len(block.text) for block in blocks) > MAX_EXTRACTED_CHARS:
        raise AppError(422, "invalid_document", "The extracted document is too large")
    return blocks


def _markdown_blocks(payload: bytes) -> list[TextBlock]:
    text = _decode_text(payload)
    blocks: list[TextBlock] = []
    section: list[str] = []
    current: list[str] = []

    def flush() -> None:
        content = "\n".join(current).strip()
        if not content:
            return
        heading = " > ".join(section)
        blocks.append(TextBlock(None, content, heading or None, f"section:{len(blocks) + 1}"))

    for line in text.splitlines():
        match = _HEADING.match(line.strip())
        if match:
            flush()
            level = len(match.group(1))
            section[:] = section[: level - 1]
            section.append(match.group(2).strip())
            current[:] = [line.strip()]
        elif line.strip():
            current.append(line.rstrip())
        elif current and current[-1] != "":
            current.append("")
    flush()
    if sum(len(block.text) for block in blocks) > MAX_EXTRACTED_CHARS:
        raise AppError(422, "invalid_document", "The extracted document is too large")
    return blocks


def _csv_rows(payload: bytes) -> list[TextBlock]:
    try:
        stream = TextIOWrapper(BytesIO(payload), encoding="utf-8-sig", newline="")
        reader = csv.reader(stream)
        headers = next(reader, None)
        if headers is None:
            return []
        _validate_csv_row(headers)
        headers = [cell.strip() or f"column_{index + 1}" for index, cell in enumerate(headers)]
        blocks: list[TextBlock] = []
        for row_number, row in enumerate(reader, start=2):
            if row_number > MAX_CSV_ROWS + 1:
                raise AppError(422, "invalid_document", "CSV documents contain too many rows")
            _validate_csv_row(row)
            values = row + [""] * (len(headers) - len(row))
            pairs = [
                f"{headers[i]}: {values[i].strip()}" for i in range(min(len(headers), len(values)))
            ]
            content = "; ".join(pair for pair in pairs if not pair.endswith(": "))
            if content:
                blocks.append(TextBlock(None, content, "CSV", f"row:{row_number}"))
        return blocks
    except UnicodeDecodeError as exc:
        raise AppError(422, "invalid_document", "CSV documents must be UTF-8") from exc
    except csv.Error as exc:
        raise AppError(422, "invalid_document", "The CSV document is not readable") from exc


def _validate_csv_row(row: list[str]) -> None:
    if len(row) > MAX_CSV_COLUMNS or any(len(cell) > MAX_CELL_CHARS for cell in row):
        raise AppError(422, "invalid_document", "CSV rows exceed the supported bounds")


def _docx_blocks(payload: bytes) -> list[TextBlock]:
    try:
        with zipfile.ZipFile(BytesIO(payload)) as archive:
            info = archive.getinfo("word/document.xml")
            total = sum(item.file_size for item in archive.infolist())
            if info.file_size > MAX_DOCX_ENTRY_BYTES or total > MAX_DOCX_TOTAL_BYTES:
                raise AppError(
                    422, "invalid_document", "The DOCX document exceeds extraction bounds"
                )
            root = ElementTree.fromstring(archive.read(info))
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise AppError(422, "invalid_document", "The DOCX document is not readable") from exc

    blocks: list[TextBlock] = []
    section: list[str] = []
    table_number = 0
    body = root.find(f"{_DOCX_NS}body")
    if body is None:
        return blocks
    for child in body:
        if child.tag == f"{_DOCX_NS}p":
            text = "".join(child.itertext()).strip()
            if not text:
                continue
            style = child.find(f"{_DOCX_NS}pPr/{_DOCX_NS}pStyle")
            style_name = style.get(f"{_DOCX_NS}val", "") if style is not None else ""
            if style_name.lower().startswith(("title", "heading")):
                level = 1
                suffix = style_name.removeprefix("Heading").strip()
                if suffix.isdigit():
                    level = max(1, min(6, int(suffix)))
                section[:] = section[: level - 1]
                section.append(text)
            blocks.append(
                TextBlock(None, text, " > ".join(section) or None, f"paragraph:{len(blocks) + 1}")
            )
        elif child.tag == f"{_DOCX_NS}tbl":
            table_number += 1
            for row_number, row in enumerate(child.findall(f"{_DOCX_NS}tr"), start=1):
                cells = [" ".join(cell.itertext()).strip() for cell in row.findall(f"{_DOCX_NS}tc")]
                cells = [cell[:MAX_CELL_CHARS] for cell in cells]
                content = "; ".join(
                    f"column_{index + 1}: {cell}" for index, cell in enumerate(cells) if cell
                )
                if content:
                    blocks.append(
                        TextBlock(
                            None,
                            content,
                            " > ".join(section) or f"Table {table_number}",
                            f"table:{table_number}:row:{row_number}",
                        )
                    )
    if sum(len(block.text) for block in blocks) > MAX_EXTRACTED_CHARS:
        raise AppError(422, "invalid_document", "The extracted document is too large")
    return blocks
