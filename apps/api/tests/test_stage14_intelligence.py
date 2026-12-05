from __future__ import annotations

from unittest.mock import Mock

import pytest

from app.domains.assistant import orchestrator
from app.domains.assistant.calculations import pipeline_totals
from app.domains.assistant.execution_plan import ExecutionPlan, PlanStep, plan_structured_request
from app.domains.assistant.stage14_evaluation import evaluate_frozen_cases
from app.domains.assistant.tools import ToolContext, ToolOutcome, execute_tool, registry
from app.domains.automation.models import WorkflowTask
from app.domains.crm.models import Company, Contact, Lead, LeadStatus, Opportunity
from app.domains.identity.models import MembershipRole
from app.integrations.language import _tool_result
from tests.ai_clients import HashEmbeddingClient
from tests.factories import make_membership, make_organization, make_user


def test_frozen_stage14_scenarios_are_all_planned() -> None:
    result = evaluate_frozen_cases()
    assert result["scenario_count"] == 40
    assert result["passed"] == 40
    assert result["failed"] == 0


def test_plan_rejects_cycles_and_unknown_tools() -> None:
    with pytest.raises(ValueError, match="acyclic"):
        ExecutionPlan(
            journey="test",
            steps=[
                PlanStep(step_id="one", tool_name="list_companies", depends_on=["two"]),
                PlanStep(step_id="two", tool_name="list_contacts", depends_on=["one"]),
            ],
        )
    with pytest.raises(ValueError, match="unknown tool"):
        from app.domains.assistant.execution_plan import validate_plan

        validate_plan(
            ExecutionPlan(
                journey="test", steps=[PlanStep(step_id="one", tool_name="not_registered")]
            )
        )


def test_registry_has_one_typed_entry_for_each_stage14_capability() -> None:
    specs = registry()
    for name in (
        "resolve_entity",
        "customer_summary",
        "sales_prioritization",
        "structured_business_analytics",
        "workflow_investigation",
        "prepare_follow_up_tasks",
    ):
        assert name in specs
        assert specs[name].arguments_model is not None
        assert specs[name].timeout_ms > 0


def test_calculation_never_converts_between_currencies() -> None:
    result = pipeline_totals(
        [
            {"stage": "proposal", "value": 100, "currency": "USD"},
            {"stage": "proposal", "value": 200, "currency": "EUR"},
        ]
    )
    assert result["by_stage"] == [
        {"stage": "proposal", "count": 2, "amounts": {"USD": 100.0, "EUR": 200.0}}
    ]


def test_provider_result_records_finish_and_reasoning_usage() -> None:
    result = _tool_result(
        {
            "choices": [
                {"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": []}}
            ],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 4,
                "completion_tokens_details": {"reasoning_tokens": 2},
            },
        }
    )
    assert result.finish_reason == "tool_calls"
    assert result.reasoning_tokens == 2


def test_structured_customer_request_without_target_clarifies_without_tools() -> None:
    plan = plan_structured_request("Summarize everything important about this customer", [])
    assert plan is not None
    assert plan.clarification
    assert plan.steps == []


def test_database_journeys_are_tenant_scoped_and_proposals_do_not_mutate(
    db,  # type: ignore[no-untyped-def]
) -> None:
    user = make_user(db, "stage14@example.com", full_name="Stage Fourteen")
    organization = make_organization(db, "Fictional Stage 14", "fictional-stage-14")
    make_membership(db, user, organization, MembershipRole.admin)
    company = Company(organization_id=organization.id, name="Acme Logistics", industry="Freight")
    db.add(company)
    db.flush()
    contact = Contact(
        organization_id=organization.id,
        company_id=company.id,
        full_name="Riley Chen",
        email="riley@acme.example",
    )
    db.add(contact)
    db.flush()
    lead = Lead(
        organization_id=organization.id,
        company_id=company.id,
        contact_id=contact.id,
        owner_user_id=user.id,
        title="Acme renewal",
        status=LeadStatus.qualified,
    )
    db.add(lead)
    db.flush()
    db.add(
        Opportunity(
            organization_id=organization.id,
            title="Acme renewal",
            value=120000,
            currency="USD",
            probability=0.8,
            owner_user_id=user.id,
            company_id=company.id,
            contact_id=contact.id,
            lead_id=lead.id,
            stage="proposal",
        )
    )
    db.add(
        WorkflowTask(
            organization_id=organization.id,
            title="Call Acme",
            opportunity_id=None,
            lead_id=lead.id,
            contact_id=contact.id,
            assignee_user_id=user.id,
            status="open",
            priority="high",
            source="manual",
        )
    )
    db.commit()
    context = ToolContext(
        db=db,
        organization_id=organization.id,
        user_id=user.id,
        role=MembershipRole.admin,
        embedder=HashEmbeddingClient(),
    )

    summary = execute_tool(
        context, "customer_summary", {"kind": "company", "query": "Acme Logistics"}
    )
    priorities = execute_tool(context, "sales_prioritization", {"limit": 8})
    before_tasks = db.query(WorkflowTask).count()
    proposals = execute_tool(context, "prepare_follow_up_tasks", {"min_value": 100000, "limit": 8})
    after_tasks = db.query(WorkflowTask).count()

    assert summary.status == "succeeded"
    assert summary.payload["customer_summary"]["subject"]["title"] == "Acme Logistics"
    assert priorities.payload["priorities"][0]["title"] == "Acme renewal"
    assert proposals.proposals
    assert before_tasks == after_tasks


@pytest.mark.parametrize("resolved", [True, False])
def test_plan_uses_resolved_id_and_preserves_independent_steps(
    monkeypatch: pytest.MonkeyPatch, resolved: bool
) -> None:
    lookup = {"kind": "company", "query": "Acme"}
    record_id = "79df1b32-0884-4991-b69c-fbd788af63c5"
    plan = ExecutionPlan(
        journey="test",
        steps=[
            PlanStep(step_id="resolve", tool_name="resolve_entity", arguments=lookup),
            PlanStep(
                step_id="summary",
                tool_name="customer_summary",
                arguments=lookup,
                depends_on=["resolve"],
            ),
            PlanStep(step_id="independent", tool_name="list_companies"),
        ],
    )
    called = []

    def run(_db, _execution, _context, tool, arguments):
        called.append((tool, arguments))
        outcome = ToolOutcome(tool, arguments, "succeeded", 0)
        if tool == "resolve_entity":
            outcome.payload = {"resolved": resolved}
            outcome.records = [{"record_id": record_id}] if resolved else []
        return outcome

    monkeypatch.setattr(orchestrator, "_run_one", run)
    monkeypatch.setattr(orchestrator.executions, "add_step", Mock())
    outcomes = orchestrator._run_execution_plan(Mock(), Mock(), Mock(), plan)

    assert called[:2] == [("resolve_entity", lookup), ("list_companies", {})]
    if resolved:
        assert called[2] == ("customer_summary", {"kind": "company", "query": record_id})
    else:
        assert len(called) == 2
        assert outcomes[-1].status == "recovered"
