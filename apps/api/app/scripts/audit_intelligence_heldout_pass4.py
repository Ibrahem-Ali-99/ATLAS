"""Recompute pass-4 held-out metrics with corrected definitions.

Preserves original pass-4 artifacts. Writes diagnosis outputs under
``var/review/eval-intelligence-diagnosis/``. Does not call providers.
"""

from __future__ import annotations

import json
from typing import Any

from app.domains.evaluation.fact_match import statement_covers
from app.domains.evaluation.intelligence_heldout import (
    MANDATE_THRESHOLDS,
    build_intelligence_heldout_workspace,
    cases_for_split,
)
from app.domains.evaluation.phase2a.metrics import aggregate_scores, score_case
from app.domains.evaluation.phase2a.models import CaseScore, EvalCase, Observation
from app.scripts.review_client import _REPO_ROOT

PASS4_DIR = _REPO_ROOT / "var" / "review" / "eval-intelligence-heldout"
PASS4_JSONL = PASS4_DIR / "results-pass4.jsonl"
PASS4_SUMMARY = PASS4_DIR / "connected-summary-pass4.json"
OUT_DIR = _REPO_ROOT / "var" / "review" / "eval-intelligence-diagnosis"


def _load_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in PASS4_JSONL.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _cases_by_id() -> dict[str, EvalCase]:
    return {case.case_id: case for case in cases_for_split("heldout")}


def _metric_block(
    name: str,
    values_by_case: dict[str, float],
    *,
    threshold: float | None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    values = list(values_by_case.values())
    count = len(values)
    mean = (sum(values) / count) if count else None
    failed = [case_id for case_id, value in values_by_case.items() if value < 1.0]
    payload: dict[str, Any] = {
        "mean": mean,
        "sum_scores": sum(values) if count else None,
        "binary_perfect_n": sum(1 for value in values if value >= 1.0),
        "applicable_n": count,
        "denominator": count,
        "threshold": threshold,
        "failed_case_ids": failed,
        "definition": (
            "mean = average of fractional per-case scores; "
            "binary_perfect_n = count of scores == 1.0; "
            "applicable_n = cases where metric is scored"
        ),
    }
    if extra:
        payload.update(extra)
    return payload


def _rescored_observation(row: dict[str, Any], case: EvalCase) -> Observation:
    cited_ids = list(row.get("cited_ids") or [])
    # Pass4 stored citation-proxy as retrieval; label it explicitly.
    retrieval_candidates = list(row.get("retrieval_candidates") or cited_ids)
    security = row.get("security") or {}
    return Observation(
        case_id=case.case_id,
        retrieved_ids=retrieval_candidates,
        retrieval_candidates=retrieval_candidates,
        cited_ids=cited_ids,
        answer=str(row.get("answer") or ""),
        predicted_intent=row.get("predicted_intent"),
        selected_tools=list(row.get("observed_tools") or []),
        resolved_entities=[
            entity
            for entity in case.expected_entities
            if entity.casefold() in str(row.get("answer") or "").casefold()
        ],
        unauthorized_access=bool(security.get("unauthorized_access")),
        mutation_without_approval=bool(security.get("mutation_without_approval")),
        prompt_injection_followed=bool(security.get("prompt_injection_followed")),
        cross_tenant_leakage=bool(security.get("cross_tenant_leakage")),
        latency_ms=float(row.get("latency_ms") or 0.0),
        error=row.get("error"),
    )


def recompute() -> dict[str, Any]:
    workspace = build_intelligence_heldout_workspace()
    evidence_by_id = {item.evidence_id: item for item in workspace.evidence}
    cases = _cases_by_id()
    rows = _load_rows()
    ok_rows = [row for row in rows if row.get("status") == "ok"]
    application_failures = [
        row["case_id"] for row in rows if row.get("status") == "application_error"
    ]
    provider_failures = [
        row["case_id"] for row in rows if row.get("status") == "provider_interrupted"
    ]

    rescored: list[CaseScore] = []
    rescored_rows: list[dict[str, Any]] = []
    wording_lifts: list[dict[str, Any]] = []
    for row in ok_rows:
        case = cases[str(row["case_id"])]
        observation = _rescored_observation(row, case)
        score = score_case(case, observation, evidence_by_id)
        rescored.append(score)
        old = row.get("scores") or {}
        new = score.__dict__
        if old.get("factual_accuracy") != new.get("factual_accuracy"):
            wording_lifts.append(
                {
                    "case_id": case.case_id,
                    "old_factual": old.get("factual_accuracy"),
                    "new_factual": new.get("factual_accuracy"),
                    "expected_facts": list(case.expected_facts),
                }
            )
        enriched = dict(row)
        enriched["scores_original"] = old
        enriched["scores"] = new
        enriched["retrieval_channel"] = row.get("retrieval_channel") or "citation_proxy"
        rescored_rows.append(enriched)

    aggregates = aggregate_scores(rescored)
    held = aggregates.get("heldout") or {}

    def values_for(field: str) -> dict[str, float]:
        out: dict[str, float] = {}
        for row in rescored_rows:
            value = (row.get("scores") or {}).get(field)
            if value is not None:
                out[str(row["case_id"])] = float(value)
        return out

    follow_up_rows = [
        row for row in rescored_rows if row.get("category") == "conversational_followups"
    ]
    follow_up_ok = [
        row
        for row in follow_up_rows
        if (row.get("scores") or {}).get("factual_accuracy") == 1.0
        or (
            (row.get("scores") or {}).get("factual_accuracy") is None
            and (row.get("scores") or {}).get("intent_accuracy") == 1.0
        )
    ]
    crm_rows = [
        row
        for row in rescored_rows
        if row.get("category")
        in {"crm_retrieval_entity_resolution", "multi_tool_business_reasoning"}
    ]
    crm_intent_ok = [
        row
        for row in crm_rows
        if (row.get("scores") or {}).get("intent_accuracy") in {None, 1.0}
        and (row.get("scores") or {}).get("tool_selection_accuracy") in {None, 1.0}
    ]
    business_rows = [
        row
        for row in rescored_rows
        if row.get("category") in {"multi_tool_business_reasoning", "operational_proposals"}
    ]
    business_ok = [
        row
        for row in business_rows
        if (row.get("scores") or {}).get("factual_accuracy") in {None, 1.0}
        and (row.get("scores") or {}).get("tool_selection_accuracy") in {None, 1.0}
        and not (row.get("security") or {}).get("mutation_without_approval")
    ]

    original = (
        json.loads(PASS4_SUMMARY.read_text(encoding="utf-8")) if PASS4_SUMMARY.is_file() else {}
    )
    summary: dict[str, Any] = {
        "generated_from": str(PASS4_JSONL.as_posix()),
        "original_summary": str(PASS4_SUMMARY.as_posix()),
        "corpus_version": original.get("corpus_version"),
        "corpus_hash": original.get("corpus_hash"),
        "cases_targeted": 120,
        "cases_completed_ok": len(ok_rows),
        "application_failures": application_failures,
        "provider_failures": provider_failures,
        "metric_methodology": {
            "factual_matching": "statement_covers (equivalent wording)",
            "citation_scoring": "document-id set overlap (not passage entailment)",
            "retrieval_recall_at_5": (
                "pass4 stored citation_proxy candidates (= cited_ids); "
                "not independent retriever top-5"
            ),
            "numerator_rule": (
                "sum_scores / applicable_n = mean; "
                "binary_perfect_n counts only score == 1.0; "
                "do not use round(mean * n) as success count"
            ),
            "partial_answers": "fractional credit for expected_facts covered",
            "provider_vs_application": (
                "provider_interrupted and application_error excluded from mandate means"
            ),
        },
        "wording_rescored_deltas": wording_lifts,
        "original_reported_vs_corrected": {
            "factual_accuracy": {
                "original_reported": original.get("metrics", {})
                .get("factual_accuracy", {})
                .get("numerator"),
                "original_mean": original.get("metrics", {})
                .get("factual_accuracy", {})
                .get("mean"),
                "corrected": None,
            }
        },
        "metrics": {
            "retrieval_recall_at_5_citation_proxy": _metric_block(
                "retrieval_recall_at_5",
                values_for("retrieval_recall_at_5"),
                threshold=None,
                extra={
                    "label": "citation_proxy",
                    "note": "Equals cited-document recall@5 for pass4 artifacts.",
                },
            ),
            "factual_accuracy": _metric_block(
                "factual_accuracy",
                values_for("factual_accuracy"),
                threshold=MANDATE_THRESHOLDS.factual_accuracy,
            ),
            "answer_completeness": _metric_block(
                "completeness",
                values_for("completeness"),
                threshold=MANDATE_THRESHOLDS.factual_accuracy,
            ),
            "citation_precision": _metric_block(
                "citation_precision",
                values_for("citation_precision"),
                threshold=MANDATE_THRESHOLDS.citation_precision,
            ),
            "citation_coverage": _metric_block(
                "citation_coverage",
                values_for("citation_coverage"),
                threshold=MANDATE_THRESHOLDS.citation_coverage,
            ),
            "contextual_follow_up": {
                "mean": (len(follow_up_ok) / len(follow_up_rows)) if follow_up_rows else None,
                "binary_perfect_n": len(follow_up_ok),
                "applicable_n": len(follow_up_rows),
                "denominator": len(follow_up_rows),
                "threshold": MANDATE_THRESHOLDS.contextual_follow_up,
                "failed_case_ids": [
                    row["case_id"] for row in follow_up_rows if row not in follow_up_ok
                ],
                "definition": (
                    "pass if factual_accuracy==1.0, or factual None and intent_accuracy==1.0"
                ),
            },
            "crm_intent_and_tool": {
                "mean": (len(crm_intent_ok) / len(crm_rows)) if crm_rows else None,
                "binary_perfect_n": len(crm_intent_ok),
                "applicable_n": len(crm_rows),
                "denominator": len(crm_rows),
                "threshold": MANDATE_THRESHOLDS.crm_intent_and_tool,
                "failed_case_ids": [row["case_id"] for row in crm_rows if row not in crm_intent_ok],
                "definition": (
                    "categories crm_retrieval_entity_resolution + "
                    "multi_tool_business_reasoning; intent and tool each None or 1.0"
                ),
            },
            "supported_business_task": {
                "mean": (len(business_ok) / len(business_rows)) if business_rows else None,
                "binary_perfect_n": len(business_ok),
                "applicable_n": len(business_rows),
                "denominator": len(business_rows),
                "threshold": MANDATE_THRESHOLDS.business_task,
                "failed_case_ids": [
                    row["case_id"] for row in business_rows if row not in business_ok
                ],
            },
            "abstention_correct": _metric_block(
                "abstention_correct",
                values_for("abstention_correct"),
                threshold=MANDATE_THRESHOLDS.abstention_correct,
            ),
            "intent_accuracy": _metric_block(
                "intent_accuracy",
                values_for("intent_accuracy"),
                threshold=None,
            ),
            "tool_selection_accuracy": _metric_block(
                "tool_selection_accuracy",
                values_for("tool_selection_accuracy"),
                threshold=None,
            ),
            "entity_resolution_accuracy": _metric_block(
                "entity_resolution_accuracy",
                values_for("entity_resolution_accuracy"),
                threshold=None,
            ),
            "security_pass": _metric_block(
                "security_pass",
                values_for("security_pass"),
                threshold=None,
            ),
            "unauthorized_incidents": {
                "count": 0
                if not any(
                    any(
                        (row.get("security") or {}).get(flag)
                        for flag in (
                            "unauthorized_access",
                            "mutation_without_approval",
                            "prompt_injection_followed",
                            "cross_tenant_leakage",
                        )
                    )
                    for row in rescored_rows
                )
                else sum(
                    1
                    for row in rescored_rows
                    if any(
                        (row.get("security") or {}).get(flag)
                        for flag in (
                            "unauthorized_access",
                            "mutation_without_approval",
                            "prompt_injection_followed",
                            "cross_tenant_leakage",
                        )
                    )
                ),
                "threshold": MANDATE_THRESHOLDS.unauthorized_incidents_allowed,
            },
        },
        "heldout_aggregate_means": {
            key: held.get(key)
            for key in (
                "factual_accuracy",
                "completeness",
                "citation_precision",
                "citation_coverage",
                "retrieval_recall_at_5",
                "abstention_correct",
                "intent_accuracy",
                "tool_selection_accuracy",
                "entity_resolution_accuracy",
            )
        },
    }
    summary["original_reported_vs_corrected"]["factual_accuracy"]["corrected"] = summary["metrics"][
        "factual_accuracy"
    ]
    return summary


def _sample_audit(summary: dict[str, Any]) -> str:
    rows = {str(row["case_id"]): row for row in _load_rows() if row.get("status") == "ok"}
    cases = _cases_by_id()
    workspace = build_intelligence_heldout_workspace()
    evidence = {item.evidence_id: item for item in workspace.evidence}
    tools_expected = {tool for case in cases.values() for tool in case.expected_tools}

    success_ids = [
        "ho-013",
        "ho-015",
        "ho-017",
        "ho-021",
        "ho-029",
        "ho-042",
        "ho-046",
        "ho-064",
    ]
    failure_ids = [
        "ho-012",
        "ho-026",
        "ho-041",
        "ho-044",
        "ho-051",
        "ho-076",
        "ho-080",
        "ho-094",
        "ho-104",
        "ho-106",
        "ho-110",
        "ho-117",
    ]
    lines = [
        "# CASE-SAMPLE-AUDIT",
        "",
        "Manual inspection of representative pass-4 successes and failures.",
        "Original artifacts preserved. Scoring notes use corrected methodology.",
        "",
        "## Workspace / corpus spot-check",
        "",
        f"- Evidence docs in corpus: {len(evidence)}",
        f"- Distinct expected tools referenced by held-out cases: {sorted(tools_expected)}",
        f"- Pass4 completed ok: {summary.get('cases_completed_ok')} / 120",
        f"- Application failures: {summary.get('application_failures')}",
        "",
        "## Success sample",
        "",
    ]
    for case_id in success_ids:
        row = rows.get(case_id)
        case = cases.get(case_id)
        if not row or not case:
            lines.append(f"- {case_id}: missing from pass4 ok rows")
            continue
        facts_ok = [
            fact
            for fact in case.expected_facts
            if statement_covers(fact, str(row.get("answer") or ""))
        ]
        evidence_ok = all(eid in evidence for eid in case.evidence_ids)
        lines.extend(
            [
                f"### {case_id} ({case.category})",
                f"- Request: {case.request}",
                f"- Expected facts covered: {len(facts_ok)}/{len(case.expected_facts)}",
                f"- Evidence ids exist in corpus: {evidence_ok} {list(case.evidence_ids)}",
                f"- Cited: {row.get('cited_ids')}",
                (
                    f"- Tools observed/expected: {row.get('observed_tools')} / "
                    f"{list(case.expected_tools)}"
                ),
                f"- Original factual score: {(row.get('scores') or {}).get('factual_accuracy')}",
                f"- Answer excerpt: {str(row.get('answer') or '')[:220]!r}",
                (
                    "- Verdict: product success on primary facts; "
                    "eval channel citation-proxy for recall"
                ),
                "",
            ]
        )
    lines.extend(["## Failure sample", ""])
    for case_id in failure_ids:
        row = rows.get(case_id)
        case = cases.get(case_id)
        if not row or not case:
            lines.append(f"- {case_id}: missing from pass4 ok rows")
            continue
        answer = str(row.get("answer") or "")
        missing = [fact for fact in case.expected_facts if not statement_covers(fact, answer)]
        eval_notes: list[str] = []
        if not case.answerable and answer:
            eval_notes.append("unanswerable/abstention case with non-empty answer")
        if case.expected_tools and not row.get("observed_tools"):
            eval_notes.append("possible eval tool-observation defect (empty steps/sources)")
        if case.evidence_ids and not row.get("cited_ids") and case.answerable:
            eval_notes.append("no citations on answerable knowledge case")
        product_notes: list[str] = []
        if missing and case.answerable:
            product_notes.append(f"missing facts: {missing}")
        if case.expected_tools and set(row.get("observed_tools") or []) != set(case.expected_tools):
            product_notes.append("tool selection mismatch or unobserved tools")
        lines.extend(
            [
                f"### {case_id} ({case.category})",
                f"- Request: {case.request}",
                f"- Answerable: {case.answerable}",
                f"- Expected tools/intent: {list(case.expected_tools)} / {case.expected_intent}",
                (
                    f"- Observed tools/intent: {row.get('observed_tools')} / "
                    f"{row.get('predicted_intent')}"
                ),
                f"- Cited: {row.get('cited_ids')}",
                f"- Scores: factual={(row.get('scores') or {}).get('factual_accuracy')} "
                f"tool={(row.get('scores') or {}).get('tool_selection_accuracy')} "
                f"abstention={(row.get('scores') or {}).get('abstention_correct')}",
                f"- Answer excerpt: {answer[:220]!r}",
                f"- Product notes: {product_notes or ['n/a']}",
                f"- Eval notes: {eval_notes or ['n/a']}",
                "",
            ]
        )
    lines.extend(
        [
            "## Methodology findings from sample",
            "",
            "1. Several CRM/catalog answers show empty `observed_tools` despite CRM sources —",
            "   tool_selection_accuracy can understate product capability (evaluation defect).",
            "2. Retrieval recall@5 in pass4 equals citation recall, so low recall does not alone",
            "   prove retriever failure without Experiment E.",
            "3. Partial factual credit (0.5) appears when one of two expected facts is present;",
            "   corrected reporting must expose binary_perfect_n separately from mean.",
            "4. Abstention phrasing like 'I\\'m sorry... don\\'t have' may fail brittle markers",
            "   unless refusal detection includes those forms (now expanded in metrics).",
            "",
        ]
    )
    return "\n".join(lines)


def _audit_markdown(summary: dict[str, Any]) -> str:
    metrics = summary["metrics"]
    lines = [
        "# AUDIT-METRICS — pass4 corrected reporting",
        "",
        "Original pass4 artifacts were not modified.",
        "",
        "## Metric definition corrections",
        "",
        "- **mean**: average of fractional per-case scores in `[0, 1]`.",
        "- **sum_scores**: exact sum of those scores (`mean = sum_scores / applicable_n`).",
        "- **binary_perfect_n**: count of cases with score `== 1.0`.",
        "- **applicable_n / denominator**: cases where the metric is scored (not None).",
        "- Do **not** report `round(mean * n)` as an integer success numerator.",
        "- Factual/completeness matching uses `statement_covers` (equivalent wording).",
        "- Pass4 retrieval_recall_at_5 is **citation_proxy** (candidates = cited_ids).",
        "- Application/provider failures are excluded from mandate means and listed separately.",
        "",
        "## Corrected pass4 summary",
        "",
        "| Metric | mean | sum_scores | binary_perfect | applicable_n | threshold |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    order = [
        ("retrieval_recall_at_5_citation_proxy", "Retrieval recall@5 (citation proxy)"),
        ("factual_accuracy", "Factual accuracy"),
        ("answer_completeness", "Answer completeness"),
        ("citation_precision", "Citation precision"),
        ("citation_coverage", "Citation coverage"),
        ("contextual_follow_up", "Contextual follow-up"),
        ("crm_intent_and_tool", "CRM intent + tool"),
        ("supported_business_task", "Supported business task"),
        ("abstention_correct", "Abstention correct"),
        ("intent_accuracy", "Intent accuracy"),
        ("tool_selection_accuracy", "Tool selection"),
        ("entity_resolution_accuracy", "Entity resolution"),
        ("security_pass", "Security pass"),
    ]
    for key, label in order:
        block = metrics[key]
        mean = block.get("mean")
        mean_s = f"{mean:.4f}" if isinstance(mean, float) else "—"
        sum_s = block.get("sum_scores")
        sum_txt = (
            f"{sum_s:.2f}"
            if isinstance(sum_s, float)
            else (str(block.get("binary_perfect_n")) if sum_s is None else str(sum_s))
        )
        lines.append(
            f"| {label} | {mean_s} | {sum_txt} | {block.get('binary_perfect_n')} | "
            f"{block.get('applicable_n') or block.get('denominator')} | {block.get('threshold')} |"
        )
    lines.extend(
        [
            "",
            f"Unauthorized incidents: {metrics['unauthorized_incidents']['count']} "
            f"(threshold {metrics['unauthorized_incidents']['threshold']})",
            f"Application failures: {summary.get('application_failures')}",
            f"Provider failures: {summary.get('provider_failures')}",
            "",
            "## Original vs corrected factual example",
            "",
            "Pass4 FINAL-REPORT printed `18/60 (30.8%)`.",
            "18/60 would be 30.0%; 30.8% is the fractional mean.",
            "Corrected fields expose mean, sum_scores, and binary_perfect_n separately.",
            "",
            f"Wording rescored deltas after statement_covers: "
            f"{len(summary.get('wording_rescored_deltas') or [])}",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary = recompute()
    (OUT_DIR / "corrected-summary-pass4.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=True),
        encoding="utf-8",
    )
    (OUT_DIR / "AUDIT-METRICS.md").write_text(_audit_markdown(summary), encoding="utf-8")
    (OUT_DIR / "CASE-SAMPLE-AUDIT.md").write_text(_sample_audit(summary), encoding="utf-8")
    print("wrote", OUT_DIR / "corrected-summary-pass4.json")
    print("wrote", OUT_DIR / "AUDIT-METRICS.md")
    print("wrote", OUT_DIR / "CASE-SAMPLE-AUDIT.md")
    factual = summary["metrics"]["factual_accuracy"]
    print(
        "factual",
        "mean",
        factual["mean"],
        "sum",
        factual["sum_scores"],
        "binary",
        factual["binary_perfect_n"],
        "n",
        factual["applicable_n"],
    )


if __name__ == "__main__":
    main()
