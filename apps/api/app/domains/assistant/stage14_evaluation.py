"""Frozen fictional Stage 1.4 journey scenarios.

The suite is intentionally provider-independent.  It validates application-owned
planning and calculation behavior before any optional private-provider probe.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domains.assistant.calculations import pipeline_totals, prioritize_opportunities
from app.domains.assistant.execution_plan import plan_structured_request


@dataclass(frozen=True)
class Stage14Case:
    case_id: str
    journey: str
    question: str
    expected_tool: str


def fictional_dataset() -> dict[str, list[Any]]:
    return {
        "opportunities": [
            {
                "id": "opp-1",
                "title": "Acme renewal",
                "stage": "proposal",
                "value": 120000,
                "currency": "USD",
                "probability": 0.8,
            },
            {
                "id": "opp-2",
                "title": "Blue Harbor expansion",
                "stage": "qualified",
                "value": 30000,
                "currency": "EUR",
                "probability": 0.4,
            },
        ],
        "workflow_failures": [
            {"id": f"run-{index}", "failure_cause": cause}
            for index, cause in enumerate(("timeout", "missing recipient", "timeout"), 1)
        ],
        "customers": ["Acme Logistics", "Blue Harbor", "Cedar Health"],
    }


def frozen_cases() -> list[Stage14Case]:
    cases: list[Stage14Case] = []
    for index in range(8):
        cases.append(
            Stage14Case(
                f"sales-{index + 1:02d}",
                "sales_prioritization",
                f"Which opportunities require attention this week {index + 1}?",
                "sales_prioritization",
            )
        )
        cases.append(
            Stage14Case(
                f"customer-{index + 1:02d}",
                "customer_summary",
                f"Summarize everything important about customer Acme Logistics {index + 1}",
                "customer_summary",
            )
        )
        cases.append(
            Stage14Case(
                f"workflow-{index + 1:02d}",
                "workflow_investigation",
                f"Why did onboarding workflow fail yesterday {index + 1}?",
                "workflow_investigation",
            )
        )
        cases.append(
            Stage14Case(
                f"analytics-{index + 1:02d}",
                "business_analytics",
                f"Show pipeline totals by stage for period {index + 1}",
                "structured_business_analytics",
            )
        )
        cases.append(
            Stage14Case(
                f"proposal-{index + 1:02d}",
                "approval_follow_up",
                "Find overdue follow-ups for high-value opportunities and prepare "
                f"tasks {index + 1}",
                "prepare_follow_up_tasks",
            )
        )
    return cases


def evaluate_frozen_cases() -> dict[str, Any]:
    cases = frozen_cases()
    passed = 0
    failures: list[str] = []
    for case in cases:
        plan = plan_structured_request(case.question, [])
        actual = None
        if plan is not None and plan.steps:
            actual = plan.steps[-1].tool_name
        if plan is None or plan.journey != case.journey or actual != case.expected_tool:
            failures.append(case.case_id)
        else:
            passed += 1
    dataset = fictional_dataset()
    priorities = prioritize_opportunities(dataset["opportunities"], [])
    totals = pipeline_totals(dataset["opportunities"])
    return {
        "scenario_count": len(cases),
        "passed": passed,
        "failed": len(failures),
        "failures": failures,
        "calculation_checks": {
            "priority_order": priorities["opportunities"][0]["title"],
            "currency_safe_stage_totals": totals["by_stage"],
        },
    }
