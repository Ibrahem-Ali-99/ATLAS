"""Application-owned typed plans for bounded, auditable Assistant work."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_PLAN_STEPS = 8


class PlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_-]*$")
    tool_name: str = Field(min_length=1, max_length=80)
    arguments: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list, max_length=MAX_PLAN_STEPS)
    expected_output_type: str = Field(default="records", max_length=80)
    read_only: bool = True
    requires_approval: bool = False


class ExecutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    journey: str = Field(min_length=1, max_length=80)
    requested_information: str = Field(default="", max_length=500)
    steps: list[PlanStep] = Field(default_factory=list, max_length=MAX_PLAN_STEPS)
    clarification: str | None = Field(default=None, max_length=500)
    # Short string facts kept on the clarification step so the next turn can resume it.
    context: dict[str, str] = Field(default_factory=dict)
    read_only: bool = True
    requires_approval: bool = False

    @model_validator(mode="after")
    def validate_graph(self) -> ExecutionPlan:
        ids = [step.step_id for step in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("plan step identifiers must be unique")
        known = set(ids)
        for step in self.steps:
            if step.step_id in step.depends_on:
                raise ValueError("a plan step cannot depend on itself")
            if any(parent not in known for parent in step.depends_on):
                raise ValueError("plan dependency is unknown")
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(step_id: str) -> None:
            if step_id in visiting:
                raise ValueError("plan dependencies must be acyclic")
            if step_id in visited:
                return
            visiting.add(step_id)
            current = next(step for step in self.steps if step.step_id == step_id)
            for parent in current.depends_on:
                visit(parent)
            visiting.remove(step_id)
            visited.add(step_id)

        for step_id in ids:
            visit(step_id)
        if self.requires_approval and self.read_only:
            raise ValueError("approval plans cannot be marked read-only")
        return self


def validate_plan(plan: ExecutionPlan) -> ExecutionPlan:
    """Validate tool names and arguments against the single runtime registry."""

    from app.domains.assistant.tools import registry

    if plan.clarification:
        return plan
    for step in plan.steps:
        spec = registry().get(step.tool_name)
        if spec is None:
            raise ValueError(f"unknown tool: {step.tool_name}")
        parsed = spec.arguments_model.model_validate(step.arguments)
        if spec.approval_required and not step.requires_approval:
            raise ValueError(f"tool requires approval: {step.tool_name}")
        if not spec.read_only and step.read_only:
            raise ValueError(f"mutating tool cannot be read-only: {step.tool_name}")
        step.arguments = parsed.model_dump(mode="json")
    return plan


def is_structured_journey(question: str) -> bool:
    text = question.casefold()
    return bool(
        re.search(r"\b(opportunit\w*|pipeline|sales|prospects?|deals?)\b", text)
        and re.search(
            r"\bpriorit|require attention|high[- ]value|neglect|closest to closing|at risk",
            text,
        )
        or re.search(
            r"summar(?:y|ize|ise).*customer|everything important|"
            r"what has happened with|what'?s happened with|recent(?:ly)? with|"
            r"who is responsible for",
            text,
        )
        or re.search(r"why did .*workflow|workflow .*fail|workflow investigation", text)
        or re.search(r"pipeline totals|business analytics|by stage", text)
        or re.search(r"overdue follow[- ]ups?.*prepare tasks|prepare tasks.*overdue", text)
    )


def _target(question: str, history: list[tuple[str, str]]) -> str:
    match = re.search(r"\b(?:about|for|with)\s+(.+)$", question.strip(), re.IGNORECASE)
    if match:
        value = re.split(
            r"[.?!]|\s+\b(?:and|including|then)\b", match.group(1), maxsplit=1, flags=re.IGNORECASE
        )[0]
        value = value.strip(" .?!,;:")
        if value and value.casefold() not in {"this customer", "that customer", "this", "that"}:
            value = re.sub(
                r"^(?:the\s+)?(?:customer|company|contact|lead)\s+", "", value, flags=re.IGNORECASE
            )
            return value[:200]
    for role, content in reversed(history):
        if role == "user" and content.strip():
            prior = _target(content, [])
            if prior:
                return prior
    return ""


def plan_structured_request(question: str, history: list[tuple[str, str]]) -> ExecutionPlan | None:
    """Recognize only the five bounded Stage 1.4 business journeys."""

    text = question.casefold()
    if not is_structured_journey(question):
        return None
    if re.search(r"\boverdue follow[- ]ups?.*prepare tasks|prepare tasks.*overdue", text):
        return validate_plan(
            ExecutionPlan(
                journey="approval_follow_up",
                requested_information=question[:500],
                requires_approval=True,
                read_only=False,
                steps=[
                    PlanStep(
                        step_id="prepare",
                        tool_name="prepare_follow_up_tasks",
                        arguments={"min_value": 25000, "limit": 8},
                        expected_output_type="proposals",
                        read_only=True,
                        requires_approval=True,
                    )
                ],
            )
        )
    if re.search(r"\b(opportunit\w*|pipeline|sales|prospects?|deals?)\b", text) and re.search(
        r"\bpriorit|require attention|high[- ]value|neglect|closest to closing|at risk",
        text,
    ):
        return validate_plan(
            ExecutionPlan(
                journey="sales_prioritization",
                requested_information=question[:500],
                steps=[
                    PlanStep(
                        step_id="prioritize",
                        tool_name="sales_prioritization",
                        expected_output_type="ranked_opportunities",
                        arguments={"limit": 8},
                    )
                ],
            )
        )
    if re.search(
        r"summar(?:y|ize|ise).*customer|everything important|"
        r"what has happened with|what'?s happened with|recent(?:ly)? with|"
        r"who is responsible for",
        text,
    ):
        target = _target(question, history)
        if not target:
            # "What has happened with Beacon Holdings recently?"
            match = re.search(
                r"\b(?:with|for|about)\s+(.+?)(?:\s+recently|\s+lately|[.?!]|$)",
                question.strip(),
                re.IGNORECASE,
            )
            if match:
                candidate = match.group(1).strip(" .?!,;:")
                candidate = re.sub(
                    r"^(?:the\s+)?(?:customer|company|contact|lead|account)\s+",
                    "",
                    candidate,
                    flags=re.IGNORECASE,
                )
                if candidate.casefold() not in {
                    "",
                    "this",
                    "that",
                    "this customer",
                    "that customer",
                    "customer",
                }:
                    target = candidate
        if not target:
            return ExecutionPlan(
                journey="customer_summary",
                requested_information=question[:500],
                clarification="Which company, contact, or lead should I summarize?",
            )
        kind = "company" if "company" in text else "contact" if "contact" in text else "company"
        if "lead" in text and "company" not in text:
            kind = "lead"
        return validate_plan(
            ExecutionPlan(
                journey="customer_summary",
                requested_information=question[:500],
                steps=[
                    PlanStep(
                        step_id="resolve",
                        tool_name="resolve_entity",
                        arguments={"kind": kind, "query": target[:200]},
                        expected_output_type="entity",
                    ),
                    PlanStep(
                        step_id="summarize",
                        tool_name="customer_summary",
                        arguments={"kind": kind, "query": target[:200]},
                        depends_on=["resolve"],
                        expected_output_type="customer_summary",
                    ),
                ],
            )
        )
    if re.search(r"why did .*workflow|workflow .*fail|workflow investigation", text):
        query = ""
        match = re.search(r"(?:workflow|onboarding)\s+([a-z0-9_-]+)", text)
        if match and match.group(1) not in {"fail", "failed", "failure", "investigation"}:
            query = match.group(1)
        return validate_plan(
            ExecutionPlan(
                journey="workflow_investigation",
                requested_information=question[:500],
                steps=[
                    PlanStep(
                        step_id="investigate",
                        tool_name="workflow_investigation",
                        arguments={"query": query, "days": 7, "limit": 8},
                        expected_output_type="workflow_failures",
                    )
                ],
            )
        )
    if re.search(r"pipeline totals|business analytics|by stage", text):
        return validate_plan(
            ExecutionPlan(
                journey="business_analytics",
                requested_information=question[:500],
                steps=[
                    PlanStep(
                        step_id="analytics",
                        tool_name="structured_business_analytics",
                        arguments={"days": 30},
                        expected_output_type="analytics",
                    )
                ],
            )
        )
    return None
