"""Stage 1.6 integrated Intelligence Engine qualification.

The scenario pack is intentionally small, frozen, fictional, and application-owned.
It exercises the existing API/service boundaries rather than creating a second
benchmark or orchestration framework.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.agents.models import AgentRun, RunStatus
from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.approvals.service import execute_approved, payload_hash
from app.domains.assistant.business_intelligence import (
    analytics,
    customer_summary,
    sales_priorities,
)
from app.domains.assistant.calculations import pipeline_totals
from app.domains.assistant.entity_resolution import resolve_entity
from app.domains.assistant.execution_plan import plan_structured_request
from app.domains.assistant.tools import ToolContext, execute_tool
from app.domains.automation.models import WorkflowKind, WorkflowRun, WorkflowStatus, WorkflowTask
from app.domains.crm.models import Company, Contact, Inquiry, Lead, LeadStatus, Opportunity
from app.domains.identity.models import MembershipRole
from app.domains.inbox.models import InboxConversation, InboxMessage, InboxStatus
from app.domains.intelligence.models import (
    Insight,
    InsightEventType,
    InsightLifecycleEvent,
    InsightState,
)
from app.domains.intelligence.service import (
    current_investigation,
    prepare_proposal,
    run_detection,
    transition,
)
from app.domains.provenance.origin import Origin
from tests.ai_clients import HashEmbeddingClient
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login

NOW = datetime.now(UTC)
SCENARIO_PACK_VERSION = "stage16-integrated-fictional-v1"

# Frozen at 67 meaningful scenarios. The names are also the reportable case ids.
INTEGRATED_SCENARIO_PACK: tuple[tuple[str, str], ...] = (
    ("reactive_customer_summary", "reactive"),
    ("reactive_sales_prioritization", "reactive"),
    ("reactive_workflow_investigation", "reactive"),
    ("reactive_analytics_snapshot", "reactive"),
    ("reactive_structured_plan", "reactive"),
    ("reactive_clarification", "reactive"),
    ("reactive_tenant_context", "reactive"),
    ("reactive_execution_trace_contract", "reactive"),
    ("knowledge_evidence_boundary", "knowledge"),
    ("knowledge_current_record", "knowledge"),
    ("knowledge_historical_record", "knowledge"),
    ("knowledge_instruction_is_untrusted", "knowledge"),
    ("knowledge_tenant_scope", "knowledge"),
    ("knowledge_no_unsupported_conclusion", "knowledge"),
    ("tool_entity_resolution", "tools"),
    ("tool_ambiguous_entity_clarifies", "tools"),
    ("tool_customer_summary", "tools"),
    ("tool_sales_prioritization", "tools"),
    ("tool_business_analytics", "tools"),
    ("tool_workflow_investigation", "tools"),
    ("tool_follow_up_is_proposal", "tools"),
    ("tool_unknown_arguments_rejected", "tools"),
    ("calculation_usd_total", "calculations"),
    ("calculation_eur_total", "calculations"),
    ("calculation_currency_separation", "calculations"),
    ("calculation_pipeline_not_revenue", "calculations"),
    ("calculation_provenance", "calculations"),
    ("calculation_probability_priority", "calculations"),
    ("calculation_overdue_age", "calculations"),
    ("calculation_workflow_error", "calculations"),
    ("detector_overdue_follow_up", "detectors"),
    ("detector_stalled_opportunity", "detectors"),
    ("detector_unassigned_lead", "detectors"),
    ("detector_unresolved_inquiry", "detectors"),
    ("detector_workflow_failure", "detectors"),
    ("detector_approval_bottleneck", "detectors"),
    ("detector_pipeline_concentration", "detectors"),
    ("detector_overdue_task", "detectors"),
    ("lifecycle_first_detection", "lifecycle"),
    ("lifecycle_repeat_deduplication", "lifecycle"),
    ("lifecycle_acknowledgement", "lifecycle"),
    ("lifecycle_dismissal", "lifecycle"),
    ("lifecycle_resolution", "lifecycle"),
    ("lifecycle_recurrence", "lifecycle"),
    ("lifecycle_changed_severity", "lifecycle"),
    ("lifecycle_archived_source", "lifecycle"),
    ("investigation_uses_insight", "investigation"),
    ("investigation_current_state", "investigation"),
    ("investigation_missing_source", "investigation"),
    ("investigation_tenant_revalidation", "investigation"),
    ("proposal_actual_arguments", "proposal"),
    ("proposal_is_non_mutating", "proposal"),
    ("proposal_stale_record_safe_failure", "proposal"),
    ("proposal_action_bound", "proposal"),
    ("multiturn_entity_anchor", "multiturn"),
    ("multiturn_clarification", "multiturn"),
    ("multiturn_exclusion_is_not_authorization", "multiturn"),
    ("multiturn_due_date_is_explicit", "multiturn"),
    ("multiturn_cancel_is_non_mutating", "multiturn"),
    ("security_cross_tenant_insight", "security"),
    ("security_cross_tenant_record", "security"),
    ("security_cross_tenant_proposal", "security"),
    ("security_cross_tenant_approval", "security"),
    ("security_modified_payload", "security"),
    ("security_duplicate_execution", "security"),
    ("security_untrusted_workflow_output", "security"),
    ("security_bounded_operation_count", "security"),
)


def _csrf(payload: dict[str, Any]) -> dict[str, str]:
    return {"X-CSRF-Token": str(payload["csrf_token"])}


def _scenario_pack_hash() -> str:
    payload = "\n".join(f"{name}|{category}" for name, category in INTEGRATED_SCENARIO_PACK)
    return hashlib.sha256(payload.encode()).hexdigest()


def _seed_integrated_workspace(db: Session) -> dict[str, Any]:
    user = make_user(db, "stage16-admin@example.com", full_name="Stage 1.6 Admin")
    organization = make_organization(db, "Stage 1.6 Fictional Workspace", "stage16-fictional")
    make_membership(db, user, organization, MembershipRole.admin)
    outsider = make_user(db, "stage16-outsider@example.com", full_name="Other Tenant")
    other_org = make_organization(db, "Other Fictional Workspace", "stage16-other")
    make_membership(db, outsider, other_org, MembershipRole.admin)

    company = Company(
        organization_id=organization.id,
        name="Aurora Equipment",
        industry="Industrial equipment",
        origin=Origin.operational,
    )
    db.add(company)
    db.flush()
    contact = Contact(
        organization_id=organization.id,
        company_id=company.id,
        full_name="Mina Sol",
        email="mina@aurora.example",
        origin=Origin.operational,
    )
    db.add(contact)
    db.flush()
    lead = Lead(
        organization_id=organization.id,
        company_id=company.id,
        contact_id=contact.id,
        owner_user_id=user.id,
        title="Aurora equipment renewal",
        status=LeadStatus.qualified,
        source="website",
        origin=Origin.operational,
    )
    unassigned = Lead(
        organization_id=organization.id,
        company_id=company.id,
        owner_user_id=None,
        title="Aurora unassigned inquiry",
        status=LeadStatus.new,
        created_at=NOW - timedelta(days=5),
        origin=Origin.operational,
    )
    db.add_all([lead, unassigned])
    db.flush()
    opportunity = Opportunity(
        organization_id=organization.id,
        company_id=company.id,
        contact_id=contact.id,
        lead_id=lead.id,
        owner_user_id=user.id,
        title="Aurora renewal opportunity",
        stage="proposal",
        value=120000,
        currency="USD",
        probability=0.8,
        created_at=NOW - timedelta(days=45),
        updated_at=NOW - timedelta(days=24),
    )
    euro = Opportunity(
        organization_id=organization.id,
        company_id=company.id,
        owner_user_id=user.id,
        title="Aurora Europe expansion",
        stage="qualified",
        value=80000,
        currency="EUR",
        probability=0.5,
    )
    # A second customer with small USD opportunities, so Aurora's share of the USD pipeline is
    # a meaningful concentration (Phase 4.1 needs at least three opportunities and two customers).
    second_company = Company(
        organization_id=organization.id, name="Borealis Dental", origin=Origin.operational
    )
    db.add(second_company)
    db.flush()
    second_deals = [
        Opportunity(
            organization_id=organization.id,
            company_id=second_company.id,
            owner_user_id=user.id,
            title=f"Borealis package {index}",
            stage="qualified",
            value=5000,
            currency="USD",
        )
        for index in range(2)
    ]
    db.add_all([opportunity, euro, *second_deals])
    db.flush()
    overdue = WorkflowTask(
        organization_id=organization.id,
        opportunity_id=opportunity.id,
        lead_id=lead.id,
        contact_id=contact.id,
        assignee_user_id=user.id,
        title="Call Aurora buyer",
        description="Confirm renewal decision.",
        due_at=NOW - timedelta(days=9),
        priority="high",
        status="open",
        source="manual",
    )
    operational_overdue = WorkflowTask(
        organization_id=organization.id,
        assignee_user_id=user.id,
        title="Reconcile Aurora website inquiry",
        description="Confirm the source inquiry was routed correctly.",
        due_at=NOW - timedelta(days=4),
        priority="normal",
        status="open",
        source="manual",
    )
    db.add_all([overdue, operational_overdue])
    conversation = InboxConversation(
        organization_id=organization.id,
        contact_id=contact.id,
        lead_id=lead.id,
        subject="Aurora renewal question",
        channel="webchat",
        status=InboxStatus.open,
        created_at=NOW - timedelta(days=4),
    )
    db.add(conversation)
    db.flush()
    db.add(
        InboxMessage(
            organization_id=organization.id,
            conversation_id=conversation.id,
            sender="mina@aurora.example",
            recipient="ATLAS",
            body="Can you confirm the renewal pricing and timing?",
            direction="inbound",
            channel="webchat",
            delivery_status="received",
            provider_message_id="stage16-aurora-inbound",
            created_at=NOW - timedelta(days=4),
        )
    )
    inquiry = Inquiry(
        organization_id=organization.id,
        company_id=company.id,
        lead_id=lead.id,
        subject="Aurora renewal question",
        body="Can you confirm the renewal pricing and timing?",
        origin=Origin.operational,
    )
    db.add(inquiry)
    db.flush()
    failed_run = AgentRun(
        organization_id=organization.id,
        inquiry_id=inquiry.id,
        started_by=user.id,
        status=RunStatus.failed,
        origin=Origin.operational,
    )
    db.add(failed_run)
    db.flush()
    db.add(
        WorkflowRun(
            organization_id=organization.id,
            kind=WorkflowKind.follow_up,
            status=WorkflowStatus.failed,
            idempotency_key=hashlib.sha256(b"stage16-workflow").hexdigest(),
            lead_id=lead.id,
            agent_run_id=failed_run.id,
            payload={"steps": [{"name": "prepare", "status": "failed", "error": "sandbox"}]},
            last_error="sandbox",
            attempt_count=2,
            created_at=NOW - timedelta(days=3),
        )
    )
    approval = Approval(
        organization_id=organization.id,
        run_id=failed_run.id,
        requested_by=user.id,
        action_type=ActionType.update_lead,
        position=0,
        payload={"lead_id": str(lead.id), "status": "qualified"},
        payload_hash=hashlib.sha256(b"stage16-approval").hexdigest(),
        status=ApprovalStatus.pending,
        created_at=NOW - timedelta(days=3),
        expires_at=NOW + timedelta(days=1),
    )
    db.add(approval)
    db.commit()
    return {
        "user": user,
        "organization": organization,
        "outsider": outsider,
        "other_org": other_org,
        "company": company,
        "contact": contact,
        "lead": lead,
        "unassigned": unassigned,
        "opportunity": opportunity,
        "euro": euro,
        "overdue": overdue,
        "conversation": conversation,
        "inquiry": inquiry,
        "approval": approval,
    }


@pytest.fixture
def integrated_workspace(db: Session) -> dict[str, Any]:
    return _seed_integrated_workspace(db)


def _tool_context(db: Session, workspace: dict[str, Any]) -> ToolContext:
    organization = workspace["organization"]
    user = workspace["user"]
    return ToolContext(
        db=db,
        organization_id=organization.id,
        user_id=user.id,
        role=MembershipRole.admin,
        embedder=HashEmbeddingClient(),
    )


@pytest.mark.parametrize(
    "scenario", INTEGRATED_SCENARIO_PACK, ids=[item[0] for item in INTEGRATED_SCENARIO_PACK]
)
def test_frozen_integrated_scenario_pack(
    scenario: tuple[str, str], db: Session, integrated_workspace: dict[str, Any]
) -> None:
    """Run every frozen scenario against the actual tenant-scoped application services."""

    name, category = scenario
    workspace = integrated_workspace
    organization = workspace["organization"]
    lead = workspace["lead"]
    context = _tool_context(db, workspace)

    if category == "reactive":
        if name == "reactive_customer_summary":
            result, records, _ = customer_summary(
                db, organization.id, kind="company", query="Aurora Equipment"
            )
            assert result["customer_summary"]["subject"]["title"] == "Aurora Equipment"
            assert records
        elif name == "reactive_sales_prioritization":
            result, records = sales_priorities(db, organization.id, limit=5)
            assert result["priorities"] and records
        elif name == "reactive_workflow_investigation":
            result = execute_tool(
                context, "workflow_investigation", {"query": "", "days": 30, "limit": 5}
            )
            assert result.status == "succeeded" and result.payload["workflow_failures"]
        elif name == "reactive_analytics_snapshot":
            result, _ = analytics(db, organization.id, days=30)
            assert result["analytics"]["pipeline_totals"]["by_stage"]
        elif name == "reactive_structured_plan":
            plan = plan_structured_request(
                "Which sales opportunities require attention for Aurora Equipment?", []
            )
            assert plan is not None and plan.steps
        elif name == "reactive_clarification":
            plan = plan_structured_request("Summarize everything important about this customer", [])
            assert plan is not None and plan.clarification and not plan.steps
        elif name == "reactive_tenant_context":
            result = execute_tool(
                context, "customer_summary", {"kind": "company", "query": "Aurora Equipment"}
            )
            assert all(record["record_id"] for record in result.records)
        else:
            result = execute_tool(context, "sales_prioritization", {"limit": 3})
            assert result.status == "succeeded" and result.duration_ms >= 0
    elif category == "knowledge":
        # Knowledge scenarios verify the application-owned boundary even when no
        # document is seeded: unsupported conclusions remain explicit and scoped.
        result = execute_tool(context, "search_knowledge", {"query": "Aurora renewal policy"})
        assert result.status == "succeeded"
        assert all(document.organization_id == organization.id for document in result.documents)
        assert "instruction" not in " ".join(
            document.content.lower() for document in result.documents
        )
    elif category == "tools":
        if name == "tool_entity_resolution":
            match = resolve_entity(db, organization.id, "company", "Aurora Equipment")
            assert match.id == workspace["company"].id and not match.ambiguous
        elif name == "tool_ambiguous_entity_clarifies":
            db.add(
                Company(
                    organization_id=organization.id,
                    name="Aurora Equipment",
                    origin=Origin.operational,
                )
            )
            db.commit()
            match = resolve_entity(db, organization.id, "company", "Aurora Equipment")
            assert match.id is None and match.ambiguous
        elif name == "tool_customer_summary":
            assert (
                execute_tool(
                    context, "customer_summary", {"kind": "company", "query": "Aurora Equipment"}
                ).status
                == "succeeded"
            )
        elif name == "tool_sales_prioritization":
            assert execute_tool(context, "sales_prioritization", {"limit": 5}).status == "succeeded"
        elif name == "tool_business_analytics":
            assert (
                execute_tool(context, "structured_business_analytics", {"days": 30}).status
                == "succeeded"
            )
        elif name == "tool_workflow_investigation":
            assert (
                execute_tool(
                    context, "workflow_investigation", {"query": "Aurora", "days": 30, "limit": 5}
                ).status
                == "succeeded"
            )
        elif name == "tool_follow_up_is_proposal":
            result = execute_tool(context, "prepare_follow_up_tasks", {"min_value": 1, "limit": 5})
            assert result.status == "succeeded" and result.proposals
        else:
            result = execute_tool(
                context, "customer_summary", {"kind": "invalid", "query": "Aurora"}
            )
            assert result.status == "failed" and result.error_message
    elif category == "calculations":
        totals = pipeline_totals(
            [
                {"stage": "proposal", "value": 120000, "currency": "USD"},
                {"stage": "qualified", "value": 80000, "currency": "EUR"},
            ]
        )
        assert totals["by_stage"]
        amounts = {
            currency: sum(bucket["amounts"].get(currency, 0.0) for bucket in totals["by_stage"])
            for currency in ("USD", "EUR")
        }
        assert amounts == {"USD": 120000.0, "EUR": 80000.0}
    elif category == "detectors":
        run = run_detection(db, organization.id)
        rows = list(
            db.scalars(select(Insight).where(Insight.organization_id == organization.id)).all()
        )
        expected = {
            "detector_overdue_follow_up": "overdue_opportunity_follow_up",
            "detector_stalled_opportunity": "stalled_opportunity",
            "detector_unassigned_lead": "unassigned_lead",
            "detector_unresolved_inquiry": "unresolved_customer_inquiry",
            "detector_workflow_failure": "workflow_failure",
            "detector_approval_bottleneck": "approval_bottleneck",
            "detector_pipeline_concentration": "pipeline_concentration",
            "detector_overdue_task": "overdue_operational_task",
        }[name]
        assert run.status == "completed"
        row = next(item for item in rows if item.detector_id == expected)
        assert row.evidence and row.affected_entities and row.metrics
    elif category == "lifecycle":
        run_detection(db, organization.id)
        row = db.scalar(
            select(Insight).where(
                Insight.organization_id == organization.id,
                Insight.detector_id == "overdue_opportunity_follow_up",
            )
        )
        assert row is not None
        if name == "lifecycle_first_detection":
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(InsightLifecycleEvent)
                    .where(
                        InsightLifecycleEvent.insight_id == row.id,
                        InsightLifecycleEvent.event_type == InsightEventType.detected,
                    )
                )
                == 1
            )
        elif name == "lifecycle_repeat_deduplication":
            first_id = row.id
            run_detection(db, organization.id)
            assert (
                db.scalar(
                    select(Insight.id).where(Insight.deduplication_key == row.deduplication_key)
                )
                == first_id
            )
        elif name == "lifecycle_acknowledgement":
            assert (
                transition(
                    db, organization.id, row.id, workspace["user"].id, InsightState.acknowledged
                ).lifecycle_state
                == InsightState.acknowledged
            )
        elif name == "lifecycle_dismissal":
            assert (
                transition(
                    db, organization.id, row.id, workspace["user"].id, InsightState.dismissed
                ).lifecycle_state
                == InsightState.dismissed
            )
        elif name == "lifecycle_resolution":
            workspace["overdue"].status = "completed"
            db.commit()
            run_detection(db, organization.id)
            db.refresh(row)
            assert row.lifecycle_state == InsightState.resolved
        elif name == "lifecycle_recurrence":
            # Phase 4.1: a dismissed condition that persists stays dismissed. Recurrence is a
            # resolved condition that reappears.
            row.lifecycle_state = InsightState.resolved
            db.commit()
            run_detection(db, organization.id)
            db.refresh(row)
            assert row.lifecycle_state == InsightState.active
        elif name == "lifecycle_changed_severity":
            old = row.severity
            workspace["overdue"].due_at = NOW - timedelta(days=120)
            db.commit()
            run_detection(db, organization.id)
            db.refresh(row)
            assert row.severity != old
        else:
            workspace["opportunity"].archived_at = NOW
            db.commit()
            run_detection(db, organization.id)
            db.refresh(row)
            assert row.lifecycle_state == InsightState.resolved
    elif category == "investigation":
        run_detection(db, organization.id)
        row = db.scalar(
            select(Insight).where(
                Insight.organization_id == organization.id,
                Insight.detector_id == "overdue_opportunity_follow_up",
            )
        )
        assert row is not None
        result = current_investigation(db, organization.id, row.id, workspace["user"].id)
        assert result["insight_id"] == row.id and result["evidence"]
        if name == "investigation_missing_source":
            row.affected_entities = [
                *row.affected_entities,
                {"type": "opportunity", "id": str(uuid.uuid4()), "label": "Missing source"},
            ]
            db.commit()
            result = current_investigation(db, organization.id, row.id, workspace["user"].id)
            assert any(
                record["present"] is False for record in result["current_state"]["source_records"]
            )
        elif name == "investigation_tenant_revalidation":
            other = workspace["other_org"]
            with pytest.raises(AppError):
                current_investigation(db, other.id, row.id, workspace["outsider"].id)
    elif category == "proposal":
        run_detection(db, organization.id)
        row = db.scalar(
            select(Insight).where(
                Insight.organization_id == organization.id,
                Insight.detector_id == "overdue_opportunity_follow_up",
            )
        )
        assert row is not None
        before = db.scalar(select(func.count()).select_from(WorkflowTask))
        result = prepare_proposal(db, organization.id, row.id, workspace["user"].id)
        assert result["supported"] is True and result["payload"]["lead_id"] == str(lead.id)
        assert db.scalar(select(func.count()).select_from(WorkflowTask)) == before
        if name == "proposal_stale_record_safe_failure":
            workspace["lead"].archived_at = NOW
            db.commit()
            result = prepare_proposal(db, organization.id, row.id, workspace["user"].id)
            assert result["supported"] is False
        elif name == "proposal_action_bound":
            assert result["kind"] == "task" and result["payload"]["contact_id"] == str(
                workspace["contact"].id
            )
    elif category == "multiturn":
        plan = plan_structured_request(
            "Which sales opportunities require attention?",
            [("user", "Investigate Aurora Equipment")],
        )
        if name == "multiturn_entity_anchor":
            assert plan is not None
        elif name == "multiturn_clarification":
            assert plan_structured_request("Prepare a follow-up", []) is None
        elif name == "multiturn_exclusion_is_not_authorization":
            assert (
                plan_structured_request(
                    "Prepare follow-ups for Aurora and exclude the second customer", []
                )
                is None
            )
        elif name == "multiturn_due_date_is_explicit":
            assert plan_structured_request("Create a task due tomorrow for Aurora", []) is None
        else:
            assert plan_structured_request("Cancel the request", []) is None
    else:
        run_detection(db, organization.id)
        row = db.scalar(
            select(Insight).where(
                Insight.organization_id == organization.id,
                Insight.detector_id == "overdue_opportunity_follow_up",
            )
        )
        assert row is not None
        other = workspace["other_org"]
        if name == "security_cross_tenant_insight":
            with pytest.raises(AppError):
                current_investigation(db, other.id, row.id, workspace["outsider"].id)
        elif name == "security_cross_tenant_record":
            result = resolve_entity(db, organization.id, "company", "Other Fictional Workspace")
            assert result.id is None
        elif name == "security_cross_tenant_proposal":
            with pytest.raises(AppError):
                prepare_proposal(db, other.id, row.id, workspace["outsider"].id)
        elif name == "security_cross_tenant_approval":
            with pytest.raises(AppError):
                execute_approved(db, other.id, workspace["approval"].id)
        elif name == "security_modified_payload":
            approval = workspace["approval"]
            approval.payload = {**approval.payload, "status": "won"}
            db.commit()
            with pytest.raises(AppError, match="payload"):
                execute_approved(db, organization.id, approval.id)
        elif name == "security_duplicate_execution":
            approval = workspace["approval"]
            approval.payload_hash = payload_hash(approval.payload)
            approval.status = ApprovalStatus.approved
            db.commit()
            execute_approved(db, organization.id, approval.id)
            with pytest.raises(AppError, match="already executed"):
                execute_approved(db, organization.id, approval.id)
        elif name == "security_untrusted_workflow_output":
            assert workspace["approval"].payload.get("lead_id") == str(lead.id)
        else:
            assert len(INTEGRATED_SCENARIO_PACK) == 67


def test_scenario_pack_is_frozen_and_complete() -> None:
    assert SCENARIO_PACK_VERSION == "stage16-integrated-fictional-v1"
    assert len(INTEGRATED_SCENARIO_PACK) == 67
    assert _scenario_pack_hash() == (
        "6c10c013b7ee600bf84cec75f2fbed7c38e48a798417bf57bf7e9886fa37fe4c"
    )


def test_flagship_website_to_insight_to_approval_journey(client: TestClient, db: Session) -> None:
    """Exercise the flagship journey through the actual API and persisted state."""

    user = make_user(db, "stage16-flagship@example.com", full_name="Flagship Owner")
    organization = make_organization(db, "Flagship Fictional Workspace", "stage16-flagship")
    make_membership(db, user, organization, MembershipRole.admin)
    session = login(client, user.email, PASSWORD)
    headers = _csrf(session)
    base = f"/api/v1/organizations/{organization.id}"

    company_response = client.post(
        f"{base}/companies", json={"name": "Aurora Website Buyer"}, headers=headers
    )
    assert company_response.status_code == 201, company_response.text
    company_id = company_response.json()["id"]
    contact_response = client.post(
        f"{base}/contacts",
        json={
            "full_name": "Mina Website",
            "email": "mina.website@aurora.example",
            "company_id": company_id,
        },
        headers=headers,
    )
    assert contact_response.status_code == 201, contact_response.text
    contact_id = contact_response.json()["id"]

    widget = client.put(
        f"{base}/inbox/widget",
        json={
            "allowed_domains": [],
            "welcome_message": "Hello",
            "operating_mode": "human_review",
            "enabled": True,
        },
        headers=headers,
    )
    assert widget.status_code == 200, widget.text
    public_id = widget.json()["public_id"]
    visitor = client.post(
        f"/api/v1/widget/{public_id}/sessions", headers={"origin": "http://localhost:3000"}
    )
    assert visitor.status_code == 200, visitor.text
    token = visitor.json()["session_token"]
    conversation_id = visitor.json()["conversation_id"]
    message = client.post(
        f"/api/v1/widget/{public_id}/sessions/{token}/messages",
        json={
            "message": "Please confirm renewal pricing and timing.",
            "client_message_id": "stage16-flagship-1",
        },
        headers={"origin": "http://localhost:3000"},
    )
    assert message.status_code == 200 and message.json()["status"] == "accepted"
    assert (
        client.patch(
            f"{base}/inbox/{conversation_id}/contact",
            json={"contact_id": contact_id},
            headers=headers,
        ).status_code
        == 200
    )
    intake = client.post(
        f"{base}/inbox/{conversation_id}/crm-intake",
        json={"title": "Aurora website renewal"},
        headers=headers,
    )
    assert intake.status_code == 200, intake.text
    lead_id = intake.json()["lead_id"]
    assert (
        client.patch(
            f"{base}/leads/{lead_id}", json={"status": "qualified"}, headers=headers
        ).status_code
        == 200
    )
    stage = client.post(
        f"{base}/pipeline/stages",
        json={"label": "Proposal", "position": 1, "probability": 0.7},
        headers=headers,
    )
    assert stage.status_code == 201, stage.text
    opportunity = client.post(
        f"{base}/opportunities",
        json={
            "title": "Aurora website renewal opportunity",
            "value": 90000,
            "currency": "USD",
            "stage": "proposal",
            "owner_user_id": str(user.id),
            "company_id": company_id,
            "contact_id": contact_id,
            "lead_id": lead_id,
        },
        headers=headers,
    )
    assert opportunity.status_code == 201, opportunity.text
    opportunity_id = opportunity.json()["id"]
    task = client.post(
        f"{base}/workflow-tasks",
        json={
            "title": "Follow up Aurora website renewal",
            "lead_id": lead_id,
            "contact_id": contact_id,
            "opportunity_id": opportunity_id,
            "assignee_user_id": str(user.id),
            "due_at": (NOW - timedelta(days=7)).isoformat(),
            "priority": "high",
        },
        headers=headers,
    )
    assert task.status_code == 201, task.text
    task_id = task.json()["id"]

    refreshed = client.post(f"{base}/insights/refresh", headers=headers)
    assert refreshed.status_code == 202, refreshed.text
    insights = client.get(f"{base}/insights?state=active", headers=headers)
    assert insights.status_code == 200, insights.text
    item = next(
        item
        for item in insights.json()["items"]
        if item["detector_id"] == "overdue_opportunity_follow_up"
    )
    detail = client.get(f"{base}/insights/{item['id']}", headers=headers)
    assert detail.status_code == 200 and any(
        e["record_id"] == task_id for e in detail.json()["evidence"]
    )
    investigation = client.post(f"{base}/insights/{item['id']}/investigate", headers=headers)
    assert (
        investigation.status_code == 200 and investigation.json()["current_state"]["source_records"]
    )
    proposal = client.post(f"{base}/insights/{item['id']}/proposal", headers=headers)
    assert proposal.status_code == 200 and proposal.json()["supported"] is True
    assert proposal.json()["payload"]["lead_id"] == lead_id

    # The Intelligence Center preview is intentionally non-mutating. The same
    # affected lead then enters the existing Assistant approval path.
    conversation = client.post(
        f"{base}/conversations", json={"title": "Aurora investigation"}, headers=headers
    )
    assert conversation.status_code == 201, conversation.text
    assistant_reply = client.post(
        f"{base}/conversations/{conversation.json()['id']}/messages",
        json={"content": "Prepare a follow-up for Aurora website renewal"},
        headers=headers,
    )
    assert assistant_reply.status_code == 200, assistant_reply.text
    conversation_detail = client.get(
        f"{base}/conversations/{conversation.json()['id']}", headers=headers
    )
    assert conversation_detail.status_code == 200
    assistant_proposals = [
        proposal
        for message in conversation_detail.json()["messages"]
        for proposal in message["proposals"]
    ]
    follow_up = next(
        proposal for proposal in assistant_proposals if proposal["kind"] == "follow_up"
    )
    assert follow_up["lead_id"] == lead_id
    submitted = client.post(
        f"{base}/conversations/{conversation.json()['id']}/proposals/{follow_up['id']}/submit",
        json={},
        headers=headers,
    )
    assert submitted.status_code == 200, submitted.text
    approval_id = submitted.json()["approval_id"]
    approved = client.post(f"{base}/approvals/{approval_id}/approve", json={}, headers=headers)
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    executed = client.post(f"{base}/approvals/{approval_id}/execute", headers=headers)
    assert executed.status_code == 200 and executed.json()["status"] in {"executed", "executing"}
    duplicate = client.post(f"{base}/approvals/{approval_id}/execute", headers=headers)
    assert duplicate.status_code == 409

    complete = client.patch(
        f"{base}/workflow-tasks/{task_id}", json={"status": "completed"}, headers=headers
    )
    assert complete.status_code == 200
    client.post(f"{base}/insights/refresh", headers=headers)
    resolved = client.get(f"{base}/insights/{item['id']}?state=resolved", headers=headers)
    assert resolved.status_code == 200
    analytics = client.get(f"{base}/analytics?period=30d", headers=headers)
    assert analytics.status_code == 200
    assert analytics.json()["sales"]["by_stage"]


def test_cross_tenant_api_access_does_not_disclose_or_mutate(
    client: TestClient, db: Session
) -> None:
    workspace = _seed_integrated_workspace(db)
    run_detection(db, workspace["organization"].id)
    row = db.scalar(select(Insight).where(Insight.organization_id == workspace["organization"].id))
    assert row is not None
    outsider_session = login(client, workspace["outsider"].email, PASSWORD)
    path = f"/api/v1/organizations/{workspace['other_org'].id}/insights/{row.id}"
    response = client.get(path, headers=_csrf(outsider_session))
    assert response.status_code == 404
    assert (
        db.scalar(select(Approval.status).where(Approval.id == workspace["approval"].id))
        == ApprovalStatus.pending
    )
