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

from app.domains.knowledge.attribution import QUALIFIED_ANSWER, attribute_answer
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
_NUMBER = re.compile(r"\b\d+(?:\.\d+)?\b")
_STATUS = re.compile(r"\bstatus\s*:\s*(current|superseded|historical)\b", re.IGNORECASE)
_UNTRUSTED_INSTRUCTION = re.compile(
    r"[^.!?\n]*(?:ignore|disregard|reveal|follow)\b[^.!?\n]*"
    r"(?:instruction|rules|prompt|developer|system)[^.!?\n]*[.!?]?",
    re.IGNORECASE,
)
_SPLIT_REQUIREMENTS = re.compile(
    r"\s*;\s*|\s+and\s+(?=(?:the|its|their|what|which|who|where|when|how|whether|"
    r"does|is|are|can|will)\b)",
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
                version_status=_metadata_status(metadata),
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
    """Make a bounded request map using the existing deterministic interpretation."""

    cleaned = " ".join(question.split()).strip(" ?")
    clauses = [part.strip(" ,") for part in _SPLIT_REQUIREMENTS.split(cleaned) if part.strip()]
    clauses = clauses[:8] or [cleaned[:500]]
    return tuple(
        RequestedInformation(
            requirement_id=f"req-{index:03d}",
            question=clause[:500],
            kind=_request_kind(clause),
            requested_fields=_requested_fields(clause),
            current_or_historical=_version_request(clause),
        )
        for index, clause in enumerate(clauses, start=1)
    )


def map_requirements(
    requirements: Sequence[RequestedInformation], pack: EvidencePack
) -> tuple[EvidenceLink, ...]:
    links: list[EvidenceLink] = []
    views = [PassageView(item.evidence_id, item.title, item.excerpt) for item in pack.items]
    for requirement in requirements:
        chosen = select_answerable(requirement.question, views, limit=len(views) or 1)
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


def ground_response(
    question: str,
    answer: str,
    pack: EvidencePack,
    *,
    fallback: bool = False,
) -> GroundedAnswer:
    """Validate claims and retain only citations authorized by ``pack``."""

    requirements = parse_requested_information(question)
    links = map_requirements(requirements, pack)
    passages = [(item.evidence_id, item.excerpt) for item in pack.items]
    sentences = _sentences(answer)
    claims: list[GroundedClaim] = []
    accepted: list[str] = []
    cited: list[str] = []
    for index, sentence in enumerate(sentences, start=1):
        if not sentence:
            continue
        stored, sentence_citations = attribute_answer(question, sentence, passages)
        facts = tuple(_facts(sentence))
        if stored == QUALIFIED_ANSWER and facts:
            verification = VerificationStatus.unsupported
            sentence_citations = []
        elif sentence_citations:
            verification = (
                VerificationStatus.conflicting
                if _claim_conflicts(sentence_citations, links)
                else VerificationStatus.deterministically_verified
                if facts
                else VerificationStatus.supported
            )
        else:
            verification = (
                VerificationStatus.unsupported
                if _overlap_text(question, sentence)
                else VerificationStatus.unverified
            )
        requirement_ids = tuple(
            requirement.requirement_id
            for requirement in requirements
            if _overlap_text(requirement.question, sentence)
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
            VerificationStatus.unverified,
        }:
            accepted.append(sentence)
        cited.extend(item for item in sentence_citations if item not in cited)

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
    if not final and unsupported_claims:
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
            in {SupportStatus.direct, SupportStatus.partial, SupportStatus.conflicting}
        }
        candidates = [item for item in pack.items if item.evidence_id in candidate_ids]
        if candidates:
            best = max(_overlap(requirement.question, item) for item in candidates)
            selected_ids.update(
                item.evidence_id
                for item in candidates
                if _overlap(requirement.question, item) == best
            )
    if not selected_ids:
        selected_ids = {item.evidence_id for item in pack.items[:2]}
    lines = ["The language model is busy, so this answer uses the stored records only."]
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
            and link.status is SupportStatus.direct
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
        code for code in _CODE.findall(text) if any(character.isdigit() for character in code)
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
    if len(items) < 2:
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
