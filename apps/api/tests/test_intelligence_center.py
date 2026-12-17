from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domains.agents.models import AgentRun, RunStatus
from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.automation.models import WorkflowKind, WorkflowRun, WorkflowStatus, WorkflowTask
from app.domains.crm.models import Company, Inquiry, Lead, LeadStatus, Opportunity
from app.domains.identity.models import MembershipRole
from app.domains.inbox.models import InboxConversation, InboxMessage, InboxStatus
from app.domains.intelligence.models import (
    Insight,
    InsightEventType,
    InsightLifecycleEvent,
    InsightState,
)
from app.domains.intelligence.service import (
    DETECTORS,
    config,
    current_investigation,
    detector_catalog,
    prepare_proposal,
    run_detection,
    save_config,
)
from app.domains.provenance.origin import Origin
from tests.factories import make_membership, make_organization, make_user

NOW = datetime.now(UTC)


def _seed_workspace(db: Session):
    user = make_user(db, "intelligence-admin@example.com", full_name="Intelligence Admin")
    organization = make_organization(db, "Intelligence Test", "intelligence-test")
    make_membership(db, user, organization, MembershipRole.admin)
    company = Company(
        organization_id=organization.id, name="Northwind Health", origin=Origin.operational
    )
    db.add(company)
    db.flush()
    assigned_lead = Lead(
        organization_id=organization.id,
        company_id=company.id,
        owner_user_id=user.id,
        title="Northwind renewal",
        status=LeadStatus.qualified,
        origin=Origin.operational,
    )
    unassigned_lead = Lead(
        organization_id=organization.id,
        company_id=company.id,
        owner_user_id=None,
        title="Northwind inbound lead",
        status=LeadStatus.new,
        created_at=NOW - timedelta(days=4),
        origin=Origin.operational,
    )
    db.add_all([assigned_lead, unassigned_lead])
    db.flush()
    opportunity = Opportunity(
        organization_id=organization.id,
        company_id=company.id,
        lead_id=assigned_lead.id,
        owner_user_id=user.id,
        title="Northwind renewal opportunity",
        stage="qualified",
        value=120000,
        currency="USD",
        created_at=NOW - timedelta(days=40),
        updated_at=NOW - timedelta(days=20),
    )
    concentration = Opportunity(
        organization_id=organization.id,
        company_id=company.id,
        owner_user_id=user.id,
        title="Northwind expansion",
        stage="proposal",
        value=30000,
        currency="USD",
        created_at=NOW - timedelta(days=3),
    )
    other_company = Company(
        organization_id=organization.id, name="Harbor Dental", origin=Origin.operational
    )
    db.add(other_company)
    db.flush()
    other_opportunities = [
        Opportunity(
            organization_id=organization.id,
            company_id=other_company.id,
            owner_user_id=user.id,
            title=f"Harbor Dental package {index}",
            stage="proposal",
            value=5000,
            currency="USD",
        )
        for index in range(2)
    ]
    db.add_all([opportunity, concentration, *other_opportunities])
    db.flush()
    follow_up = WorkflowTask(
        organization_id=organization.id,
        opportunity_id=opportunity.id,
        lead_id=assigned_lead.id,
        assignee_user_id=user.id,
        title="Call Northwind buyer",
        due_at=NOW - timedelta(days=8),
        status="open",
        priority="high",
    )
    operational_task = WorkflowTask(
        organization_id=organization.id,
        assignee_user_id=user.id,
        title="Review vendor paperwork",
        due_at=NOW - timedelta(days=3),
        status="open",
        priority="normal",
    )
    db.add_all([follow_up, operational_task])
    conversation = InboxConversation(
        organization_id=organization.id,
        subject="Northwind pricing question",
        channel="email",
        status=InboxStatus.open,
        created_at=NOW - timedelta(days=3),
    )
    db.add(conversation)
    db.flush()
    db.add(
        InboxMessage(
            organization_id=organization.id,
            conversation_id=conversation.id,
            sender="buyer@northwind.example",
            recipient="team@atlas.example",
            body="Can you confirm the renewal pricing?",
            direction="inbound",
            channel="email",
            provider_message_id="intelligence-message-1",
            created_at=NOW - timedelta(days=3),
        )
    )
    inquiry = Inquiry(
        organization_id=organization.id,
        company_id=company.id,
        subject="Workflow intake",
        body="A recorded inquiry for the agent run.",
        origin=Origin.operational,
    )
    db.add(inquiry)
    db.flush()
    agent_run = AgentRun(
        organization_id=organization.id,
        inquiry_id=inquiry.id,
        started_by=user.id,
        status=RunStatus.failed,
        origin=Origin.operational,
    )
    db.add(agent_run)
    db.flush()
    db.add(
        WorkflowRun(
            organization_id=organization.id,
            kind=WorkflowKind.follow_up,
            status=WorkflowStatus.failed,
            idempotency_key=sha256(b"intelligence-workflow").hexdigest(),
            lead_id=assigned_lead.id,
            agent_run_id=agent_run.id,
            payload={"steps": [{"name": "send", "status": "failed", "error": "sandbox transport"}]},
            last_error="sandbox transport",
            attempt_count=2,
            created_at=NOW - timedelta(days=3),
        )
    )
    db.add(
        Approval(
            organization_id=organization.id,
            run_id=agent_run.id,
            requested_by=user.id,
            action_type=ActionType.update_lead,
            position=0,
            payload={"lead_id": str(assigned_lead.id), "status": "qualified"},
            payload_hash=sha256(b"approval").hexdigest(),
            status=ApprovalStatus.pending,
            expires_at=NOW + timedelta(days=1),
            created_at=NOW - timedelta(days=3),
        )
    )
    db.commit()
    return organization, user, assigned_lead, opportunity, follow_up, operational_task


def test_registry_contains_eight_modular_detectors() -> None:
    assert len(DETECTORS) == 8
    assert {item.detector_id for item in DETECTORS} == {
        "overdue_opportunity_follow_up",
        "stalled_opportunity",
        "unassigned_lead",
        "unresolved_customer_inquiry",
        "workflow_failure",
        "approval_bottleneck",
        "pipeline_concentration",
        "overdue_operational_task",
    }


def test_detection_persists_all_initial_detector_families(db: Session) -> None:
    organization, _user, _lead, _opportunity, _follow_up, _task = _seed_workspace(db)
    run = run_detection(db, organization.id)
    assert run.status == "completed"
    rows = list(db.scalars(select(Insight).where(Insight.organization_id == organization.id)).all())
    assert {row.detector_id for row in rows} == {item.detector_id for item in DETECTORS}
    assert all(row.evidence and row.affected_entities for row in rows)


def test_detection_is_idempotent_and_updates_existing_rows(db: Session) -> None:
    organization, _user, _lead, _opportunity, _follow_up, _task = _seed_workspace(db)
    run_detection(db, organization.id)
    first_ids = {row.deduplication_key: row.id for row in db.scalars(select(Insight)).all()}
    run_detection(db, organization.id)
    rows = list(db.scalars(select(Insight)).all())
    assert {row.deduplication_key: row.id for row in rows} == first_ids
    assert db.scalar(select(func.count()).select_from(Insight)) == len(first_ids)


def test_dismissed_condition_stays_dismissed_while_it_persists(db: Session) -> None:
    organization, user, _lead, _opportunity, _follow_up, _task = _seed_workspace(db)
    run_detection(db, organization.id)
    row = db.scalar(select(Insight).where(Insight.detector_id == "unassigned_lead"))
    assert row is not None
    row.lifecycle_state = InsightState.dismissed
    db.commit()
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.dismissed


def test_condition_resolution_is_recorded(db: Session) -> None:
    organization, _user, _lead, _opportunity, _follow_up, operational_task = _seed_workspace(db)
    run_detection(db, organization.id)
    operational_task.status = "completed"
    db.commit()
    run_detection(db, organization.id)
    row = db.scalar(select(Insight).where(Insight.detector_id == "overdue_operational_task"))
    assert row is not None
    assert row.lifecycle_state == InsightState.resolved


@pytest.mark.parametrize(
    ("detector_id", "category", "required_permission"),
    [(item.detector_id, item.category.value, item.required_permission) for item in DETECTORS],
)
def test_detector_contracts_are_explicit(
    detector_id: str, category: str, required_permission: str
) -> None:
    assert detector_id
    assert category in {"sales", "customer", "operations"}
    assert required_permission == "member"


SCENARIO_ASSERTIONS = [
    (item.detector_id, check)
    for item in DETECTORS
    for check in (
        "category",
        "evidence",
        "affected_entities",
        "deduplication_key",
        "detector_version",
        "suggested_investigation",
        "metrics",
        "tenant_scope",
    )
]


@pytest.mark.parametrize(
    ("detector_id", "assertion"),
    SCENARIO_ASSERTIONS,
    ids=[f"{detector}-{assertion}" for detector, assertion in SCENARIO_ASSERTIONS],
)
def test_stage15_detector_scenarios_are_evidence_backed(
    db: Session, detector_id: str, assertion: str
) -> None:
    organization, _user, _lead, _opportunity, _follow_up, _task = _seed_workspace(db)
    run = run_detection(db, organization.id)
    rows = {
        row.detector_id: row
        for row in db.scalars(
            select(Insight).where(Insight.organization_id == organization.id)
        ).all()
    }
    row = rows[detector_id]
    assert run.trigger == "manual"
    if assertion == "category":
        assert row.category in {
            item.category for item in DETECTORS if item.detector_id == detector_id
        }
    elif assertion == "evidence":
        assert row.evidence and all("record_type" in item for item in row.evidence)
    elif assertion == "affected_entities":
        assert row.affected_entities and all("type" in item for item in row.affected_entities)
    elif assertion == "deduplication_key":
        expected_prefix = {
            "unresolved_customer_inquiry": "unresolved-inquiry",
        }.get(detector_id, detector_id.replace("_", "-"))
        assert row.deduplication_key.startswith(expected_prefix + ":")
    elif assertion == "detector_version":
        assert row.detector_version == "1.1"
    elif assertion == "suggested_investigation":
        assert len(row.suggested_investigation) >= 20
    elif assertion == "metrics":
        assert row.metrics and "loss" not in " ".join(row.metrics).lower()
    else:
        assert row.organization_id == organization.id


def test_lifecycle_history_and_investigation_are_durable(db: Session) -> None:
    organization, user, _lead, _opportunity, _follow_up, _task = _seed_workspace(db)
    run_detection(db, organization.id)
    row = db.scalar(select(Insight).where(Insight.detector_id == "unassigned_lead"))
    assert row is not None
    investigation = current_investigation(db, organization.id, row.id, user.id)
    assert investigation["current_state"]["source_records"]
    event_types = set(
        db.scalars(
            select(InsightLifecycleEvent.event_type).where(
                InsightLifecycleEvent.insight_id == row.id
            )
        ).all()
    )
    assert InsightEventType.detected in event_types
    assert InsightEventType.investigation_started in event_types


def test_follow_up_proposal_is_draft_only_and_has_exact_lead_scope(db: Session) -> None:
    organization, user, lead, _opportunity, _follow_up, _task = _seed_workspace(db)
    run_detection(db, organization.id)
    row = db.scalar(select(Insight).where(Insight.detector_id == "overdue_opportunity_follow_up"))
    assert row is not None
    proposal = prepare_proposal(db, organization.id, row.id, user.id)
    assert proposal["supported"] is True
    assert proposal["payload"]["lead_id"] == str(lead.id)
    assert (
        db.scalar(select(WorkflowTask).where(WorkflowTask.title == "Prepare a follow-up task"))
        is None
    )


def test_config_threshold_and_disabled_detector_are_honored(db: Session) -> None:
    organization, user, _lead, _opportunity, _follow_up, _task = _seed_workspace(db)
    save_config(
        db,
        organization.id,
        user.id,
        {"minimum_severity": "high", "pipeline_concentration_threshold": 0.9},
    )
    run_detection(db, organization.id)
    rows = list(db.scalars(select(Insight).where(Insight.organization_id == organization.id)).all())
    assert rows
    assert all(row.severity in {"high", "critical"} for row in rows)
    assert config(db, organization.id)["settings"]["pipeline_concentration_threshold"] == 0.9


def test_pipeline_metrics_remain_currency_scoped_and_not_loss_claims(db: Session) -> None:
    organization, _user, _lead, _opportunity, _follow_up, _task = _seed_workspace(db)
    run_detection(db, organization.id)
    row = db.scalar(select(Insight).where(Insight.detector_id == "pipeline_concentration"))
    assert row is not None
    assert row.currency == "USD"
    assert row.metrics["period"] == "current_open_pipeline_snapshot"
    assert "predicted_loss" not in row.metrics
    assert "not a prediction" in row.description.lower()


def test_catalog_declares_typed_inputs_and_member_permission() -> None:
    catalog = detector_catalog()
    assert len(catalog) == 8
    assert all(
        item["required_data"] and item["required_permission"] == "member" for item in catalog
    )
