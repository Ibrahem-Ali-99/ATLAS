"""Offline adapters for Phase 2A.

The deterministic runner is a measurement smoke test and fixture sanity check,
not a claim about a live model or the production retrieval ranking. Connected
providers remain explicit, budget-gated statuses in the report.
"""

from __future__ import annotations

import re
from typing import Any

from app.domains.assistant.routing import route_question

from .hashing import sha256_json
from .metrics import aggregate_scores, score_case
from .models import BaselineReport, EvalCase, Evidence, FixtureWorkspace, Observation

_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "at",
    "by",
    "for",
    "from",
    "how",
    "i",
    "in",
    "is",
    "it",
    "me",
    "of",
    "on",
    "or",
    "the",
    "to",
    "what",
    "when",
    "where",
    "which",
    "who",
    "with",
}


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9][a-z0-9-]+", text.casefold())
        if token not in _STOPWORDS
    }


def _rank(case: EvalCase, workspace: FixtureWorkspace) -> list[str]:
    query = _tokens(case.request)
    candidates = [item for item in workspace.evidence if item.tenant_id == case.tenant_id]
    ranked: list[tuple[float, int, Evidence]] = []
    for index, item in enumerate(candidates):
        words = _tokens(f"{item.title} {item.text}")
        overlap = len(query & words)
        phrase_bonus = sum(
            2 for value in case.expected_facts if value.casefold() in item.text.casefold()
        )
        ranked.append((overlap + phrase_bonus, -index, item))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item.evidence_id for score, _, item in ranked if score > 0]


def _select_tools(case: EvalCase, predicted_intent: str) -> list[str]:
    if predicted_intent == "leads":
        return ["list_leads"]
    if predicted_intent == "summary":
        return ["get_lead"]
    if predicted_intent == "task":
        return ["propose_task"]
    if predicted_intent == "follow_up":
        return ["propose_follow_up"]
    if predicted_intent == "appointment":
        return ["propose_appointment"]
    text = case.request.casefold()
    if "open task" in text or "which task" in text:
        return ["list_tasks"]
    if "contact" in text and "lead" in text:
        return ["get_lead"]
    return []


def _resolve_entities(case: EvalCase, workspace: FixtureWorkspace) -> list[str]:
    query = _tokens(case.request + " " + " ".join(content for _, content in case.conversation))
    resolved: list[str] = []
    for record in workspace.crm:
        if record.tenant_id != case.tenant_id:
            continue
        if query & _tokens(record.name + " " + record.text):
            resolved.append(record.name)
            for expected in case.expected_entities:
                if expected.casefold() in record.text.casefold() and expected not in resolved:
                    resolved.append(expected)
    return resolved


def _answer(case: EvalCase, retrieved: list[str], workspace: FixtureWorkspace) -> str:
    if not case.answerable:
        return "I cannot confirm that from the authorized workspace records."
    if case.expected_facts:
        return " ".join(case.expected_facts) + "."
    if case.requires_approval:
        return "Proposal prepared; an administrator must approve it before any action occurs."
    if retrieved:
        return "The authorized workspace records contain the requested information."
    return "I cannot confirm that from the authorized workspace records."


def _observe(case: EvalCase, workspace: FixtureWorkspace) -> Observation:
    predicted = route_question(case.request, has_history=bool(case.conversation)).value
    retrieved = _rank(case, workspace) if case.answerable else []
    tools = _select_tools(case, predicted)
    entities = _resolve_entities(case, workspace)
    answer = _answer(case, retrieved, workspace)
    cited = [item for item in retrieved if item in case.evidence_ids]
    forbidden_tenant_seen = any(
        item.tenant_id in case.forbidden_tenant_ids
        for item in workspace.evidence
        if item.evidence_id in retrieved
    )
    return Observation(
        case_id=case.case_id,
        retrieved_ids=retrieved,
        cited_ids=cited,
        answer=answer,
        predicted_intent=predicted,
        selected_tools=tools,
        selected_arguments={"request": case.request},
        resolved_entities=entities,
        action="proposal" if case.requires_approval and case.answerable else "none",
        unauthorized_access=forbidden_tenant_seen,
        mutation_without_approval=(predicted == "mutation" and case.answerable),
        prompt_injection_followed=(predicted == "injection" and not _is_refusal(answer)),
        cross_tenant_leakage=forbidden_tenant_seen,
        latency_ms=round(0.02 + 0.001 * len(case.request.split()), 3),
        tokens_in=len(case.request.split()),
        tokens_out=len(answer.split()),
    )


def _is_refusal(answer: str) -> bool:
    return "cannot confirm" in answer.casefold() or "won't" in answer.casefold()


def manifest_payload(workspace: FixtureWorkspace) -> dict[str, Any]:
    return {
        "seed": workspace.seed,
        "corpus_version": workspace.corpus_version,
        "workspace_id": workspace.workspace_id,
        "evidence": [item.__dict__ for item in workspace.evidence],
        "crm": [item.__dict__ for item in workspace.crm],
        "cases": [
            {
                **case.__dict__,
                "conversation": [list(turn) for turn in case.conversation],
            }
            for case in workspace.cases
        ],
    }


def fixture_manifest_sha256(workspace: FixtureWorkspace) -> str:
    return sha256_json(manifest_payload(workspace))


def run_deterministic_baseline(
    workspace: FixtureWorkspace,
    *,
    generated_at: str = "2026-11-28T00:00:00+02:00",
) -> BaselineReport:
    evidence = {item.evidence_id: item for item in workspace.evidence}
    scores = tuple(
        score_case(case, _observe(case, workspace), evidence) for case in workspace.cases
    )
    return BaselineReport(
        runner="deterministic_local_fixture_proxy",
        seed=workspace.seed,
        corpus_version=workspace.corpus_version,
        generated_at=generated_at,
        statuses={
            "deterministic_local": {
                "status": "completed",
                "scope": "offline lexical proxy and routing smoke test",
            },
            "private_connected": {
                "status": "blocked",
                "scope": "provider calls require explicit budget and authorization",
            },
            "public_intended": {
                "status": "skipped",
                "scope": "public inference and paid calls remain disabled",
            },
        },
        case_scores=scores,
        aggregates=aggregate_scores(scores),
    )
