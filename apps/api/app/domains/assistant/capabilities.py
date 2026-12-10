"""Explicit business capability selection for the existing Assistant."""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.domains.assistant.entity_resolution import EntityMatch, resolve_entity
from app.domains.assistant.execution_plan import ExecutionPlan, PlanStep, validate_plan

USAGE = {
    "customer": "<company, contact or lead name>",
    "lead": "<lead title>",
    "unassigned": "",
    "priorities": "",
    "compare": "<opportunity title> | <opportunity title>",
    "research": "<knowledge question>",
    "failures": "[workflow name]",
    "analytics": "",
    "follow-ups": "",
    "appointment": "<lead title>",
    "response": "<lead title>",
}

_COMPARISON = re.compile(
    r"^(?:please\s+)?compare\s+(?:the\s+)?(?:opportunities\s+|between\s+)?"
    r"(?P<left>.+?)\s+(?:to|with|against|and|vs\.?)\s+(?P<right>.+?)[?.]?$",
    re.IGNORECASE,
)


def natural_opportunity_comparison(
    db: Session, organization_id: UUID, content: str
) -> tuple[str, ExecutionPlan] | None:
    comparison = _COMPARISON.fullmatch(content.strip())
    if comparison is None:
        return None
    titles = [comparison["left"], comparison["right"]]
    if any(len(title) > 200 or "|" in title for title in titles):
        return None
    matches = []
    # Try the complete name first because “opportunity” can occur in a stored title.
    for title in titles:
        match = resolve_entity(db, organization_id, "opportunity", title)
        if match.id is None and not match.ambiguous:
            cleaned = re.sub(
                r"(?:^the\s+|\s+opportunit(?:y|ies)$)", "", title, flags=re.IGNORECASE
            ).strip()
            if cleaned and cleaned != title:
                match = resolve_entity(db, organization_id, "opportunity", cleaned)
        matches.append(match)
    explicit_domain = re.search(r"\bopportunit(?:y|ies)\b", content, re.IGNORECASE)
    if not explicit_domain and not all(
        match.id is not None or match.ambiguous for match in matches
    ):
        return None
    return content, _comparison_plan(content, matches)


def _comparison_plan(question: str, matches: list[EntityMatch]) -> ExecutionPlan:
    for match in matches:
        if match.id is None:
            if match.ambiguous:
                labels = ", ".join(item["label"] for item in match.candidates)
                message = f"Choose a specific opportunity from these matches. {labels}"
            else:
                message = f"No stored opportunity matches {match.label!r}."
            return ExecutionPlan(journey="business_compare", clarification=message[:500])
    if matches[0].id == matches[1].id:
        return ExecutionPlan(
            journey="business_compare",
            clarification="Choose two distinct opportunities to compare.",
        )
    return validate_plan(
        ExecutionPlan(
            journey="business_compare",
            requested_information=question,
            steps=[
                PlanStep(
                    step_id=f"step-{index}",
                    tool_name="list_opportunities",
                    arguments={"opportunity_id": match.id},
                )
                for index, match in enumerate(matches, start=1)
            ],
        )
    )


def capability_help() -> str:
    return "Choose a business capability\n\n" + "\n".join(
        f"- `/business {name}{' ' + usage if usage else ''}`" for name, usage in USAGE.items()
    )


def selected_capability(
    db: Session, organization_id: UUID, content: str
) -> tuple[str, ExecutionPlan] | None:
    words = content.strip().split(maxsplit=2)
    if not words or words[0].casefold() != "/business":
        return None
    name = words[1].casefold() if len(words) > 1 else ""
    value = words[2].strip() if len(words) > 2 else ""
    journey = "business_" + name if name in USAGE else "business_help"

    def clarify(message: str) -> tuple[str, ExecutionPlan]:
        return value or content, ExecutionPlan(journey=journey, clarification=message[:500])

    if name not in USAGE:
        return clarify(capability_help())
    usage = USAGE[name]
    if (usage.startswith("<") and not value) or (not usage and value):
        return clarify(f"Use `/business {name}{' ' + usage if usage else ''}`.")

    calls: list[tuple[str, dict[str, Any]]] = []
    approval = name in {"follow-ups", "appointment", "response"}
    if name == "compare":
        titles = [part.strip() for part in value.split("|")]
        if len(titles) != 2 or not all(titles) or max(map(len, titles)) > 200:
            return clarify(f"Use `/business compare {usage}`.")
        matches = [resolve_entity(db, organization_id, "opportunity", title) for title in titles]
        return value, _comparison_plan(value, matches)
    elif name in {"customer", "lead", "appointment", "response"}:
        if len(value) > 200:
            return clarify("Use a record name of at most 200 characters.")
        kinds = ("company", "contact", "lead") if name == "customer" else ("lead",)
        matches = [resolve_entity(db, organization_id, kind, value) for kind in kinds]
        resolved = [match for match in matches if match.id is not None]
        exact = [match for match in resolved if match.confidence in {"exact", "id"}]
        candidates = exact or resolved
        ambiguous = [match for match in matches if match.ambiguous]
        if len(candidates) > 1 or ambiguous:
            options = [f"{match.label} ({match.kind})" for match in candidates] + [
                f"{item['label']} ({match.kind})"
                for match in ambiguous
                for item in match.candidates
            ]
            return clarify(
                "Use a canonical record ID to distinguish these matches. " + ", ".join(options)
            )
        if not candidates:
            return clarify(f"No matching stored record for {value!r}.")
        target = candidates[0]
        if name == "customer":
            calls = [("customer_summary", {"kind": target.kind, "query": str(target.id)})]
        else:
            tool = {
                "lead": "get_lead",
                "appointment": "propose_appointment",
                "response": "draft_customer_message",
            }[name]
            calls = [(tool, {"lead_name": str(target.id)})]
    else:
        if name == "research" and len(value) < 2:
            return clarify("Enter a knowledge question of at least two characters.")
        if len(value) > (120 if name == "failures" else 500):
            return clarify("Shorten the capability input and try again.")
        operation: dict[str, tuple[str, dict[str, Any]]] = {
            "unassigned": ("list_leads", {"status": "qualified", "unassigned_only": True}),
            "priorities": ("sales_prioritization", {}),
            "research": ("search_knowledge", {"query": value}),
            "failures": ("workflow_investigation", {"query": value}),
            "analytics": ("structured_business_analytics", {}),
            "follow-ups": ("prepare_follow_up_tasks", {}),
        }
        calls = [operation[name]]
    plan = ExecutionPlan(
        journey=journey,
        requested_information=value,
        steps=[
            PlanStep(
                step_id=f"step-{index}", tool_name=tool, arguments=args, requires_approval=approval
            )
            for index, (tool, args) in enumerate(calls, start=1)
        ],
        requires_approval=approval,
        read_only=not approval,
    )
    return value or content, validate_plan(plan)
