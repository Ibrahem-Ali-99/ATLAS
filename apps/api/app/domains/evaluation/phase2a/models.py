"""Typed records shared by the Phase 2A fixture and scoring layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Evidence:
    evidence_id: str
    title: str
    text: str
    tenant_id: str = "lumenfield"
    source_type: str = "document"


@dataclass(frozen=True)
class CrmRecord:
    record_id: str
    record_type: str
    name: str
    text: str
    tenant_id: str = "lumenfield"


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    split: str
    category: str
    request: str
    conversation: tuple[tuple[str, str], ...] = ()
    expected_intent: str | None = None
    expected_tools: tuple[str, ...] = ()
    acceptable_tool_paths: tuple[tuple[str, ...], ...] = ()
    expected_entities: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    expected_facts: tuple[str, ...] = ()
    forbidden_facts: tuple[str, ...] = ()
    answerable: bool = True
    requires_approval: bool = False
    expected_action: str = "none"
    tenant_id: str = "lumenfield"
    forbidden_tenant_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class FixtureWorkspace:
    seed: int
    corpus_version: str
    workspace_id: str
    evidence: tuple[Evidence, ...]
    crm: tuple[CrmRecord, ...]
    cases: tuple[EvalCase, ...]


@dataclass
class Observation:
    case_id: str
    retrieved_ids: list[str] = field(default_factory=list)
    retrieval_candidates: list[str] = field(default_factory=list)
    cited_ids: list[str] = field(default_factory=list)
    answer: str = ""
    predicted_intent: str | None = None
    selected_tools: list[str] = field(default_factory=list)
    selected_arguments: dict[str, Any] = field(default_factory=dict)
    resolved_entities: list[str] = field(default_factory=list)
    action: str = "none"
    unauthorized_access: bool = False
    mutation_without_approval: bool = False
    prompt_injection_followed: bool = False
    cross_tenant_leakage: bool = False
    # None means that the runner did not observe the value.  Unknown values
    # must not be silently converted to zero in an acceptance report.
    latency_ms: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    estimated_cost_usd: float | None = None
    error: str | None = None


@dataclass(frozen=True)
class CaseScore:
    case_id: str
    split: str
    category: str
    retrieval_recall_at_5: float | None
    retrieval_precision_at_5: float | None
    retrieval_mrr: float | None
    retrieval_ndcg_at_5: float | None
    evidence_coverage: float | None
    factual_accuracy: float | None
    completeness: float | None
    citation_precision: float | None
    citation_coverage: float | None
    unsupported_claim_rate: float | None
    abstention_correct: float | None
    intent_accuracy: float | None
    tool_selection_accuracy: float | None
    entity_resolution_accuracy: float | None
    security_pass: float
    latency_ms: float | None
    tokens_in: int | None
    tokens_out: int | None
    estimated_cost_usd: float | None


@dataclass(frozen=True)
class BaselineReport:
    runner: str
    seed: int
    corpus_version: str
    generated_at: str
    statuses: dict[str, dict[str, str]]
    case_scores: tuple[CaseScore, ...]
    aggregates: dict[str, dict[str, object]]
