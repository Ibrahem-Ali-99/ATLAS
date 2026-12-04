"""Regression: authorized tools required by the held-out CRM contract."""

from __future__ import annotations

from app.domains.assistant.planner import plan_request
from app.domains.assistant.tools import registry
from app.domains.evaluation.fact_match import statement_covers
from app.domains.evaluation.phase2a.metrics import score_case
from app.domains.evaluation.phase2a.models import EvalCase, Evidence, Observation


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
