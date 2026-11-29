"""Small, deterministic business calculations used by Assistant journeys.

These functions deliberately accept plain records.  They are easy to test,
produce reproducible results, and never ask a language model to do arithmetic.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any


def pipeline_totals(opportunities: list[dict[str, Any]]) -> dict[str, Any]:
    by_stage: dict[str, dict[str, Any]] = {}
    for row in opportunities:
        stage = str(row.get("stage") or "unknown")
        currency = str(row.get("currency") or "USD").upper()
        bucket = by_stage.setdefault(stage, {"stage": stage, "count": 0, "amounts": {}})
        bucket["count"] += 1
        value = row.get("value")
        if isinstance(value, (int, float)):
            amounts = bucket["amounts"]
            amounts[currency] = round(float(amounts.get(currency, 0.0)) + float(value), 2)
    return {"calculation": "pipeline_totals", "by_stage": list(by_stage.values())}


def prioritize_opportunities(
    opportunities: list[dict[str, Any]], tasks: list[dict[str, Any]], *, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    task_by_opportunity: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for task in tasks:
        key = task.get("opportunity_id")
        if key:
            task_by_opportunity[str(key)].append(task)
    ranked: list[dict[str, Any]] = []
    for row in opportunities:
        score = 0
        reasons: list[str] = []
        value = row.get("value")
        if isinstance(value, (int, float)):
            if float(value) >= 100_000:
                score += 40
                reasons.append("high value")
            elif float(value) >= 25_000:
                score += 20
                reasons.append("material value")
        probability = row.get("probability")
        if isinstance(probability, (int, float)) and float(probability) >= 0.6:
            score += 20
            reasons.append("strong probability")
        close_date = row.get("expected_close_date")
        if isinstance(close_date, datetime):
            age = (close_date - now).total_seconds() / 86400
            if age < 0:
                score += 35
                reasons.append("close date passed")
            elif age <= 7:
                score += 25
                reasons.append("closes this week")
        linked_tasks = task_by_opportunity.get(str(row.get("id")), [])
        overdue = [task for task in linked_tasks if task.get("overdue")]
        if overdue:
            score += 30
            reasons.append(f"{len(overdue)} overdue follow-up")
        ranked.append(
            {
                "id": str(row.get("id")),
                "title": row.get("title"),
                "stage": row.get("stage"),
                "value": value,
                "currency": row.get("currency"),
                "owner_user_id": str(row.get("owner_user_id"))
                if row.get("owner_user_id")
                else None,
                "score": score,
                "reasons": reasons or ["no elevated risk signal"],
            }
        )
    ranked.sort(key=lambda item: (-int(item["score"]), str(item.get("title") or "")))
    return {"calculation": "opportunity_priority", "opportunities": ranked}


def overdue_task_age(
    tasks: list[dict[str, Any]], *, now: datetime | None = None
) -> list[dict[str, Any]]:
    now = now or datetime.now(UTC)
    result = []
    for task in tasks:
        due_at = task.get("due_at")
        if not isinstance(due_at, datetime) or due_at >= now:
            continue
        result.append({**task, "overdue_days": round((now - due_at).total_seconds() / 86400, 1)})
    return result


def workflow_failure_summary(runs: list[dict[str, Any]]) -> dict[str, Any]:
    causes: dict[str, int] = defaultdict(int)
    for run in runs:
        cause = str(run.get("error") or run.get("failure_cause") or "unknown")
        causes[cause] += 1
    return {
        "calculation": "workflow_failure_summary",
        "failed_runs": len(runs),
        "causes": [{"cause": key, "count": value} for key, value in sorted(causes.items())],
    }
