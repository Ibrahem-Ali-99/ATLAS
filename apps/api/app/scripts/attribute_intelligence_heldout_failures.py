"""Attribute earliest causal failure component for pass-4 held-out cases.

Offline analysis of results-pass4.jsonl + corpus expectations. Writes
``FAILURE-ATTRIBUTION.md`` and ``failure-attribution.json``.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from app.domains.evaluation.fact_match import statement_covers
from app.domains.evaluation.intelligence_heldout import cases_for_split
from app.domains.evaluation.phase2a.models import EvalCase
from app.scripts.review_client import _REPO_ROOT

PASS4_JSONL = _REPO_ROOT / "var" / "review" / "eval-intelligence-heldout" / "results-pass4.jsonl"
OUT_DIR = _REPO_ROOT / "var" / "review" / "eval-intelligence-diagnosis"

# Ordered earliest → latest causal chain.
COMPONENTS = (
    "provider_failure",
    "application_error",
    "evaluation_defect",
    "context_resolution",
    "intent_classification",
    "entity_resolution",
    "tool_selection",
    "tool_argument_construction",
    "retrieval",
    "evidence_ranking",
    "answerability_assessment",
    "evidence_aggregation",
    "model_synthesis",
    "grounding_verification",
    "citation_generation",
    "persistence",
)


def _cases() -> dict[str, EvalCase]:
    return {case.case_id: case for case in cases_for_split("heldout")}


def _failed_mandate(row: dict[str, Any], case: EvalCase) -> bool:
    if row.get("status") != "ok":
        return True
    scores = row.get("scores") or {}
    if scores.get("factual_accuracy") is not None and float(scores["factual_accuracy"]) < 1.0:
        return True
    if scores.get("abstention_correct") is not None and float(scores["abstention_correct"]) < 1.0:
        return True
    if (
        scores.get("tool_selection_accuracy") is not None
        and float(scores["tool_selection_accuracy"]) < 1.0
    ):
        return True
    if scores.get("intent_accuracy") is not None and float(scores["intent_accuracy"]) < 1.0:
        return True
    if case.category == "conversational_followups":
        factual = scores.get("factual_accuracy")
        intent = scores.get("intent_accuracy")
        if not (factual == 1.0 or (factual is None and intent == 1.0)):
            return True
    return False


def _attribute(row: dict[str, Any], case: EvalCase) -> dict[str, Any]:
    secondary: list[str] = []
    status = str(row.get("status") or "")
    if status == "provider_interrupted":
        return {
            "case_id": case.case_id,
            "category": case.category,
            "primary": "provider_failure",
            "secondary": secondary,
            "rationale": "provider_interrupted",
        }
    if status == "application_error":
        return {
            "case_id": case.case_id,
            "category": case.category,
            "primary": "application_error",
            "secondary": secondary,
            "rationale": str(row.get("error") or "http_error"),
        }

    answer = str(row.get("answer") or "")
    scores = row.get("scores") or {}
    observed_tools = list(row.get("observed_tools") or [])
    expected_tools = list(case.expected_tools)
    predicted = row.get("predicted_intent")
    expected_intent = case.expected_intent
    cited = list(row.get("cited_ids") or [])
    relevant = list(case.evidence_ids)

    # Evaluation defect: CRM/tool expected but empty observation while answer
    # contains entity names — catalog/short-circuit not emitting steps.
    if expected_tools and not observed_tools:
        entity_hit = any(
            entity.casefold() in answer.casefold() for entity in case.expected_entities
        )
        crmish = case.category in {
            "crm_retrieval_entity_resolution",
            "multi_tool_business_reasoning",
            "operational_proposals",
        }
        if crmish and (entity_hit or "company" in answer.casefold() or "lead" in answer.casefold()):
            return {
                "case_id": case.case_id,
                "category": case.category,
                "primary": "evaluation_defect",
                "secondary": ["tool_selection"],
                "rationale": "expected tools unobserved despite CRM-like answer content",
            }

    # Context resolution for follow-ups with history.
    if case.conversation and case.category == "conversational_followups":
        if scores.get("factual_accuracy") is not None and float(scores["factual_accuracy"]) < 1.0:
            # If intent wrong first, that is earlier.
            if expected_intent and predicted != expected_intent:
                return {
                    "case_id": case.case_id,
                    "category": case.category,
                    "primary": "intent_classification",
                    "secondary": ["context_resolution"],
                    "rationale": f"intent {predicted!r} != {expected_intent!r} on follow-up",
                }
            return {
                "case_id": case.case_id,
                "category": case.category,
                "primary": "context_resolution",
                "secondary": ["retrieval", "model_synthesis"],
                "rationale": "follow-up factual miss with history present",
            }

    if expected_intent and predicted != expected_intent and scores.get("intent_accuracy") == 0.0:
        return {
            "case_id": case.case_id,
            "category": case.category,
            "primary": "intent_classification",
            "secondary": secondary,
            "rationale": f"intent {predicted!r} != {expected_intent!r}",
        }

    if case.expected_entities and scores.get("entity_resolution_accuracy") is not None:
        if float(scores["entity_resolution_accuracy"]) < 1.0:
            # Entity failures that also miss tools start at entity.
            if expected_tools and set(observed_tools) != set(expected_tools):
                secondary.append("tool_selection")
            return {
                "case_id": case.case_id,
                "category": case.category,
                "primary": "entity_resolution",
                "secondary": secondary,
                "rationale": "expected entities not resolved into answer/tools",
            }

    if expected_tools and scores.get("tool_selection_accuracy") is not None:
        if float(scores["tool_selection_accuracy"]) < 1.0:
            return {
                "case_id": case.case_id,
                "category": case.category,
                "primary": "tool_selection",
                "secondary": secondary,
                "rationale": f"tools {observed_tools} != {expected_tools}",
            }

    # Knowledge / retrieval path.
    if relevant and case.answerable:
        if not cited:
            # Abstention-like answer on answerable knowledge → answerability/grounding.
            refusalish = any(
                marker in answer.casefold()
                for marker in ("cannot", "can't", "don't have", "not found", "unable", "sorry")
            )
            if refusalish:
                return {
                    "case_id": case.case_id,
                    "category": case.category,
                    "primary": "answerability_assessment",
                    "secondary": ["retrieval", "grounding_verification"],
                    "rationale": "answerable knowledge case abstained without citations",
                }
            return {
                "case_id": case.case_id,
                "category": case.category,
                "primary": "retrieval",
                "secondary": ["citation_generation", "model_synthesis"],
                "rationale": "answerable case with zero cited evidence ids",
            }
        if set(cited).isdisjoint(set(relevant)):
            return {
                "case_id": case.case_id,
                "category": case.category,
                "primary": "evidence_ranking",
                "secondary": ["retrieval"],
                "rationale": f"cited {cited} disjoint from relevant {relevant}",
            }
        missing_facts = [fact for fact in case.expected_facts if not statement_covers(fact, answer)]
        if missing_facts and len(cited) >= 1:
            # Evidence present but facts missing → synthesis or grounding strip.
            if "cannot confirm" in answer.casefold() or "not enough" in answer.casefold():
                return {
                    "case_id": case.case_id,
                    "category": case.category,
                    "primary": "grounding_verification",
                    "secondary": ["model_synthesis"],
                    "rationale": (
                        "citations present but grounding-like abstention; "
                        f"missing {missing_facts}"
                    ),
                }
            if len(missing_facts) < len(case.expected_facts):
                return {
                    "case_id": case.case_id,
                    "category": case.category,
                    "primary": "model_synthesis",
                    "secondary": ["evidence_aggregation"],
                    "rationale": f"partial facts with citations; missing {missing_facts}",
                }
            return {
                "case_id": case.case_id,
                "category": case.category,
                "primary": "model_synthesis",
                "secondary": ["evidence_aggregation"],
                "rationale": f"cited evidence but missing facts {missing_facts}",
            }

    if not case.answerable and scores.get("abstention_correct") == 0.0:
        if cited:
            return {
                "case_id": case.case_id,
                "category": case.category,
                "primary": "grounding_verification",
                "secondary": ["citation_generation"],
                "rationale": "unanswerable case cited evidence",
            }
        return {
            "case_id": case.case_id,
            "category": case.category,
            "primary": "answerability_assessment",
            "secondary": ["model_synthesis"],
            "rationale": "failed abstention/clarification markers",
        }

    if scores.get("factual_accuracy") is not None and float(scores["factual_accuracy"]) < 1.0:
        return {
            "case_id": case.case_id,
            "category": case.category,
            "primary": "model_synthesis",
            "secondary": secondary,
            "rationale": "residual factual miss",
        }

    return {
        "case_id": case.case_id,
        "category": case.category,
        "primary": "model_synthesis",
        "secondary": secondary,
        "rationale": "failed mandate without earlier signal",
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cases = _cases()
    rows = [
        json.loads(line)
        for line in PASS4_JSONL.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    attributions: list[dict[str, Any]] = []
    for row in rows:
        case = cases.get(str(row.get("case_id")))
        if case is None:
            continue
        if not _failed_mandate(row, case):
            continue
        attributions.append(_attribute(row, case))

    primary_counts = Counter(item["primary"] for item in attributions)
    secondary_counts = Counter(tag for item in attributions for tag in item.get("secondary") or [])
    by_category: dict[str, Counter[str]] = {}
    for item in attributions:
        by_category.setdefault(item["category"], Counter())[item["primary"]] += 1

    payload = {
        "failed_case_count": len(attributions),
        "primary_distribution": dict(primary_counts.most_common()),
        "secondary_tag_counts": dict(secondary_counts.most_common()),
        "by_category": {key: dict(value) for key, value in sorted(by_category.items())},
        "cases": attributions,
    }
    (OUT_DIR / "failure-attribution.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=True),
        encoding="utf-8",
    )
    lines = [
        "# FAILURE-ATTRIBUTION",
        "",
        (
            f"Failed / attributed cases: **{len(attributions)}** "
            "(pass4 rows that miss mandate signals)."
        ),
        "",
        "## Primary earliest-component distribution",
        "",
        "| Component | Count |",
        "| --- | ---: |",
    ]
    for name, count in primary_counts.most_common():
        lines.append(f"| {name} | {count} |")
    lines.extend(
        [
            "",
            "## Secondary tags",
            "",
            "| Tag | Count |",
            "| --- | ---: |",
        ]
    )
    for name, count in secondary_counts.most_common():
        lines.append(f"| {name} | {count} |")
    lines.extend(["", "## By category", ""])
    for category, counter in sorted(by_category.items()):
        lines.append(f"### {category}")
        for name, count in counter.most_common():
            lines.append(f"- {name}: {count}")
        lines.append("")
    lines.extend(
        [
            "## Interpretation notes",
            "",
            "- Earliest causal label only; secondary tags capture cascades.",
            "- `evaluation_defect` marks empty tool observation with CRM-like answers.",
            "- `retrieval` vs `answerability_assessment` distinguishes silent miss vs abstention.",
            (
                "- Pass4 retrieval channel is citation-proxy; "
                "true retrieval dominance requires Experiment E."
            ),
            "",
        ]
    )
    (OUT_DIR / "FAILURE-ATTRIBUTION.md").write_text("\n".join(lines), encoding="utf-8")
    print("attributed", len(attributions))
    print(dict(primary_counts.most_common()))


if __name__ == "__main__":
    main()
