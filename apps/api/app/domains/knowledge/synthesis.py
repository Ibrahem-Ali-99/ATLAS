"""Sentence-level evidence helpers shared by mixed CRM and knowledge answers.

Everything here is lexical and deterministic. A sentence that shares words with a
question is shown as what the document says; it is never presented as proof that the
document entails an answer. Two sentences that state different numbers about the same
subject are reported as a difference to check, never resolved.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.domains.knowledge.evidence import _STOP, _TOKEN, _same_token

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_NUMBERED = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+\S")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_YEAR = re.compile(r"^(?:19|20)\d{2}$")
MIN_SIMILARITY = 0.5  # share of distinctive words two sentences must have in common


@dataclass(frozen=True)
class Passage:
    document_id: str
    title: str
    content: str
    section_path: str | None = None


@dataclass(frozen=True)
class Statement:
    document_id: str
    title: str
    section_path: str | None
    text: str


@dataclass(frozen=True)
class Difference:
    first: Statement
    second: Statement


def sentences(content: str) -> list[str]:
    """Body sentences of a passage; heading lines are context, not statements."""

    out: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or _is_heading(stripped):
            continue
        for part in _SENTENCE.split(stripped):
            text = " ".join(part.split()).lstrip("#-* ").strip()
            if len(text) >= 12:
                out.append(text)
    return out


def _is_heading(line: str) -> bool:
    if line.startswith("#"):
        # A heading chunk can run straight into its first sentence on one line.
        return not line.endswith((".", "!", "?"))
    if line.endswith((".", "!", "?", ";", ",")):
        return False
    letters = [char for char in line if char.isalpha()]
    caps = len(letters) >= 4 and all(char.isupper() for char in letters)
    return caps or bool(_NUMBERED.match(line) and len(line.split()) <= 10)


def terms(text: str) -> set[str]:
    return {word for word in _TOKEN.findall(text.lower()) if len(word) >= 4 and word not in _STOP}


def _overlap(sentence: str, wanted: set[str]) -> int:
    words = _TOKEN.findall(sentence.lower())
    return sum(1 for term in wanted if any(_same_token(term, word) for word in words))


def _without_heading(passage: Passage) -> str:
    """Chunks open with their own heading; the section path already says where it is."""

    if not passage.section_path:
        return passage.content
    heading = passage.section_path.split(">")[-1].strip()
    body = passage.content.lstrip("# \n")
    if heading and body.casefold().startswith(heading.casefold()):
        return body[len(heading) :].lstrip(" \n")
    return passage.content


def best_statements(passage: Passage, wanted: set[str], limit: int = 2) -> list[Statement]:
    """The sentences of a passage that share the most words with the question."""

    candidates = sentences(_without_heading(passage))
    scored = [(_overlap(item, wanted), index, item) for index, item in enumerate(candidates)]
    scored = [row for row in scored if row[0] > 0] or scored[:1]
    top = sorted(sorted(scored, key=lambda row: (-row[0], row[1]))[:limit], key=lambda row: row[1])
    return [
        Statement(passage.document_id, passage.title, passage.section_path, item)
        for _score, _index, item in top
    ]


def _numbers(text: str) -> set[str]:
    found = {item.replace(",", "") for item in _NUMBER.findall(text)}
    return {item for item in found if not _YEAR.match(item)}


def differences(statements: Sequence[Statement]) -> list[Difference]:
    """Pairs from different documents that talk about the same thing with different numbers."""

    found: list[Difference] = []
    for index, first in enumerate(statements):
        for second in statements[index + 1 :]:
            if first.document_id == second.document_id:
                continue
            left, right = _numbers(first.text), _numbers(second.text)
            if not left or not right or left == right:
                continue
            a, b = terms(first.text), terms(second.text)
            if a and b and len(a & b) / len(a | b) >= MIN_SIMILARITY:
                found.append(Difference(first, second))
    return found
