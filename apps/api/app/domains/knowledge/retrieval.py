import math
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.domains.knowledge.models import Chunk, Document, DocumentStatus
from app.domains.knowledge.vectors import (
    index_identity,
    lock_embedding_index,
    model_clause,
    vector_column,
)
from app.integrations.language import EmbeddingClient, OpenAICompatibleEmbeddingClient
from app.integrations.resolver import resolve_settings

# Candidates may sit as far as ATLAS_MAX_COSINE_DISTANCE (0.55).
# A vector-only hit is evidence only at or below this distance.
# nomic-embed-text paraphrases with no shared words measured 0.37–0.43.
# An unsupported address question measured 0.48 against the same passage.
# Full-text matches stay citable past this line, including an exact code at 0.47.
VECTOR_ONLY_MAX_DISTANCE = 0.45

# Candidate search stays broad. Answerability is a separate stage.
# Tuned on the Feld development split only. The inspected held-out set and the
# fresh final set must not change this name.
PRODUCTION_PIPELINE = "answerable"

PipelineName = Literal[
    "lexical",
    "dense",
    "baseline",
    "hybrid",
    "hybrid_meta",
    "hybrid_rerank",
    "hybrid_full",
    "answerable",
]


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    chunk_index: int
    page_number: int | None
    content: str
    score: float
    confidence: float
    section_path: str | None = None
    source_locator: str | None = None
    # "supported": passes the lexical support check. "weak": retrieved and ranked, but it
    # accounts for too little of the question to be quoted as evidence. Only callers that
    # pass include_weak=True ever see weak passages.
    support: Literal["supported", "weak"] = "supported"
    # "semantic": promoted by the experimental evidence assessment, not by word support.
    basis: Literal["lexical", "semantic"] = "lexical"


@dataclass
class _Candidate:
    chunk: Chunk
    title: str
    score: float
    distance: float | None
    lexical: bool
    shared_terms: int = 0
    lexical_strict: bool = False
    promoted: bool = False

    @property
    def context(self) -> str:
        """Document title plus heading path: where this passage sits, not what it says."""

        path = self.chunk.section_path
        return f"{self.title} {path}" if path else self.title


# PostgreSQL returns equal scores in any order, and fusion scores a passage by its
# position, so ties need a defined order: newer document first, then reading order.
_TIE_ORDER = (
    Document.created_at.desc(),
    Document.title.asc(),
    Document.id.asc(),
    Chunk.chunk_index.asc(),
)


def searchable_document(db: Session, organization_id: uuid.UUID) -> ColumnElement[bool]:
    """Indexed documents, including one whose replacement is still being indexed.

    Passages change only in the transaction that completes a replacement, so until then
    the stored ones are the previous version. The wider filter is used only while such a
    document exists: it can change the query plan.
    """

    ready = Document.status == DocumentStatus.ready
    pending = Document.source_metadata["pending_replacement"].as_string().is_not(None)
    replacing = db.scalar(
        select(Document.id)
        .where(
            Document.organization_id == organization_id,
            Document.status != DocumentStatus.ready,
            pending,
        )
        .limit(1)
    )
    return ready if replacing is None else or_(ready, pending)


def search_chunks(
    db: Session,
    organization_id: uuid.UUID,
    query_text: str,
    embedder: EmbeddingClient,
    *,
    limit: int = 5,
    pipeline: Literal[
        "lexical",
        "dense",
        "baseline",
        "hybrid",
        "hybrid_meta",
        "hybrid_rerank",
        "hybrid_full",
        "answerable",
    ] = "hybrid",
    include_weak: bool = False,
) -> list[RetrievedChunk]:
    """Retrieve ready chunks for one organization.

    A passage that fails the lexical support check is dropped by default. With
    ``include_weak`` it is returned after the supported passages, labelled
    ``support="weak"``, so a paraphrase is not silently lost; the caller decides how
    to present it and must not treat it as evidence.

    ``lexical`` is full-text only. ``dense`` is the vector-only gate.
    ``baseline`` fuses AND full-text with vector neighbors by reciprocal rank.
    ``hybrid`` adds an OR full-text query. ``hybrid_meta`` adds title filtering.
    ``hybrid_rerank`` replaces reciprocal-rank order with the second-stage score.
    ``hybrid_full`` applies that score, title filtering, and near-duplicate removal.
    ``answerable`` uses the hybrid candidate pool, then keeps passages that
    contain the requested fact.
    """

    query = query_text.strip()
    if len(query) < 2:
        return []
    from app.domains.knowledge.trace import embed_query, record_retrieval

    vector = embed_query(embedder, query)
    custom = getattr(embedder, "settings", None)
    settings = custom if isinstance(custom, Settings) else get_settings()
    lock_embedding_index(db, organization_id, shared=True)
    use_vectors = True
    if isinstance(embedder, OpenAICompatibleEmbeddingClient):
        try:
            current = resolve_settings(db, organization_id, "embedding")
            use_vectors = index_identity(current) == index_identity(settings)
        except AppError:
            use_vectors = False
    column = vector_column(settings.embedding_dimensions)
    distance = column.cosine_distance(vector)
    vector_rows = (
        db.execute(
            select(Chunk, Document.title, distance.label("distance"))
            .join(Document, Document.id == Chunk.document_id)
            .where(
                Chunk.organization_id == organization_id,
                searchable_document(db, organization_id),
                Document.archived_at.is_(None),
                column.is_not(None),
                model_clause(settings),
            )
            .order_by(distance.asc(), *_TIE_ORDER)
            .limit(20)
        ).all()
        if use_vectors
        else []
    )
    tsquery = func.plainto_tsquery("english", query)
    rank = func.ts_rank_cd(Chunk.search_vector, tsquery)
    text_rows = _text_rows(db, organization_id, tsquery, rank)
    use_or = pipeline in {"hybrid", "hybrid_meta", "hybrid_rerank", "hybrid_full", "answerable"}
    partial_rows: Sequence[Any] = []
    strict_ids = {cast(Chunk, row[0]).id for row in text_rows} if use_or else set()
    if use_or:
        or_query = _or_tsquery(query)
        if or_query is not None:
            or_rank = func.ts_rank_cd(Chunk.search_vector, or_query)
            partial_rows = _text_rows(db, organization_id, or_query, or_rank)
    fused: dict[uuid.UUID, _Candidate] = {}
    if pipeline != "lexical":
        vector_limit = (
            settings.rag_vector_only_max_distance
            if pipeline == "dense"
            else settings.max_cosine_distance
        )
        _fuse_vector(fused, vector_rows, vector_limit)
    if pipeline != "dense":
        _fuse_text(fused, text_rows)
        _fuse_text(fused, partial_rows)
    _mark_shared_terms(fused, query)
    query_terms = _content_terms(query)
    if use_or:
        for candidate in fused.values():
            if candidate.chunk.id in strict_ids:
                candidate.lexical_strict = True
                candidate.lexical = True
    raw_ranked = sorted(
        fused.values(), key=lambda item: _hybrid_rank(item, query_terms), reverse=True
    )
    if pipeline == "answerable":
        pool = fused
        title_filtered = _filter_by_title(list(fused.values()), query_terms)
        if title_filtered and len({item.title for item in title_filtered}) == 1:
            sole_title = next(iter({item.title for item in title_filtered}))
            distinctive = {
                term for term in query_terms if len(term) >= 5 and term not in _GENERIC_TITLE_TERMS
            }
            title_terms = _content_terms(sole_title)
            if not (distinctive - title_terms):
                kept_ids = {item.chunk.id for item in title_filtered}
                pool = {key: value for key, value in fused.items() if key in kept_ids}
        evidence = _answerable(query, pool, query_terms, limit)
        if not evidence:
            fallback = _select_evidence(
                fused,
                "hybrid_full",
                query_terms,
                settings.rag_vector_only_max_distance,
            )
            if fallback:
                fallback_pool = {item.chunk.id: item for item in fallback}
                evidence = _answerable(query, fallback_pool, query_terms, limit)
        # A compound question can require documents excluded by the title filter.
        # Recheck each clause against the full pool using the same answerability gate.
        if pool is not fused and len(evidence) < limit:
            fragments = decompose_query(query)
            if len(fragments) > 1:
                seen = {item.chunk.id for item in evidence}
                for fragment in fragments:
                    for item in _answerable(fragment, fused, _content_terms(fragment), limit=1):
                        if item.chunk.id not in seen and len(evidence) < limit:
                            evidence.append(item)
                            seen.add(item.chunk.id)
    else:
        evidence = _select_evidence(
            fused, pipeline, query_terms, settings.rag_vector_only_max_distance
        )
    weak: list[_Candidate] = []
    if pipeline in _SUPPORT_CHECKED:
        evidence, weak = _split_by_support(db, organization_id, query, evidence)
        if include_weak and use_vectors and _is_semantic(embedder):
            weak += _semantic_candidates(
                vector_rows,
                {item.chunk.id for item in [*evidence, *weak]},
                settings.max_cosine_distance,
            )
            if settings.rag_semantic_promotion:
                evidence, weak = _assess_semantic(
                    query, evidence, weak, vector_rows, settings.rag_vector_only_max_distance
                )
    record_retrieval(
        query=query,
        pipeline=pipeline,
        raw_candidates=[
            {"chunk_id": str(item.chunk.id), "title": item.title} for item in raw_ranked[:20]
        ],
        selected_evidence=[
            {"chunk_id": str(item.chunk.id), "title": item.title} for item in evidence[:limit]
        ],
    )
    from app.domains.observability.tracing import record_operation

    record_operation(
        operation="retrieval",
        status="succeeded",
        organization_id=organization_id,
        detail={
            "count": len(evidence[:limit]),
            "sources": [
                {"document_id": str(item.chunk.document_id), "score": item.score}
                for item in evidence[:limit]
            ],
            "reason": None if evidence else "no_relevant_evidence",
            "pipeline": pipeline,
        },
    )
    records = [_record(item) for item in evidence[:limit]]
    if include_weak:
        room = max(0, min(WEAK_MAX_PASSAGES, limit - len(records)))
        records.extend(_record(item, "weak") for item in weak[:room])
    return records


# Pipelines whose evidence reaches an answer. They must also pass the support check.
_SUPPORT_CHECKED = {"answerable", "hybrid_full"}
# A library this small has no usable term statistics, so the check stays out of the way.
SUPPORT_MIN_CHUNKS = 12
# Share of the question's information-weighted terms a passage must account for.
# Chosen from a sweep over the 58 development and frozen cases (see the evaluation report);
# it is a lexical tuning value for that library, not a calibrated confidence.
SUPPORT_MIN_COVERAGE = 0.3
_SUPPORT_MAX_TERMS = 10
# Weak passages are context for a human, not evidence, so they are few.
WEAK_MAX_PASSAGES = 3
# Semantic candidates (Phase 3.2c). A close vector neighbour is a *candidate*: it is kept
# and ranked so it is not lost, but similarity never establishes that it answers the
# question, so it is returned as weak. Only real (non-double) embedding models are used,
# and only when the neighbour is near the best one (a relative margin, not a cosine mark).
SEMANTIC_CANDIDATES = 3
SEMANTIC_MARGIN = 0.12


def _is_semantic(embedder: EmbeddingClient) -> bool:
    """True for a real embedding model. Hash and deterministic doubles are lexical."""

    if not isinstance(embedder, OpenAICompatibleEmbeddingClient):
        return False
    return embedder.settings.embedding_provider in {"openai", "ollama"}


def _semantic_candidates(
    rows: Sequence[Any], known: set[uuid.UUID], max_distance: float
) -> list[_Candidate]:
    """Close vector neighbours not already returned, as unconfirmed (weak) candidates."""

    ordered = sorted(rows, key=lambda row: float(row[2]))
    if not ordered:
        return []
    best = float(ordered[0][2])
    found: list[_Candidate] = []
    for position, row in enumerate(ordered[:SEMANTIC_CANDIDATES], start=1):
        chunk, title, distance = cast(Chunk, row[0]), str(row[1]), float(row[2])
        if chunk.id in known or distance > max_distance or distance > best + SEMANTIC_MARGIN:
            continue
        found.append(
            _Candidate(
                chunk=chunk,
                title=title,
                score=1 / (60 + position),
                distance=distance,
                lexical=False,
            )
        )
    return found


_DURATION = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:business\s+)?(?:minutes?|hours?|days?|weeks?|months?|years?)\b", re.I
)
_AMOUNT = re.compile(r"(?:\b(?:USD|EUR|GBP)\s*\d|[$€£]\s*\d|\b\d+(?:\.\d+)?\s*(?:percent|%))", re.I)
_CODE = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b")
_ASK_DURATION = re.compile(
    r"\bhow\s+(?:long|quickly|soon|often|many\s+(?:days|hours|minutes|months|weeks|years))\b", re.I
)
_ASK_AMOUNT = re.compile(
    r"\b(?:how\s+much|rate|charge|fee|cost|price|deposit|amount|discount|surcharge)\b", re.I
)
_ASK_CODE = re.compile(r"\b(?:code|form|number|identifier)\b", re.I)


_ASKED_UNIT = re.compile(r"\b(?:per|how\s+many)\s+([a-z]{3,})", re.I)


def _unit_consistent(question: str, content: str) -> bool:
    """A named unit ("per litre", "how many days") must be the unit the passage uses."""

    lowered = content.lower()
    return all(
        found.group(1).lower().rstrip("s") in lowered for found in _ASKED_UNIT.finditer(question)
    )


def ask_value_present(question: str, content: str) -> bool:
    """Does the passage contain the *kind* of value the question asks for?

    This is a shape test only. A duration in the passage does not show that it is the
    duration that was asked about, so it can never support a claim by itself.
    """

    if not _unit_consistent(question, content):
        return False
    if _ASK_DURATION.search(question):
        return bool(_DURATION.search(content))
    if _ASK_AMOUNT.search(question):
        return bool(_AMOUNT.search(content))
    if _ASK_CODE.search(question):
        return bool(_CODE.search(content))
    return False


def _assess_semantic(
    query: str,
    evidence: list[_Candidate],
    weak: list[_Candidate],
    rows: Sequence[Any],
    max_distance: float,
) -> tuple[list[_Candidate], list[_Candidate]]:
    """EXPERIMENTAL (off by default): promote the nearest neighbour when it holds the asked value.

    Promotion needs the single nearest vector neighbour, within the vector-only distance,
    that contains the kind of value the question asks for. Similarity alone never promotes.
    """

    if not rows:
        return evidence, weak
    top = min(rows, key=lambda row: float(row[2]))
    chunk, distance = cast(Chunk, top[0]), float(top[2])
    if distance > max_distance or not ask_value_present(query, chunk.content):
        return evidence, weak
    match = next((item for item in weak if item.chunk.id == chunk.id), None)
    if match is None:
        return evidence, weak
    match.promoted = True
    return [*evidence, match], [item for item in weak if item is not match]


def term_document_frequencies(
    db: Session, organization_id: uuid.UUID, terms: Sequence[str]
) -> tuple[int, dict[str, int]]:
    """Chunk counts per term over the organization's searchable library, in one scan.

    Counting uses the same English text-search configuration as the index, so a term
    is "in" a chunk exactly when full-text search would find it there.
    """

    safe = [term for term in dict.fromkeys(terms) if re.fullmatch(r"[a-z0-9]+", term)]
    safe = safe[:_SUPPORT_MAX_TERMS]
    columns = [
        func.count()
        .filter(Chunk.search_vector.op("@@")(func.to_tsquery("english", term)))
        .label(f"t{index}")
        for index, term in enumerate(safe)
    ]
    row = db.execute(
        select(func.count().label("total"), *columns)
        .select_from(Chunk)
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Chunk.organization_id == organization_id,
            searchable_document(db, organization_id),
            Document.archived_at.is_(None),
        )
    ).one()
    return int(row.total), {term: int(row[index + 1]) for index, term in enumerate(safe)}


def support_coverage(passage_words: Sequence[str], weights: dict[str, float], same: Any) -> float:
    total = sum(weights.values())
    if total <= 0:
        return 1.0
    present = sum(
        weight
        for term, weight in weights.items()
        if any(same(term, word) for word in passage_words)
    )
    return present / total


def _split_by_support(
    db: Session, organization_id: uuid.UUID, query: str, evidence: list[_Candidate]
) -> tuple[list[_Candidate], list[_Candidate]]:
    """Split ranked evidence into (supported, weak) by the lexical support check.

    A passage that explains too little of what the question asks about is weak.

    Each question term is weighted by how rare it is in this library (inverse document
    frequency). A term that appears nowhere in the library counts as maximally rare,
    so "carbon emissions per pallet" cannot be answered by a passage that only shares
    the organization name and "pallet". This is a lexical check: it does not prove the
    passage entails an answer, and it cannot tell a paraphrase from a missing topic.
    """

    if not evidence:
        return evidence, []
    from app.domains.knowledge.evidence import _STOP, _TOKEN, _same_token

    terms = [
        word
        for word in dict.fromkeys(_TOKEN.findall(query.lower()))
        if len(word) >= 4 and word not in _STOP
    ]
    if len(terms) < 2:
        return evidence, []
    total, frequency = term_document_frequencies(db, organization_id, terms)
    if total < SUPPORT_MIN_CHUNKS or not frequency:
        return evidence, []
    weights = {term: math.log((total + 1) / (frequency[term] + 0.5)) for term in frequency}
    kept: list[_Candidate] = []
    weak: list[_Candidate] = []
    for item in evidence:
        words = _TOKEN.findall(f"{item.context} {item.chunk.content}".lower())
        if support_coverage(words, weights, _same_token) >= SUPPORT_MIN_COVERAGE:
            kept.append(item)
        else:
            weak.append(item)
    return kept, weak


def decompose_query(query_text: str) -> list[str]:
    """Split clear information requests, not fixed noun phrases.

    A shared subject is carried into dependent fragments so a field such as
    ``its active code`` does not lose the entity that anchors the lookup.
    """

    query = " ".join(query_text.split())
    if len(query) < 2:
        return []
    if re.search(
        r"\b(?:terms?\s+and\s+conditions?|terms?\s+and\s+service|salt\s+and\s+pepper|"
        r"research\s+and\s+development)\b",
        query,
        re.IGNORECASE,
    ):
        return [query]
    fragments = re.split(
        r"\s*[,;]\s*|\s+(?:and|also|as well as)\s+(?=(?:what|which|where|when|how|who|"
        r"whether|does|is|are|can|will|the|its|their|this|that)\b)",
        query,
        flags=re.IGNORECASE,
    )
    if len(fragments) == 1:
        parts = re.split(r"\s+and\s+", query, maxsplit=1, flags=re.IGNORECASE)
        field_hint = re.compile(
            r"\b(?:rate|fee|price|cost|amount|charge|code|identifier|reference|date|"
            r"deadline|address|location|capacity|quantity|number|hours?|schedule|status|"
            r"policy|condition|exception|insurance|email|website|temperature|salary|"
            r"telephone|phone|notice|cancellation|booking|window)\b",
            re.IGNORECASE,
        )
        if len(parts) == 2 and field_hint.search(parts[0]) and field_hint.search(parts[1]):
            fragments = parts
    cleaned = [fragment.strip(" ,;?") for fragment in fragments if len(fragment.strip()) >= 3]
    cleaned = [
        re.sub(r"^compare\s+", "", fragment, flags=re.IGNORECASE).strip(" ,;?")
        for fragment in cleaned
    ]
    cleaned = [fragment for fragment in cleaned if len(fragment) >= 3]
    if len(cleaned) <= 1 or len(cleaned) > 4:
        return [query]
    if not any(len(_content_terms(fragment)) >= 2 for fragment in cleaned):
        return [query]
    anchor = ""
    for anchor_match in re.finditer(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\b", query):
        if anchor_match.group(0).casefold() not in {
            "what",
            "which",
            "where",
            "when",
            "who",
            "how",
        }:
            anchor = anchor_match.group(0)
            break
    if not anchor:
        noun_match = re.search(
            r"\b(?:the|a|an|our|this|that)\s+([a-z][a-z0-9-]*(?:\s+[a-z][a-z0-9-]*){0,2})",
            cleaned[0],
            re.IGNORECASE,
        )
        anchor = noun_match.group(1) if noun_match else ""
    if anchor:
        cleaned = [
            fragment
            if anchor.casefold() in fragment.casefold()
            or re.match(r"[a-z]{4,}\s+window\b", fragment, re.I)
            or re.match(
                r"(?:what|which|where|when|how|who|whether|does|is|are|can|will)\b", fragment, re.I
            )
            else f"{anchor} {fragment}"
            for fragment in cleaned
        ]
    return list(dict.fromkeys(cleaned))


def search_chunks_multi(
    db: Session,
    organization_id: uuid.UUID,
    query_text: str,
    embedder: EmbeddingClient,
    *,
    limit: int = 5,
    pipeline: PipelineName | None = None,
    include_weak: bool = False,
) -> list[RetrievedChunk]:
    """Retrieve compound questions independently, then fuse by rank and coverage.

    Each fragment is tenant-scoped by the existing single-query path. Duplicate
    chunks are merged, while coverage across independent fragments gets a small
    deterministic bonus. No model-generated query expansion is used.
    """

    selected_pipeline = pipeline or cast(PipelineName, PRODUCTION_PIPELINE)
    fragments = decompose_query(query_text)
    if len(fragments) <= 1:
        return search_chunks(
            db,
            organization_id,
            query_text,
            embedder,
            limit=limit,
            pipeline=selected_pipeline,
            include_weak=include_weak,
        )
    fused: dict[uuid.UUID, tuple[RetrievedChunk, float, int]] = {}
    for fragment in fragments:
        rows = search_chunks(
            db,
            organization_id,
            fragment,
            embedder,
            limit=max(limit, 5),
            pipeline=selected_pipeline,
            include_weak=include_weak,
        )
        for rank, row in enumerate(rows, start=1):
            prior = fused.get(row.chunk_id)
            contribution = 1.0 / (60 + rank)
            if prior is None:
                fused[row.chunk_id] = (row, contribution, 1)
            else:
                best = prior[0] if prior[0].support == "supported" else row
                fused[row.chunk_id] = (best, prior[1] + contribution, prior[2] + 1)
    # The sort is stable: full ties keep the order in which the questions found them.
    ranked = sorted(
        fused.values(),
        key=lambda item: (item[1] + 0.05 * item[2], item[0].confidence),
        reverse=True,
    )
    # A weak passage never outranks or displaces a supported one.
    ordered = [item for item in ranked if item[0].support == "supported"] + [
        item for item in ranked if item[0].support == "weak"
    ]
    return [row for row, _, _ in ordered[:limit]]


_CONTENT_TERMS = re.compile(r"[a-z0-9]+")
_SHARED_TERM_STOP_WORDS = {
    "what",
    "when",
    "where",
    "which",
    "about",
    "with",
    "from",
    "that",
    "this",
    "have",
    "does",
    "your",
    "their",
    "into",
    "only",
}


def _answerable(
    query: str,
    fused: dict[uuid.UUID, _Candidate],
    query_terms: set[str],
    limit: int,
) -> list[_Candidate]:
    from app.domains.knowledge.evidence import PassageView, select_answerable

    ranked = sorted(fused.values(), key=lambda item: _hybrid_rank(item, query_terms), reverse=True)
    views = [
        PassageView(str(item.chunk.id), item.context, item.chunk.content, item.score)
        for item in ranked
    ]
    by_key = {str(item.chunk.id): item for item in ranked}
    chosen = select_answerable(query, views, limit=limit)
    return [by_key[item.key] for item in chosen if item.key in by_key]


def _select_evidence(
    fused: dict[uuid.UUID, _Candidate],
    pipeline: PipelineName,
    query_terms: set[str],
    vector_threshold: float,
) -> list[_Candidate]:
    if pipeline == "dense":
        ranked = sorted(
            fused.values(), key=lambda item: item.distance if item.distance is not None else 2
        )
        return [
            item
            for item in ranked
            if item.distance is not None and item.distance <= vector_threshold
        ]
    if pipeline in {"hybrid_rerank", "hybrid_full"}:
        ranked = sorted(
            fused.values(), key=lambda item: _hybrid_rank(item, query_terms), reverse=True
        )
    else:
        ranked = sorted(fused.values(), key=lambda item: item.score, reverse=True)
    if pipeline == "lexical":
        evidence = [item for item in ranked if item.lexical]
    elif pipeline in {"hybrid", "hybrid_meta", "hybrid_rerank", "hybrid_full"}:
        evidence = [
            item for item in ranked if _is_hybrid_evidence(item, len(query_terms), vector_threshold)
        ]
    else:
        evidence = [item for item in ranked if _is_evidence(item, vector_threshold)]
    if pipeline in {"hybrid_meta", "hybrid_full"}:
        evidence = _filter_by_title(evidence, query_terms)
    if pipeline == "hybrid_full":
        evidence = _drop_near_duplicates(evidence)
    return evidence


def _mark_shared_terms(fused: dict[uuid.UUID, _Candidate], query: str) -> None:
    """A full-text query requires every word. One shared content word is still evidence.

    "What cold storage services does Harbor offer?" does not match a passage that
    lacks "services" and "offer", even though cold storage is the subject.
    """

    query_terms = _content_terms(query)
    if not query_terms:
        return
    for candidate in fused.values():
        candidate.shared_terms = len(
            query_terms
            & _content_terms(f"{candidate.chunk.section_path or ''} {candidate.chunk.content}")
        )


def _content_terms(text: str) -> set[str]:
    return {
        word
        for word in _CONTENT_TERMS.findall(text.lower())
        if len(word) >= 4 and word not in _SHARED_TERM_STOP_WORDS
    }


def _text_rows(db: Session, organization_id: uuid.UUID, tsquery: Any, rank: Any) -> Sequence[Any]:
    return db.execute(
        select(Chunk, Document.title, rank.label("rank"))
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Chunk.organization_id == organization_id,
            searchable_document(db, organization_id),
            Document.archived_at.is_(None),
            Chunk.search_vector.op("@@")(tsquery),
        )
        .order_by(rank.desc(), *_TIE_ORDER)
        .limit(20)
    ).all()


def _or_tsquery(query: str) -> Any | None:
    """Match a passage that shares a content word, not every word in the question."""

    terms = sorted(_content_terms(query))
    if len(terms) < 2 or any(not re.fullmatch(r"[a-z0-9]+", term) for term in terms):
        return None
    return func.to_tsquery("english", " | ".join(terms))


def _hybrid_rank(candidate: _Candidate, query_terms: set[str]) -> float:
    count = len(query_terms) or 1
    overlap = candidate.shared_terms / count
    similarity = 0.0 if candidate.distance is None else max(0.0, 1.0 - candidate.distance)
    title_overlap = len(query_terms & _content_terms(candidate.context)) / count
    strict_bonus = 0.25 if candidate.lexical_strict else 0.0
    return candidate.score * 50 + overlap + 0.35 * similarity + 0.2 * title_overlap + strict_bonus


def _is_hybrid_evidence(
    candidate: _Candidate, query_term_count: int, vector_threshold: float
) -> bool:
    """A one-word overlap is evidence when it was already a vector neighbor.

    A partial full-text hit with no nearby vector needs two shared words, or
    half of the question's content words. That keeps "storage" searchable and
    keeps one incidental word from answering a different question.
    """

    partial_only = candidate.lexical and not candidate.lexical_strict and candidate.distance is None
    if partial_only:
        if query_term_count <= 1:
            return candidate.shared_terms > 0
        if query_term_count == 0:
            return False
        return candidate.shared_terms >= 2 or candidate.shared_terms / query_term_count >= 0.5
    return _is_evidence(candidate, vector_threshold)


_GENERIC_TITLE_TERMS = {
    "brochure",
    "card",
    "code",
    "company",
    "customer",
    "document",
    "documents",
    "notice",
    "policy",
    "public",
    "rate",
    "rates",
    "service",
    "services",
    "storage",
    "warehouse",
    "warehousing",
    "yard",
}


def _filter_by_title(evidence: list[_Candidate], query_terms: set[str]) -> list[_Candidate]:
    """Keep one document when the question names its title and no other title."""

    distinctive = {
        term for term in query_terms if len(term) >= 5 and term not in _GENERIC_TITLE_TERMS
    }
    if not distinctive:
        return evidence
    matched: set[str] = set()
    for item in evidence:
        if distinctive & _content_terms(item.title):
            matched.add(item.title)
    if len(matched) != 1:
        return evidence
    title = next(iter(matched))
    filtered = [item for item in evidence if item.title == title]
    return filtered or evidence


def _drop_near_duplicates(evidence: list[_Candidate]) -> list[_Candidate]:
    kept: list[_Candidate] = []
    kept_terms: list[set[str]] = []
    for item in evidence:
        terms = _content_terms(item.chunk.content)
        duplicate = False
        for prior, prior_terms in zip(kept, kept_terms, strict=True):
            if prior.chunk.document_id != item.chunk.document_id:
                continue
            union = terms | prior_terms
            if union and len(terms & prior_terms) / len(union) >= 0.85:
                duplicate = True
                break
        if not duplicate:
            kept.append(item)
            kept_terms.append(terms)
    return kept


def _is_evidence(candidate: _Candidate, vector_threshold: float = VECTOR_ONLY_MAX_DISTANCE) -> bool:
    """A neighbor is not evidence unless the words overlap or the vectors are close.

    Rank position alone is not enough. The nearest passage in a small index can
    still be about a different subject.
    """

    if candidate.lexical or candidate.shared_terms:
        return True
    return candidate.distance is not None and candidate.distance <= vector_threshold


def _fuse_vector(
    fused: dict[uuid.UUID, _Candidate], rows: Sequence[Any], max_distance: float
) -> None:
    for position, row in enumerate(rows, start=1):
        chunk = cast(Chunk, row[0])
        if float(row[2]) > max_distance:
            continue
        _add(fused, chunk, str(row[1]), 1 / (60 + position), distance=float(row[2]), lexical=False)


def _fuse_text(fused: dict[uuid.UUID, _Candidate], rows: Sequence[Any]) -> None:
    for position, row in enumerate(rows, start=1):
        chunk = cast(Chunk, row[0])
        _add(fused, chunk, str(row[1]), 1 / (60 + position), distance=None, lexical=True)


def _add(
    fused: dict[uuid.UUID, _Candidate],
    chunk: Chunk,
    title: str,
    score: float,
    *,
    distance: float | None,
    lexical: bool,
) -> None:
    current = fused.get(chunk.id)
    if current is None:
        fused[chunk.id] = _Candidate(
            chunk=chunk,
            title=title,
            score=score,
            distance=distance,
            lexical=lexical,
        )
        return
    current.score += score
    current.lexical = current.lexical or lexical
    if distance is not None:
        current.distance = distance


def _record(
    candidate: _Candidate, support: Literal["supported", "weak"] = "supported"
) -> RetrievedChunk:
    chunk = candidate.chunk
    similarity = 1.0 - candidate.distance if candidate.distance is not None else 0.0
    lexical_confidence = 0.85 if candidate.lexical else 0.6 if candidate.shared_terms >= 2 else 0.0
    return RetrievedChunk(
        chunk_id=chunk.id,
        document_id=chunk.document_id,
        document_title=candidate.title,
        chunk_index=chunk.chunk_index,
        page_number=chunk.page_number,
        content=chunk.content,
        score=candidate.score,
        confidence=max(0.0, min(1.0, max(similarity, lexical_confidence))),
        section_path=candidate.chunk.section_path,
        source_locator=candidate.chunk.source_locator,
        support=support,
        basis="semantic" if candidate.promoted else "lexical",
    )
