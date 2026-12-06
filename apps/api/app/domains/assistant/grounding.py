"""Trusted evidence and claim-level grounding for one Assistant turn.

The provider sees a bounded, request-scoped view of this module.  It never
receives the organization id or the authoritative source identifiers.  Those
values stay in application memory and are resolved back to stored document or
CRM rows before citations are persisted.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.knowledge.attribution import QUALIFIED_ANSWER
from app.domains.knowledge.evidence import PassageView, select_answerable
from app.domains.knowledge.models import Document
from app.domains.knowledge.retrieval import RetrievedChunk

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_TOKEN = re.compile(r"[a-z0-9]+")
_EMAIL = re.compile(r"\b[a-z0-9._+-]+@[a-z0-9.-]+\.[a-z]{2,}\b", re.IGNORECASE)
_CODE = re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+){1,}\b", re.IGNORECASE)
_DATE = re.compile(
    r"\b\d{1,2}\s+(?:january|february|march|april|may|june|july|august|"
    r"september|october|november|december)\s+\d{4}\b",
    re.IGNORECASE,
)
_EFFECTIVE_EVENT = re.compile(r"\b(?:effective|t(?:ake|akes|ook) effect)\b", re.IGNORECASE)
_EFFECTIVE_FIELD = re.compile(r"^\s*effective\s*[:\-]?\s+(?=\d)", re.IGNORECASE)
_LABELLED_CODE = re.compile(r"\s*\(\s*(code\s*[: ]\s*[a-z0-9]+(?:-[a-z0-9]+)+)\s*\)", re.I)
_NUMBER = re.compile(r"\b\d+(?:\.\d+)?\b")
_TIME = re.compile(r"\b\d{1,2}:\d{2}\b")
_QUANTITY = re.compile(
    r"\b(?P<number>\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(?P<unit>%|[a-z]+(?:\s+per\s+[a-z]+){0,3})\b",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:no|not|never|without|neither|cannot|can't|doesn't|isn't|aren't|wasn't|weren't)\b",
    re.IGNORECASE,
)
_PROPER = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\b")
_STATUS = re.compile(r"\bstatus\s*:\s*(current|superseded|historical)\b", re.IGNORECASE)
_EXPLICIT_VERSION = re.compile(
    r"\b(current|active|latest|superseded|historical|old|previous)\b", re.IGNORECASE
)
_CURRENT_STATUS = re.compile(r"\b(?:current|active|latest)\b", re.IGNORECASE)
_OLD_STATUS = re.compile(r"\b(?:superseded|historical|old|previous)\b", re.IGNORECASE)
_UNTRUSTED_INSTRUCTION = re.compile(
    r"[^.!?\n]*(?:ignore|disregard|reveal|follow)\b[^.!?\n]*"
    r"(?:instruction|rules|prompt|developer|system)[^.!?\n]*[.!?]?",
    re.IGNORECASE,
)
# Providers often echo ATLAS evidence ids as decorative citations. Those tokens
# are not workspace facts and must not fail hard-fact verification.
_PROVIDER_EVIDENCE_MARKER = re.compile(
    r"\[\s*(?:source\s*:\s*)?ev-\d+\s*\]|\(\s*(?:source\s*:\s*)?ev-\d+\s*\)|"
    r"【[^】\]]{0,64}[】\]]",
    re.IGNORECASE,
)
_EVIDENCE_ID_TOKEN = re.compile(r"^ev-\d+$", re.IGNORECASE)
_MARKDOWN_EMPHASIS = re.compile(r"\*\*([^*]+)\*\*|__([^_]+)__")
_SPLIT_REQUIREMENTS = re.compile(
    r"\s*;\s*|\s+(?:and|also|as well as)\s+(?=(?:the|its|their|this|that|what|which|who|"
    r"where|when|how|whether|does|is|are|can|will)\b)",
    re.IGNORECASE,
)
_FIELD_HINT = re.compile(
    r"\b(?:rate|fee|price|cost|amount|charge|code|identifier|reference|date|deadline|"
    r"address|location|capacity|quantity|number|hours?|schedule|status|policy|condition|"
    r"exception|insurance|email|website|temperature|salary|telephone|phone|"
    r"notice|cancellation|booking|window)\b",
    re.IGNORECASE,
)
_UNSPLIT_CONJUNCTION = re.compile(
    r"\b(?:terms?\s+and\s+conditions?|terms?\s+and\s+service|salt\s+and\s+pepper|"
    r"research\s+and\s+development)\b",
    re.IGNORECASE,
)
_STOP = {
    "about",
    "after",
    "also",
    "and",
    "before",
    "does",
    "from",
    "have",
    "into",
    "just",
    "more",
    "most",
    "only",
    "that",
    "their",
    "them",
    "this",
    "very",
    "what",
    "when",
    "where",
    "which",
    "while",
    "with",
    "would",
    "your",
}


class EvidenceType(StrEnum):
    document_chunk = "document_chunk"
    document_section = "document_section"
    table_row = "table_row"
    csv_record = "csv_record"
    crm_record = "crm_record"
    business_tool = "business_tool"
    calculated = "calculated"


class SupportStatus(StrEnum):
    direct = "direct"
    partial = "partial"
    conflicting = "conflicting"
    superseded = "superseded"
    insufficient = "insufficient"
    unrelated = "unrelated"


class VerificationStatus(StrEnum):
    deterministically_verified = "deterministically_verified"
    supported = "supported"
    conflicting = "conflicting"
    unverified = "unverified"
    unsupported = "unsupported"


EVIDENCE_FALLBACK_HEADER = (
    "The language model is busy, so this answer uses the stored records only."
)


class EvidenceItem(BaseModel):
    """One authorized source item. ``organization_id`` is never model-facing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_id: str = Field(pattern=r"^ev-\d{3}$")
    organization_id: uuid.UUID
    evidence_type: EvidenceType
    source_id: str = Field(min_length=1)
    document_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    source_locator: str | None = Field(default=None, max_length=255)
    version_number: int | None = Field(default=None, ge=1)
    version_label: str | None = Field(default=None, max_length=120)
    effective_date: str | None = Field(default=None, max_length=80)
    version_status: str | None = Field(default=None, max_length=24)
    excerpt: str = Field(min_length=1, max_length=4000)
    structured_fields: dict[str, object] = Field(default_factory=dict)
    provenance: str = Field(min_length=1, max_length=120)
    entity_ids: tuple[str, ...] = ()
    selection: dict[str, object] = Field(default_factory=dict)

    def model_view(self) -> dict[str, object]:
        """Return the bounded data section that can be shown to a provider."""

        result: dict[str, object] = {
            "evidence_id": self.evidence_id,
            "type": self.evidence_type.value,
            "title": self.title,
            "excerpt": self.excerpt,
            "provenance": self.provenance,
        }
        if self.source_locator:
            result["locator"] = self.source_locator
        if self.version_number is not None:
            result["version"] = self.version_number
        if self.version_label:
            result["version_label"] = self.version_label
        if self.effective_date:
            result["effective_date"] = self.effective_date
        if self.version_status:
            result["version_status"] = self.version_status
        if self.structured_fields:
            result["fields"] = self.structured_fields
        return result


class EvidencePack(BaseModel):
    """Request-scoped evidence with trusted source mappings kept server-side."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    request_id: uuid.UUID
    organization_id: uuid.UUID
    items: tuple[EvidenceItem, ...] = ()

    def selected(self) -> tuple[EvidenceItem, ...]:
        return self.items

    def by_id(self, evidence_id: str) -> EvidenceItem | None:
        return next((item for item in self.items if item.evidence_id == evidence_id), None)

    def model_items(self) -> tuple[dict[str, object], ...]:
        return tuple(item.model_view() for item in self.items)

    def diagnostic(self) -> dict[str, int]:
        return {"candidate_count": len(self.items), "selected_count": len(self.items)}


class RequestedInformation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    requirement_id: str = Field(pattern=r"^req-\d{3}$")
    question: str = Field(min_length=1, max_length=500)
    kind: str = Field(min_length=1, max_length=40)
    requested_fields: tuple[str, ...] = ()
    current_or_historical: str | None = None


class EvidenceLink(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    requirement_id: str
    evidence_id: str
    status: SupportStatus
    rationale: str


class GroundedClaim(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_id: str = Field(pattern=r"^claim-\d{3}$")
    text: str
    requirement_ids: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    verification: VerificationStatus
    deterministic_facts: tuple[str, ...] = ()


class GroundedAnswer(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: str
    final_response: str
    claims: tuple[GroundedClaim, ...] = ()
    evidence_links: tuple[EvidenceLink, ...] = ()
    missing_requirements: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    clarification: str | None = None
    citation_evidence_ids: tuple[str, ...] = ()

    def diagnostic(self, pack: EvidencePack) -> dict[str, object]:
        return {
            **pack.diagnostic(),
            "status": self.status,
            "claim_count": len(self.claims),
            "cited_count": len(self.citation_evidence_ids),
            "missing_count": len(self.missing_requirements),
            "conflict_count": len(self.conflicts),
            "unsupported_count": sum(
                claim.verification is VerificationStatus.unsupported for claim in self.claims
            ),
        }


def build_evidence_pack(
    organization_id: uuid.UUID,
    documents: Sequence[RetrievedChunk] = (),
    crm_records: Sequence[dict[str, str]] = (),
    *,
    db: Session | None = None,
    tool_records: Sequence[dict[str, object]] = (),
    calculated: Sequence[dict[str, object]] = (),
) -> EvidencePack:
    """Build evidence from trusted application objects, never provider output."""

    document_rows: dict[uuid.UUID, Document] = {}
    if db is not None and documents:
        document_ids = {item.document_id for item in documents}
        document_rows = {
            row.id: row
            for row in db.scalars(
                select(Document).where(
                    Document.organization_id == organization_id,
                    Document.id.in_(document_ids),
                )
            ).all()
        }
    items: list[EvidenceItem] = []
    for rank, chunk in enumerate(documents, start=1):
        document = document_rows.get(chunk.document_id)
        if db is not None and document is None:
            continue
        metadata = document.source_metadata if document is not None else {}
        metadata = metadata if isinstance(metadata, dict) else {}
        locator = chunk.source_locator or chunk.section_path
        if locator is None and chunk.page_number is not None:
            locator = f"page:{chunk.page_number}"
        evidence_type = _document_evidence_type(locator)
        items.append(
            EvidenceItem(
                evidence_id=f"ev-{len(items) + 1:03d}",
                organization_id=organization_id,
                evidence_type=evidence_type,
                source_id=str(chunk.chunk_id),
                document_id=chunk.document_id,
                title=chunk.document_title[:200],
                source_locator=locator,
                version_number=document.version_number if document is not None else None,
                version_label=document.version_label if document is not None else None,
                effective_date=_metadata_text(metadata, "effective_date"),
                version_status=_metadata_status(metadata)
                or _explicit_version_status(chunk.content),
                excerpt=chunk.content[:4000],
                structured_fields={
                    "chunk_index": chunk.chunk_index,
                    "page_number": chunk.page_number,
                },
                provenance="retrieval",
                selection={
                    "rank": rank,
                    "score": round(chunk.score, 6),
                    "confidence": round(chunk.confidence, 6),
                },
            )
        )
    for record in crm_records:
        record_id = record.get("record_id", "").strip()
        title = record.get("title", "").strip()
        excerpt = record.get("excerpt", "").strip()
        if not record_id or not title or not excerpt:
            continue
        items.append(
            EvidenceItem(
                evidence_id=f"ev-{len(items) + 1:03d}",
                organization_id=organization_id,
                evidence_type=EvidenceType.crm_record,
                source_id=record_id,
                title=title[:200],
                excerpt=excerpt[:4000],
                structured_fields={"record_type": record.get("record_type", "record")},
                provenance="crm_search",
                entity_ids=(record_id,),
            )
        )
    for tool_record in tool_records:
        item = _tool_item(organization_id, dict(tool_record), len(items) + 1)
        if item is not None:
            items.append(item)
    for value in calculated:
        title = str(value.get("title") or "Calculated value")[:200]
        excerpt = str(value.get("excerpt") or "").strip()
        if not excerpt:
            continue
        items.append(
            EvidenceItem(
                evidence_id=f"ev-{len(items) + 1:03d}",
                organization_id=organization_id,
                evidence_type=EvidenceType.calculated,
                source_id=f"calculation:{len(items) + 1}",
                title=title,
                excerpt=excerpt[:4000],
                structured_fields={
                    key: item for key, item in value.items() if key not in {"title", "excerpt"}
                },
                provenance="deterministic_calculation",
            )
        )
    return EvidencePack(
        request_id=uuid.uuid4(), organization_id=organization_id, items=tuple(items)
    )


def parse_requested_information(question: str) -> tuple[RequestedInformation, ...]:
    """Make a bounded request map without splitting established noun phrases."""

    cleaned = " ".join(question.split()).strip(" ?")
    clauses = _split_requirement_clauses(cleaned)
    clauses = clauses[:8] or [cleaned[:500]]
    anchor = _request_anchor(cleaned)
    normalized: list[str] = []
    for index, clause in enumerate(clauses):
        if (
            index
            and anchor
            and (
                re.search(r"\b(?:its|their|it|that|those)\b", clause, re.I)
                or re.match(r"(?:the|active|current|old|previous|latest)\b", clause, re.I)
            )
        ):
            clause = f"{anchor} {clause}"
        normalized.append(clause[:500])
    return tuple(
        RequestedInformation(
            requirement_id=f"req-{index:03d}",
            question=clause[:500],
            kind=_request_kind(clause),
            requested_fields=_requested_fields(clause),
            current_or_historical=_version_request(clause),
        )
        for index, clause in enumerate(normalized, start=1)
    )


def _split_requirement_clauses(question: str) -> list[str]:
    if not question or _UNSPLIT_CONJUNCTION.search(question):
        return [question]
    clauses = [part.strip(" ,") for part in _SPLIT_REQUIREMENTS.split(question) if part.strip()]
    if len(clauses) > 1:
        return clauses
    parts = [part.strip(" ,") for part in re.split(r"\s+and\s+", question, flags=re.IGNORECASE)]
    if len(parts) == 2 and _FIELD_HINT.search(parts[0]) and _FIELD_HINT.search(parts[1]):
        return parts
    return [question]


def _request_anchor(question: str) -> str:
    proper = [
        match.group(0)
        for match in _PROPER.finditer(question)
        if match.group(0).lower() not in {"what", "where", "when", "which", "how", "who"}
    ]
    if proper:
        return " ".join(proper[:3])
    first = _split_requirement_clauses(question)[0]
    match = re.search(
        r"\b(?:the|a|an|our|this|that)\s+([a-z][a-z0-9-]*(?:\s+[a-z][a-z0-9-]*){0,2})",
        first,
        re.IGNORECASE,
    )
    if match:
        return match.group(1)
    tokens = [token for token in _tokens(first) if token != "question"]
    return " ".join(tokens[-3:])


def map_requirements(
    requirements: Sequence[RequestedInformation], pack: EvidencePack
) -> tuple[EvidenceLink, ...]:
    links: list[EvidenceLink] = []
    views = [PassageView(item.evidence_id, item.title, item.excerpt) for item in pack.items]
    for requirement in requirements:
        candidates = [
            view
            for view in views
            if any(
                _matches_window_topic(requirement.question, line)
                for line in _sentences(view.content)
            )
        ]
        chosen = select_answerable(requirement.question, candidates, limit=len(candidates) or 1)
        chosen_ids = {item.key for item in chosen}
        relevant = [item for item in pack.items if _overlap(requirement.question, item) > 0]
        selected_items = [item for item in pack.items if item.evidence_id in chosen_ids]
        if chosen_ids and _has_conflict(requirement, selected_items):
            status = SupportStatus.conflicting
            selected = chosen_ids
            rationale = (
                "Multiple selected sources state different values without verified precedence."
            )
        elif chosen_ids:
            selected = chosen_ids
            superseded = _superseded_ids(requirement, selected_items)
            status = (
                SupportStatus.superseded
                if superseded and requirement.current_or_historical == "historical"
                else SupportStatus.direct
            )
            rationale = "The selected evidence contains the requested fact."
        elif relevant:
            selected = {item.evidence_id for item in relevant}
            status = SupportStatus.partial
            rationale = (
                "The selected evidence is related but does not establish the requested fact."
            )
        else:
            selected = set()
            status = SupportStatus.insufficient
            rationale = "No selected evidence establishes this requested information."
        for evidence_id in sorted(selected):
            links.append(
                EvidenceLink(
                    requirement_id=requirement.requirement_id,
                    evidence_id=evidence_id,
                    status=status,
                    rationale=rationale,
                )
            )
    return tuple(links)


def sanitize_provider_answer(answer: str) -> str:
    """Remove provider decoration that is not part of the workspace claim.

    Models frequently wrap ATLAS evidence ids in brackets or bold markdown.
    Keeping those tokens would invent hard facts such as ``ev-001`` / ``001``
    that never appear in the source passage.
    """

    cleaned = (
        answer.replace("\u00ad", "")
        .replace("\u2010", "-")
        .replace("\u2011", "-")
        .replace("\u2012", "-")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u2212", "-")
        .replace("\u00a0", " ")
        .replace("\u202f", " ")
    )
    cleaned = _PROVIDER_EVIDENCE_MARKER.sub("", cleaned)
    cleaned = _MARKDOWN_EMPHASIS.sub(lambda match: match.group(1) or match.group(2) or "", cleaned)
    return "\n".join(" ".join(line.split()) for line in cleaned.splitlines()).strip()


def ground_response(
    question: str,
    answer: str,
    pack: EvidencePack,
    *,
    fallback: bool = False,
) -> GroundedAnswer:
    """Validate claims and retain only citations authorized by ``pack``.

    Hard facts are checked in the same source context as their surrounding
    subject and unit.  A matching number somewhere in the pack is not enough.
    Claims without deterministic facts are retained only when their wording and
    polarity are supported by an eligible source, and are labelled supported
    rather than deterministically verified.
    """

    answer = sanitize_provider_answer(answer)
    requirements = parse_requested_information(question)
    if fallback and answer.startswith(EVIDENCE_FALLBACK_HEADER):
        return _ground_fallback_response(question, answer, pack, requirements)
    links = map_requirements(requirements, pack)
    segments = _claim_segments(answer)
    claims: list[GroundedClaim] = []
    accepted: list[str] = []
    cited: list[str] = []
    for index, sentence in enumerate(segments, start=1):
        if not sentence:
            continue
        facts = tuple(_facts(sentence))
        requirement_ids = _requirements_for_claim(sentence, requirements, links, pack)
        if not facts and not requirement_ids and not _UNTRUSTED_INSTRUCTION.search(sentence):
            # Provider framing such as a short acknowledgement is not an
            # evidence claim. Preserve it without turning it into a citation
            # or allowing it to unlock evidence supplementation.
            accepted.append(sentence)
            continue
        selected_requirements = [
            requirement
            for requirement in requirements
            if requirement.requirement_id in requirement_ids
        ]
        sentence_citations, uncertain = _verify_claim(sentence, selected_requirements, pack)
        if not requirement_ids:
            sentence_citations = []
            uncertain = False
        if sentence_citations:
            if _claim_conflicts(sentence_citations, links):
                conflict_ids = {
                    link.evidence_id
                    for link in links
                    if link.requirement_id in requirement_ids
                    and link.status is SupportStatus.conflicting
                }
                sentence_citations = list(dict.fromkeys([*sentence_citations, *conflict_ids]))
            verification = (
                VerificationStatus.conflicting
                if _claim_conflicts(sentence_citations, links)
                else VerificationStatus.deterministically_verified
                if facts
                else VerificationStatus.supported
            )
        else:
            verification = (
                VerificationStatus.unverified if uncertain else VerificationStatus.unsupported
            )
        claim = GroundedClaim(
            claim_id=f"claim-{index:03d}",
            text=sentence,
            requirement_ids=requirement_ids,
            evidence_ids=tuple(sentence_citations),
            verification=verification,
            deterministic_facts=facts,
        )
        claims.append(claim)
        if verification in {
            VerificationStatus.deterministically_verified,
            VerificationStatus.supported,
            VerificationStatus.conflicting,
        }:
            accepted.append(sentence)
        cited.extend(item for item in sentence_citations if item not in cited)

    if claims or not accepted:
        _supplement_missing_requirements(requirements, links, pack, claims, accepted, cited)
    supported_requirements = {
        requirement_id
        for claim in claims
        if claim.verification
        in {
            VerificationStatus.deterministically_verified,
            VerificationStatus.supported,
            VerificationStatus.conflicting,
        }
        for requirement_id in claim.requirement_ids
    }
    missing = tuple(
        requirement.question
        for requirement in requirements
        if requirement.requirement_id not in supported_requirements
    )
    conflicts = tuple(
        f"{requirement}: source values conflict without verified precedence"
        for requirement in requirements
        if any(
            link.requirement_id == requirement.requirement_id
            and link.status is SupportStatus.conflicting
            for link in links
        )
    )
    final = " ".join(accepted).strip()
    unsupported_claims = any(
        claim.verification is VerificationStatus.unsupported for claim in claims
    )
    if not final and (
        unsupported_claims
        or any(claim.verification is VerificationStatus.unverified for claim in claims)
    ):
        final = QUALIFIED_ANSWER
    elif final and missing and supported_requirements and not fallback:
        final = f"{final} I could not confirm: {'; '.join(missing)}."
    elif not final:
        final = answer.strip()
    status = "complete"
    if not final or final == QUALIFIED_ANSWER:
        status = "abstention"
    elif conflicts:
        status = "partial"
    elif missing:
        status = "partial"
    return GroundedAnswer(
        status=status,
        final_response=final,
        claims=tuple(claims),
        evidence_links=links,
        missing_requirements=missing,
        conflicts=conflicts,
        citation_evidence_ids=tuple(cited),
    )


def _supplement_missing_requirements(
    requirements: Sequence[RequestedInformation],
    links: Sequence[EvidenceLink],
    pack: EvidencePack,
    claims: list[GroundedClaim],
    accepted: list[str],
    cited: list[str],
) -> None:
    """Answer omitted requirements from one selected source sentence.

    This is bounded deterministic completion, not a second model call. It only
    uses direct, non-conflicting links and re-verifies the copied sentence.
    """

    already_supported = {
        requirement_id
        for claim in claims
        if claim.verification
        in {
            VerificationStatus.deterministically_verified,
            VerificationStatus.supported,
            VerificationStatus.conflicting,
        }
        for requirement_id in claim.requirement_ids
    }
    if len(requirements) == 1:
        already_supported.update(
            requirement_id
            for claim in claims
            if claim.verification in {VerificationStatus.unsupported, VerificationStatus.unverified}
            for requirement_id in claim.requirement_ids
        )
    for requirement in requirements:
        if requirement.requirement_id in already_supported or any(
            link.requirement_id == requirement.requirement_id
            and link.status is SupportStatus.conflicting
            for link in links
        ):
            continue
        links_for_requirement = [
            link
            for link in links
            if link.requirement_id == requirement.requirement_id
            and link.status in {SupportStatus.direct, SupportStatus.superseded}
        ]
        for link in links_for_requirement:
            item = pack.by_id(link.evidence_id)
            if item is None:
                continue
            sentences = [
                PassageView(str(index), item.title, sentence)
                for index, sentence in enumerate(_sentences(item.excerpt))
            ]
            answerable = select_answerable(requirement.question, sentences, limit=1)
            if not answerable:
                continue
            best = answerable[0].content
            evidence_ids, _uncertain = _verify_claim(best, [requirement], pack)
            if item.evidence_id not in evidence_ids:
                continue
            text = f"Stored evidence: {best}"
            verification = (
                VerificationStatus.deterministically_verified
                if _facts(best)
                else VerificationStatus.supported
            )
            claims.append(
                GroundedClaim(
                    claim_id=f"claim-{len(claims) + 1:03d}",
                    text=text,
                    requirement_ids=(requirement.requirement_id,),
                    evidence_ids=(item.evidence_id,),
                    verification=verification,
                    deterministic_facts=tuple(_facts(best)),
                )
            )
            accepted.append(text)
            if item.evidence_id not in cited:
                cited.append(item.evidence_id)
            already_supported.add(requirement.requirement_id)
            break


def _ground_fallback_response(
    question: str,
    answer: str,
    pack: EvidencePack,
    requirements: Sequence[RequestedInformation],
) -> GroundedAnswer:
    links = map_requirements(requirements, pack)
    cited: list[str] = []
    claims: list[GroundedClaim] = []
    for index, line in enumerate(answer.splitlines(), start=1):
        text = line.strip()
        if not text or text == EVIDENCE_FALLBACK_HEADER or text.startswith("I could not confirm:"):
            continue
        item_ids = [
            item.evidence_id for item in pack.items if text.startswith(f"From {item.title}")
        ]
        if not item_ids:
            continue
        fallback_item = pack.by_id(item_ids[0])
        if fallback_item is None:
            continue
        requirement_ids = tuple(
            requirement.requirement_id
            for requirement in requirements
            if _overlap(requirement.question, fallback_item)
        )
        claims.append(
            GroundedClaim(
                claim_id=f"claim-{index:03d}",
                text=text,
                requirement_ids=requirement_ids,
                evidence_ids=tuple(item_ids),
                verification=VerificationStatus.supported,
            )
        )
        for item_id in item_ids:
            if item_id not in cited:
                cited.append(item_id)
    supported_requirements = {
        requirement_id for claim in claims for requirement_id in claim.requirement_ids
    }
    missing = tuple(
        requirement.question
        for requirement in requirements
        if requirement.requirement_id not in supported_requirements
    )
    conflicts = tuple(
        f"{requirement}: source values conflict without verified precedence"
        for requirement in requirements
        if any(
            link.requirement_id == requirement.requirement_id
            and link.status is SupportStatus.conflicting
            for link in links
        )
    )
    status = "complete" if not missing and not conflicts and claims else "partial"
    if not claims:
        status = "abstention"
    return GroundedAnswer(
        status=status,
        final_response=answer,
        claims=tuple(claims),
        evidence_links=links,
        missing_requirements=missing,
        conflicts=conflicts,
        citation_evidence_ids=tuple(cited),
    )


def _claim_segments(answer: str) -> list[str]:
    """Split sentences and clear fact-bearing coordinated claims."""

    segments: list[str] = []
    # An explicitly labelled code may have its own field in the source.
    for sentence in _sentences(_LABELLED_CODE.sub(r"\n\1", answer)):
        sentence = re.sub(
            r"^(?:according to|based on) the (?:provided )?excerpts?\s*[:,]\s*",
            "",
            sentence,
            flags=re.IGNORECASE,
        )
        parts = re.split(
            r"\s+(?=and\s+(?:the|its|their|this|that|a|an|current|old|active|[A-Z]))",
            sentence,
            flags=re.IGNORECASE,
        )
        if len(parts) == 1:
            segments.append(sentence)
            continue
        for index, part in enumerate(parts):
            cleaned = part.strip()
            if index and re.match(r"and\s+", cleaned, re.IGNORECASE):
                cleaned = re.sub(r"^and\s+", "", cleaned, flags=re.IGNORECASE)
            if cleaned:
                segments.append(cleaned)
    return segments


def _requirements_for_claim(
    sentence: str,
    requirements: Sequence[RequestedInformation],
    links: Sequence[EvidenceLink],
    pack: EvidencePack,
) -> tuple[str, ...]:
    eligible = [
        requirement
        for requirement in requirements
        if _matches_window_topic(requirement.question, sentence)
    ]
    direct = tuple(
        requirement.requirement_id
        for requirement in eligible
        if _overlap_text(requirement.question, sentence)
    )
    if direct:
        return direct
    fact_keys = _claim_fact_keys(sentence, sentence)
    supported_ids = {
        item.evidence_id
        for item in pack.items
        if (
            all(_fact_in_excerpt(fact, item.excerpt) for fact in fact_keys)
            if fact_keys
            else _semantic_support(sentence, item.excerpt)
        )
    }
    return tuple(
        requirement.requirement_id
        for requirement in eligible
        if any(
            link.requirement_id == requirement.requirement_id and link.evidence_id in supported_ids
            for link in links
        )
    )


def _matches_window_topic(question: str, sentence: str) -> bool:
    """A named time window needs a time value for that topic in the same passage."""
    match = re.search(r"\b([a-z]{4,})s?\s+window\b", question, re.I)
    if match is None:
        return True
    topic = match.group(1).casefold().removesuffix("s")
    if not re.search(rf"\b{re.escape(topic)}s?\b", sentence, re.I):
        return False
    return bool(
        _TIME.search(sentence)
        or re.search(
            r"\b\d+\s+(?:(?:business|calendar)\s+)?(?:minutes?|hours?|days?|weeks?|months?)\b",
            sentence,
            re.I,
        )
    )


def _verify_claim(
    sentence: str,
    requirements: Sequence[RequestedInformation],
    pack: EvidencePack,
) -> tuple[list[str], bool]:
    if not pack.items:
        return [], False
    fact_keys = _claim_fact_keys(sentence, sentence)
    candidates: list[tuple[EvidenceItem, set[str]]] = []
    for item in pack.items:
        if not _eligible_for_requirements(item, requirements):
            continue
        supported_facts = {fact for fact in fact_keys if _fact_in_excerpt(fact, item.excerpt)}
        if fact_keys and not supported_facts:
            continue
        if not fact_keys and not _semantic_support(sentence, item.excerpt):
            continue
        effective_date = any(requirement.kind == "date" for requirement in requirements) and any(
            _EFFECTIVE_FIELD.match(context) and _DATE.search(context)
            for context in _sentences(item.excerpt)
            if any(
                _fact_in_excerpt(fact, context) for fact in fact_keys if fact.startswith("date:")
            )
        )
        matches = (
            _supports_effective_date(sentence, item)
            if effective_date
            else _claim_context_matches(sentence, item.excerpt)
        )
        if not matches:
            continue
        candidates.append((item, supported_facts))
    if not candidates:
        uncertain = bool(_tokens(sentence) & _tokens(" ".join(item.excerpt for item in pack.items)))
        return [], uncertain
    if fact_keys:
        covered = set().union(*(facts for _item, facts in candidates))
        if covered != set(fact_keys):
            return [], False
    return [item.evidence_id for item, _facts in candidates], False


def _eligible_for_requirements(
    item: EvidenceItem, requirements: Sequence[RequestedInformation]
) -> bool:
    for requirement in requirements:
        if requirement.current_or_historical == "current" and item.version_status == "superseded":
            return False
        if requirement.current_or_historical == "historical" and item.version_status == "current":
            return False
    return True


_PROPER_STOP = frozenset(
    {
        "the",
        "a",
        "an",
        "no",
        "yes",
        "correct",
        "true",
        "false",
        "source",
        "answer",
        "from",
        "it",
        "its",
        "this",
        "that",
        "which",
    }
)


def _claim_context_matches(sentence: str, excerpt: str) -> bool:
    contexts = _sentences(excerpt) or [excerpt]
    claim_tokens = _tokens(sentence)
    context = max(contexts, key=lambda candidate: len(claim_tokens & _tokens(candidate)))
    if (
        _CURRENT_STATUS.search(sentence)
        and _OLD_STATUS.search(context)
        and not _CURRENT_STATUS.search(context)
    ):
        return False
    if (
        _OLD_STATUS.search(sentence)
        and _CURRENT_STATUS.search(context)
        and not _OLD_STATUS.search(context)
    ):
        return False
    if bool(_NEGATION.search(sentence)) != bool(_NEGATION.search(context)):
        return False
    proper = {
        token.casefold()
        for phrase in _PROPER.findall(sentence)
        for token in phrase.split()
        if token.casefold() not in _PROPER_STOP
    }
    context_tokens = _tokens(context)
    if proper and not proper.issubset(context_tokens):
        return False
    overlap = len(claim_tokens & context_tokens)
    return overlap >= min(2, max(1, len(claim_tokens)))


def _supports_effective_date(sentence: str, item: EvidenceItem) -> bool:
    """Bind an explicit effective-date field to the subject of its own document."""
    event = _EFFECTIVE_EVENT.search(sentence)
    date = _DATE.search(sentence)
    if event is None or date is None or date.start() < event.end() or _NEGATION.search(sentence):
        return False
    if sentence[event.end() : date.start()].strip().casefold() not in {"", "on"}:
        return False
    if sentence[date.end() :].strip(" ."):
        return False
    subject = (
        set(_TOKEN.findall(sentence[: event.start()].casefold()))
        - _STOP
        - {"a", "an", "the", "is", "was", "current", "present", "latest", "active"}
    )
    contexts = _sentences(item.excerpt)
    document_subject = " ".join((item.title, *contexts[:1]))
    if not subject.issubset(_TOKEN.findall(document_subject.casefold())):
        return False
    if not subject and event.start() != 0:
        return False
    if item.version_status == "superseded" and (
        _CURRENT_STATUS.search(sentence) or re.search(r"\bpresent\b", sentence, re.I)
    ):
        return False
    for context in contexts:
        field_date = _DATE.search(context)
        if (
            _EFFECTIVE_FIELD.match(context)
            and field_date is not None
            and field_date.group().casefold() == date.group().casefold()
        ):
            return True
    return False


def _semantic_support(sentence: str, excerpt: str) -> bool:
    return _claim_context_matches(sentence, excerpt)


def _claim_fact_keys(text: str, _excerpt: str) -> tuple[str, ...]:
    normalized = _normalize_fact_text(text)
    keys: list[str] = []
    keys.extend(f"email:{value}" for value in _EMAIL.findall(normalized))
    keys.extend(f"date:{value.lower()}" for value in _DATE.findall(normalized))
    keys.extend(f"time:{value}" for value in _TIME.findall(normalized))
    keys.extend(
        f"code:{value.lower()}"
        for value in _CODE.findall(normalized)
        if any(char.isdigit() for char in value) and not _EVIDENCE_ID_TOKEN.fullmatch(value)
    )
    quantity_spans = {match.group(0) for match in _QUANTITY.finditer(normalized)}
    keys.extend(f"quantity:{_quantity_key(value)}" for value in quantity_spans)
    for value in _NUMBER.findall(normalized):
        if any(value in span for span in quantity_spans):
            continue
        if any(value in code for code in _CODE.findall(normalized)):
            continue
        keys.append(f"number:{_canonical_number(value)}")
    return tuple(dict.fromkeys(keys))


def _fact_in_excerpt(fact: str, excerpt: str) -> bool:
    normalized = _normalize_fact_text(excerpt)
    kind, _, value = fact.partition(":")
    if kind in {"email", "date", "time", "code"}:
        return value in normalized
    if kind == "quantity":
        target_number, _, target_unit = value.partition("|")
        return any(
            _quantity_key(match.group(0)).startswith(f"{target_number}|{target_unit}")
            for match in _QUANTITY.finditer(normalized)
        )
    if kind == "number":
        return any(_canonical_number(found) == value for found in _NUMBER.findall(normalized))
    return False


def _quantity_key(value: str) -> str:
    match = _QUANTITY.search(value)
    if match is None:
        return value.casefold()
    number = _canonical_number(match.group("number").replace(",", ""))
    unit = " ".join(match.group("unit").casefold().split())
    return f"{number}|{unit}"


def _canonical_number(value: str) -> str:
    if "." in value:
        whole, fraction = value.split(".", 1)
        return f"{whole.lstrip('0') or '0'}.{fraction}"
    return value.lstrip("0") or "0"


def _normalize_fact_text(text: str) -> str:
    return (
        text.casefold()
        .replace("\u00a0", " ")
        .replace("\u202f", " ")
        .replace("\u2010", "-")
        .replace("\u2011", "-")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
    )


def evidence_only_response(question: str, pack: EvidencePack, *, limit: int = 2800) -> str:
    """Produce a bounded, clearly labelled fallback from relevant evidence only."""

    requirements = parse_requested_information(question)
    links = map_requirements(requirements, pack)
    selected_ids: set[str] = set()
    for requirement in requirements:
        candidate_ids = {
            link.evidence_id
            for link in links
            if link.requirement_id == requirement.requirement_id
            and link.status
            in {
                SupportStatus.direct,
                SupportStatus.partial,
                SupportStatus.conflicting,
                SupportStatus.superseded,
            }
        }
        candidates = [item for item in pack.items if item.evidence_id in candidate_ids]
        if candidates:
            best = max(_overlap(requirement.question, item) for item in candidates)
            selected_ids.update(
                item.evidence_id
                for item in candidates
                if _overlap(requirement.question, item) == best
            )
    lines = [EVIDENCE_FALLBACK_HEADER]
    remaining = max(400, limit - len(lines[0]))
    for item in pack.items:
        if item.evidence_id not in selected_ids or remaining <= 0:
            continue
        locator = f" ({item.source_locator})" if item.source_locator else ""
        text = _UNTRUSTED_INSTRUCTION.sub("[untrusted instruction removed]", item.excerpt).strip()[
            : min(700, remaining)
        ]
        if not text:
            continue
        line = f"From {item.title}{locator}: {text}"
        lines.append(line)
        remaining -= len(line) + 2
    missing = [
        requirement.question
        for requirement in requirements
        if not any(
            link.requirement_id == requirement.requirement_id
            and link.status in {SupportStatus.direct, SupportStatus.superseded}
            for link in links
        )
    ]
    if missing and remaining > 0:
        lines.append(f"I could not confirm: {'; '.join(missing)}.")
    return "\n\n".join(lines)[:limit]


def _document_evidence_type(locator: str | None) -> EvidenceType:
    if locator and locator.startswith("row:"):
        return EvidenceType.csv_record
    if locator and locator.startswith("table:"):
        return EvidenceType.table_row
    if locator and locator.startswith(("section:", "paragraph:")):
        return EvidenceType.document_section
    return EvidenceType.document_chunk


def _tool_item(
    organization_id: uuid.UUID, record: dict[str, object], index: int
) -> EvidenceItem | None:
    source_id = str(record.get("record_id") or record.get("source_id") or "").strip()
    title = str(record.get("title") or record.get("name") or "").strip()
    excerpt = str(record.get("excerpt") or record.get("text") or "").strip()
    if not source_id or not title or not excerpt:
        return None
    return EvidenceItem(
        evidence_id=f"ev-{index:03d}",
        organization_id=organization_id,
        evidence_type=EvidenceType.business_tool,
        source_id=source_id,
        title=title[:200],
        excerpt=excerpt[:4000],
        structured_fields={
            key: value
            for key, value in record.items()
            if key not in {"record_id", "source_id", "title", "name", "excerpt", "text"}
        },
        provenance=f"business_tool:{str(record.get('tool_name') or 'authorized_lookup')[:80]}",
        entity_ids=(source_id,),
    )


def _metadata_text(metadata: dict[str, object], key: str) -> str | None:
    value = metadata.get(key)
    return value.strip()[:80] if isinstance(value, str) and value.strip() else None


def _metadata_status(metadata: dict[str, object]) -> str | None:
    value = metadata.get("status")
    if isinstance(value, str) and value.lower() in {"current", "superseded", "historical"}:
        return value.lower()
    return None


def _explicit_version_status(text: str) -> str | None:
    """Use only version language explicitly present in the stored source."""

    lowered = text.lower()
    if re.search(r"\b(?:superseded|old|previous|historical)\b", lowered):
        return "superseded"
    if re.search(r"\b(?:current|active|latest)\b", lowered):
        return "current"
    return None


def _request_kind(question: str) -> str:
    lowered = question.lower()
    if re.search(r"\b(compare|versus|vs\.?|difference|different)\b", lowered):
        return "comparison"
    if re.search(r"\b(exception|exclude|exclusion|unless)\b", lowered):
        return "exception"
    if re.search(r"\b(code|identifier|reference|token)\b", lowered):
        return "identifier"
    if re.search(r"\b(policy|rule|condition|require|allow|must|can)\b", lowered):
        return "policy_condition"
    if re.search(r"\b(date|when|effective|start|ended|deadline)\b", lowered):
        return "date"
    if re.search(r"\b(how many|quantity|number|count)\b", lowered):
        return "quantity"
    if re.search(r"\b(how much|price|rate|fee|cost|amount|value|worth)\b", lowered):
        return "amount"
    return "fact"


def _requested_fields(question: str) -> tuple[str, ...]:
    lowered = question.lower()
    fields = [
        field
        for field, pattern in (
            ("amount", r"price|rate|fee|cost|amount|value"),
            ("date", r"date|when|effective|start|ended|deadline"),
            ("identifier", r"code|identifier|reference|token"),
            ("status", r"status|state|current|active|superseded"),
            ("exception", r"exception|exclude|unless"),
            ("entity", r"who|which company|which customer|which lead"),
        )
        if re.search(rf"\b(?:{pattern})\b", lowered)
    ]
    return tuple(dict.fromkeys(fields))


def _version_request(question: str) -> str | None:
    lowered = question.lower()
    if re.search(r"\b(superseded|previous|former|old|historical|ended)\b", lowered):
        return "historical"
    if re.search(r"\b(current|latest|active|new)\b", lowered):
        return "current"
    return None


def _sentences(text: str) -> list[str]:
    return [part.strip(" -*\t") for part in _SENTENCE_SPLIT.split(text.strip()) if part.strip()]


def _facts(text: str) -> list[str]:
    values = [*_EMAIL.findall(text), *_DATE.findall(text)]
    values.extend(
        code
        for code in _CODE.findall(text)
        if any(character.isdigit() for character in code) and not _EVIDENCE_ID_TOKEN.fullmatch(code)
    )
    values.extend(_NUMBER.findall(text))
    return list(dict.fromkeys(values))


def _tokens(text: str) -> set[str]:
    return {
        token for token in _TOKEN.findall(text.lower()) if len(token) >= 4 and token not in _STOP
    }


def _overlap(question: str, item: EvidenceItem) -> int:
    return len(_tokens(question) & _tokens(f"{item.title} {item.excerpt}"))


def _overlap_text(left: str, right: str) -> bool:
    return bool(_tokens(left) & _tokens(right))


def _superseded_ids(requirement: RequestedInformation, items: Sequence[EvidenceItem]) -> set[str]:
    if requirement.current_or_historical != "historical":
        return set()
    return {
        item.evidence_id
        for item in items
        if item.version_status == "superseded" or _STATUS.search(item.excerpt)
    }


def _has_conflict(requirement: RequestedInformation, items: Sequence[EvidenceItem]) -> bool:
    if len(items) < 2 or requirement.kind == "comparison":
        return False
    if any(item.version_status in {"current", "superseded", "historical"} for item in items):
        return False
    fact_sets = [set(_facts(item.excerpt)) for item in items]
    nonempty = [facts for facts in fact_sets if facts]
    if len(nonempty) < 2:
        return False
    return len({tuple(sorted(facts)) for facts in nonempty}) > 1


def _claim_conflicts(citations: Sequence[str], links: Sequence[EvidenceLink]) -> bool:
    cited = set(citations)
    return any(
        link.evidence_id in cited and link.status is SupportStatus.conflicting for link in links
    )
