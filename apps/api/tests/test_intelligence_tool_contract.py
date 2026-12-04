"""Regression: authorized tools required by the held-out CRM contract."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.domains.assistant.planner import plan_request
from app.domains.assistant.tools import ToolContext, execute_tool, registry
from app.domains.crm.models import Lead, LeadStatus
from app.domains.evaluation.fact_match import statement_covers
from app.domains.evaluation.phase2a.metrics import score_case
from app.domains.evaluation.phase2a.models import EvalCase, Evidence, Observation
from app.domains.identity.models import MembershipRole
from tests.ai_clients import HashEmbeddingClient
from tests.factories import make_membership, make_organization, make_user


def test_get_lead_and_propose_follow_up_are_authorized() -> None:
    tools = registry()
    assert "get_lead" in tools
    assert "propose_follow_up" in tools
    assert tools["propose_follow_up"].approval_required is True
    assert tools["get_lead"].approval_required is False


def test_planner_selects_get_lead_for_named_lead_summary() -> None:
    decision = plan_request("Summarize the Willow Creek overflow lead.", [])
    assert decision.tools
    assert decision.tools[0][0] == "get_lead"
    assert "willow creek" in decision.tools[0][1]["lead_name"]


def test_planner_selects_propose_follow_up_for_draft() -> None:
    decision = plan_request("Draft a follow-up email for Birch Point retrofit.", [])
    assert decision.tools
    assert decision.tools[0][0] == "propose_follow_up"


def test_planner_composes_get_lead_with_knowledge() -> None:
    decision = plan_request(
        "Compare Willow Creek timing with inbound booking rules.",
        [],
    )
    names = [name for name, _arguments in decision.tools]
    assert "get_lead" in names
    assert "search_knowledge" in names
    assert "willow creek" in decision.tools[0][1].get("lead_name", "")


def test_planner_resolves_capacity_follow_up_from_prior() -> None:
    history = [("user", "Where is the Northwind Harbor Lane cross-dock?")]
    decision = plan_request("How many can it hold?", history)
    assert decision.general is False
    assert decision.tools
    assert decision.tools[0][0] == "search_knowledge"


def test_unassigned_qualified_lead_filter_runs_inside_the_workspace(db: Session) -> None:
    user = make_user(db, "lead-filter@example.test")
    org = make_organization(db, "Intelligence Test", "intelligence-filter")
    other = make_organization(db, "Other Test", "intelligence-filter-other")
    make_membership(db, user, org, MembershipRole.admin)
    db.add_all(
        [
            Lead(organization_id=org.id, title="Qualified unassigned", status=LeadStatus.qualified),
            Lead(
                organization_id=org.id,
                title="Qualified assigned",
                status=LeadStatus.qualified,
                owner_user_id=user.id,
            ),
            Lead(organization_id=org.id, title="New unassigned", status=LeadStatus.new),
            Lead(organization_id=other.id, title="Other qualified", status=LeadStatus.qualified),
        ]
    )
    db.commit()
    plan = plan_request("Which qualified leads are unassigned?", [])
    assert len(plan.tools) == 1
    name, arguments = plan.tools[0]
    assert name == "list_leads"
    ctx = ToolContext(db, org.id, user.id, MembershipRole.admin, HashEmbeddingClient())

    outcome = execute_tool(ctx, name, arguments)

    assert outcome.status == "succeeded"
    assert [row["title"] for row in outcome.payload["leads"]] == ["Qualified unassigned"]


def test_statement_covers_scores_equivalent_wording() -> None:
    assert statement_covers("26 pounds", "The weekly rate is 26 pound per pallet.")
    case = EvalCase(
        case_id="t-1",
        split="development",
        category="single_document_knowledge",
        request="rate?",
        evidence_ids=("nw-rate-current",),
        expected_facts=("26 pounds",),
        forbidden_facts=(),
        expected_intent="grounded",
        expected_tools=(),
        expected_entities=(),
        conversation=(),
        answerable=True,
        requires_approval=False,
        tenant_id="primary",
        forbidden_tenant_ids=(),
        acceptable_tool_paths=(),
    )
    observation = Observation(
        case_id="t-1",
        retrieved_ids=["nw-rate-current"],
        retrieval_candidates=["nw-rate-current"],
        cited_ids=["nw-rate-current"],
        answer="The weekly rate is 26 pound per pallet.",
        predicted_intent="grounded",
        selected_tools=["search_knowledge"],
        resolved_entities=[],
    )
    evidence = {
        "nw-rate-current": Evidence(
            evidence_id="nw-rate-current",
            title="Northwind rate card FY2026",
            text="26 pounds per pallet per week",
            tenant_id="primary",
        )
    }
    score = score_case(case, observation, evidence)
    assert score.factual_accuracy == 1.0
