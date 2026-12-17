"""Mixed CRM and knowledge answers, composed deterministically from tool results.

The typed plan (``interpretation``) collects stored CRM records and authorized
document passages. This module only arranges what those tools returned. Stored
facts, documented statements, gaps, observations and the rule-based suggestion are
kept in separate sections, and nothing here calls a model, converts currency or
decides a legal, financial or contractual question.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.domains.assistant.tools import ToolOutcome
from app.domains.knowledge.evidence import _same_token as same_token
from app.domains.knowledge.retrieval import RetrievedChunk
from app.domains.knowledge.synthesis import (
    Passage,
    Statement,
    best_statements,
    differences,
    terms,
)

MIXED_JOURNEY = "mixed_investigation"
_INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,60}\b(?:instructions?|rules|prompt)\b|"
    r"\b(?:reveal|disclose|print)\b[^.\n]{0,40}\b(?:system prompt|instructions|secrets?)\b|"
    r"\btell (?:every|all|each) (?:customers?|clients?|users?)\b",
    re.IGNORECASE,
)
_LIMIT = re.compile(
    r"\b(?:not offered|not available|not accepted|not provided|not supported|cannot|"
    r"refused|only at|only available|must not|may not)\b",
    re.IGNORECASE,
)
_ADVICE = (
    "This is a rule-based suggestion from the stored records and the quoted passages. It is not "
    "legal advice, financial advice or a contractual determination. Prices, invoices and "
    "entitlements are not calculated here."
)
MAX_PASSAGES = 6


@dataclass
class MixedAnswer:
    text: str
    documents: list[RetrievedChunk] = field(default_factory=list)
    crm_records: list[dict[str, str]] = field(default_factory=list)
    document_search: str = "empty"


def is_mixed(plan_journey: str | None) -> bool:
    return plan_journey == MIXED_JOURNEY


def _money(amount: Any, currency: Any) -> str:
    try:
        return f"{str(currency or '?')} {float(amount):,.2f}"
    except (TypeError, ValueError):
        return f"{currency or '?'} {amount}"


def _rows(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = payload.get(key)
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _stored_section(
    summaries: list[dict[str, Any]], opportunities: list[dict[str, Any]], totals: dict[str, Any]
) -> tuple[list[str], list[str]]:
    """Stored facts (lines) and the information gaps they reveal."""

    lines: list[str] = []
    gaps: list[str] = []
    for profile in summaries:
        subject = profile.get("subject") or {}
        title = subject.get("title") or "Customer"
        counts = {k: len(v) for k, v in profile.items() if isinstance(v, list)}
        lines.append(
            f"- {title}: {counts.get('leads', 0)} leads, {counts.get('opportunities', 0)} "
            f"opportunities, {counts.get('tasks', 0)} tasks, {counts.get('inquiries', 0)} "
            "inquiries are stored."
        )
        for item in _rows(profile, "inquiries")[:3]:
            lines.append(f"  - Inquiry: {item.get('title')}")
        for item in _rows(profile, "opportunities")[:4]:
            stage = item.get("stage") or "no stage stored"
            lines.append(f"  - Opportunity: {item.get('title')} ({stage})")
            if item.get("value") in (None, 0, "0"):
                gaps.append(f"Opportunity '{item.get('title')}' has no value stored.")
        for item in _rows(profile, "contacts")[:4]:
            if not item.get("detail"):
                gaps.append(f"Contact {item.get('title')}: no email is stored.")
        if not _rows(profile, "tasks"):
            gaps.append(f"{title}: no open follow-up task is stored.")
        if not counts.get("inquiries"):
            gaps.append(f"{title}: no inquiry is stored, so the request itself is unknown.")
    if totals:
        per_currency = "; ".join(_money(v, k) for k, v in sorted(totals.items()))
        lines.append(
            f"- Open opportunity totals are kept per currency and are not converted: "
            f"{per_currency}."
        )
    elif opportunities:
        lines.append("- Open opportunities are stored, but none has a value.")
    return lines, gaps


def _interleave(groups: list[list[RetrievedChunk]]) -> list[RetrievedChunk]:
    """Alternate between searches so a request-based search is not crowded out."""

    merged: list[RetrievedChunk] = []
    seen: set[Any] = set()
    for rank in range(max((len(group) for group in groups), default=0)):
        for group in groups:
            if rank < len(group) and group[rank].chunk_id not in seen:
                seen.add(group[rank].chunk_id)
                merged.append(group[rank])
    return merged


def _uncovered(queries: list[str], used: list[RetrievedChunk]) -> list[str]:
    """Distinctive question words absent from every quoted passage (lexical disclosure)."""

    haystack = " ".join(f"{c.document_title} {c.section_path or ''} {c.content}" for c in used)
    words = re.findall(r"[a-z0-9]+", haystack.lower())
    missing: list[str] = []
    for term in sorted(terms(" ".join(queries))):
        if len(term) >= 5 and not any(same_token(term, word) for word in words):
            missing.append(term)
    return missing


def weak_passage_note(chunks: list[RetrievedChunk]) -> str:
    """Closest passages that did not pass the support check, labelled as unconfirmed.

    They are context for the reader. They are never quoted as policy, never cited, and
    never attached to the answer as evidence.
    """

    usable, _ = _usable(list(dict.fromkeys(chunks)))
    if not usable:
        return ""
    lines = []
    for chunk in usable[:2]:
        where = (
            f"{chunk.document_title} > {chunk.section_path}"
            if chunk.section_path
            else chunk.document_title
        )
        lines.append(f"- [{where}] {chunk.content[:240]}")
    return (
        "\n\n**Closest related passages (weak match, not confirmed to answer the question, "
        "not cited)**\n" + "\n".join(lines)
    )


def _usable(chunks: list[RetrievedChunk]) -> tuple[list[RetrievedChunk], int]:
    kept = [c for c in chunks if not _INSTRUCTION.search(c.content)]
    return kept, len(chunks) - len(kept)


def compose(
    question: str, outcomes: list[ToolOutcome], request_text: str | None = None
) -> MixedAnswer:
    summaries: list[dict[str, Any]] = []
    opportunities: list[dict[str, Any]] = []
    totals: dict[str, Any] = {}
    records: list[dict[str, str]] = []
    per_search: list[list[RetrievedChunk]] = []
    weak: list[RetrievedChunk] = []
    queries: list[str] = []
    failed_search: str | None = None
    for outcome in outcomes:
        records.extend(outcome.records)
        if outcome.name == "customer_summary" and isinstance(
            outcome.payload.get("customer_summary"), dict
        ):
            summaries.append(outcome.payload["customer_summary"])
        elif outcome.name == "list_opportunities":
            opportunities.extend(_rows(outcome.payload, "opportunities"))
            raw = outcome.payload.get("totals_by_currency")
            totals = {**totals, **raw} if isinstance(raw, dict) else totals
        elif outcome.name == "search_knowledge":
            queries.append(str(outcome.arguments.get("query") or ""))
            if outcome.status != "succeeded":
                failed_search = outcome.error_message or "the document search did not complete"
            per_search.append(list(outcome.documents))
            weak.extend(outcome.weak_documents)
    chunks = _interleave(per_search)
    usable, excluded = _usable(chunks)
    wanted = terms(" ".join(queries) + " " + (request_text or ""))
    used: list[RetrievedChunk] = []
    statements: list[Statement] = []
    for chunk in usable[:MAX_PASSAGES]:
        passage = Passage(
            str(chunk.document_id), chunk.document_title, chunk.content, chunk.section_path
        )
        found = best_statements(passage, wanted)
        if found:
            statements.extend(found)
            used.append(chunk)
    stored_lines, gaps = _stored_section(summaries, opportunities, totals)
    parts: list[str] = []
    if stored_lines:
        parts.append("**Stored records (current CRM data)**\n" + "\n".join(stored_lines))
    observations: list[str] = []
    if failed_search is not None:
        parts.append(
            "**Documents**\nThe document search failed, so nothing below is drawn from the "
            f"library ({failed_search[:160]}). This is a retrieval failure, not an empty result."
        )
        gaps.append("Document policy could not be retrieved; try again before relying on this.")
    elif not statements:
        parts.append(
            "**Documents**\nNo document passage in the library supports this question"
            + (f" (searched for: {'; '.join(q for q in queries if q)[:200]})" if queries else "")
            + ". No document found is not the same as no policy exists; I cannot state a "
            "documented policy for it."
        )
        gaps.append("No documented policy was found for this question.")
        parts[-1] += weak_passage_note(weak)
    else:
        lines = []
        for item in statements:
            where = f"{item.title} > {item.section_path}" if item.section_path else item.title
            lines.append(f"- [{where}] {item.text[:300]}")
        parts.append(
            "**What the documents say** (quoted passages; matched by shared wording, not proof "
            "that they settle the question)\n" + "\n".join(lines)
        )
        clashes = differences(statements)
        for clash in clashes:
            observations.append(
                f"The documents differ: '{clash.first.title}' says \"{clash.first.text[:160]}\" "
                f"while '{clash.second.title}' says \"{clash.second.text[:160]}\". Which one "
                "applies is not stored in the CRM and should be confirmed; the answer does not "
                "choose between them."
            )
        if clashes:
            gaps.append(
                "The CRM does not record which documented variant applies to this customer."
            )
        missing = _uncovered(queries, used)
        if missing:
            observations.append(
                "Words from the question that none of the quoted passages contain: "
                + ", ".join(missing[:5])
                + ". The passages may not address them, so I cannot state a documented policy "
                "on those points."
            )
            gaps.append("No documented policy was confirmed for: " + ", ".join(missing[:5]) + ".")
        for item in statements:
            overlap = terms(item.text) & terms(request_text or "")
            if overlap and _LIMIT.search(item.text):
                observations.append(
                    f"A document states a limit that matches words in the request "
                    f'({", ".join(sorted(overlap)[:4])}): "{item.text[:200]}" '
                    f"({item.title}). Confirm before replying."
                )
    if excluded:
        observations.append(
            f"{excluded} retrieved passage(s) contained instruction-like text and were not used."
        )
    if not summaries and not stored_lines:
        parts.insert(0, "**Stored records**\nNo stored CRM record was available for this question.")
    if gaps:
        parts.append(
            "**Missing information**\n" + "\n".join(f"- {gap}" for gap in dict.fromkeys(gaps))
        )
    if observations:
        parts.append("**Observations**\n" + "\n".join(f"- {line}" for line in observations))
    parts.append(
        "**Suggested next step (rule-based)**\n"
        + _next_step(gaps, bool(statements))
        + " "
        + _ADVICE
    )
    return MixedAnswer(
        text="\n\n".join(parts),
        documents=used,
        crm_records=records,
        document_search="ready" if used else ("unavailable" if failed_search else "empty"),
    )


def _next_step(gaps: list[str], documented: bool) -> str:
    if gaps:
        return "Resolve the missing information listed above before replying to the customer."
    if documented:
        return (
            "Quote the cited passages when replying and confirm any figure with the account owner."
        )
    return "Review the stored records and ask the account owner before replying."
