"""Explicit business capability selection for the existing Assistant."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.domains.assistant.entity_resolution import resolve_entity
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
        for match in matches:
            if match.id is None:
                if match.ambiguous:
                    labels = ", ".join(item["label"] for item in match.candidates)
                    return clarify(f"Choose a specific opportunity from these matches. {labels}")
                return clarify(f"No stored opportunity matches {match.label!r}.")
        if matches[0].id == matches[1].id:
            return clarify("Choose two distinct opportunities to compare.")
        calls = [("list_opportunities", {"opportunity_id": match.id}) for match in matches]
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
