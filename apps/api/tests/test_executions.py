"""The unified execution view: state mapping, tenancy, authorization and paging."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core.database import engine
from app.domains.agents.models import AgentRun, RunStatus
from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.approvals.service import payload_hash
from app.domains.automation.models import (
    StudioRunStatus,
    WorkflowKind,
    WorkflowRun,
    WorkflowStatus,
)
from app.domains.automation.runtime import create_run
from app.domains.crm import service as crm
from app.domains.executions.schemas import ExecutionSource, ExecutionState
from app.domains.executions.service import ExecutionFilter, list_executions
from app.domains.identity.models import MembershipRole
from app.domains.intelligence.models import Insight, InsightState
from app.domains.intelligence.service import run_detection
from app.domains.provenance.origin import Origin
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_automation_studio_runtime import _active_workflow, linear


def _workspace(db: Session):
    token = uuid.uuid4().hex[:8]
    org = make_organization(db, "Execution Workspace", f"exec-{token}")
    actor = make_user(db, f"exec-{token}@example.com")
    make_membership(db, actor, org, MembershipRole.admin)
    return org, actor


def _requested_action(
    db: Session, org, actor, status: ApprovalStatus, run_status=RunStatus.awaiting_approval
) -> AgentRun:
    inquiry = crm.create_inquiry(db, org.id, {"subject": "Quote", "body": "Storage"})
    run = AgentRun(
        organization_id=org.id,
        inquiry_id=inquiry.id,
        started_by=actor.id,
        status=run_status,
        origin=Origin.evaluation,
    )
    db.add(run)
    db.flush()
    db.add(
        Approval(
            organization_id=org.id,
            run_id=run.id,
            requested_by=actor.id,
            action_type=ActionType.create_lead,
            position=0,
            payload={},
            payload_hash=payload_hash({}),
            origin=Origin.evaluation,
            status=status,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
    )
    db.commit()
    return run


def _studio_run(db: Session, org, actor):
    workflow = _active_workflow(db, org, actor, linear(task=True))
    return create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input={},
        idempotency_key=uuid.uuid4().hex,
        authorization_principal="manual_user",
        execute=True,
    )


def _page(db: Session, org, **filters):
    return list_executions(db, org.id, ExecutionFilter(**filters), page=1, page_size=20)


def test_approval_state_decides_what_a_requested_action_reports(db: Session) -> None:
    org, actor = _workspace(db)
    expected = {
        ApprovalStatus.pending: "awaiting_approval",
        ApprovalStatus.approved: "awaiting_execution",
        ApprovalStatus.executed: "succeeded",
        ApprovalStatus.rejected: "rejected",
        ApprovalStatus.expired: "expired",
        ApprovalStatus.failed: "failed",
        ApprovalStatus.needs_attention: "needs_attention",
    }
    runs = {status: _requested_action(db, org, actor, status) for status in expected}
    # A finished pipeline run does not hide a delivery whose outcome is unknown.
    uncertain = _requested_action(
        db, org, actor, ApprovalStatus.needs_attention, RunStatus.completed
    )

    states = {item.id: item.state for item in _page(db, org).items}
    assert {status: states[run.id] for status, run in runs.items()} == expected
    assert states[uncertain.id] == "needs_attention"
    assert {item.source for item in _page(db, org).items} == {"action_request"}


def test_sources_share_one_ordered_page_with_accurate_totals(db: Session) -> None:
    org, actor = _workspace(db)
    studio = _studio_run(db, org, actor)
    _requested_action(db, org, actor, ApprovalStatus.pending)
    accepted = WorkflowRun(
        organization_id=org.id,
        kind=WorkflowKind.follow_up,
        status=WorkflowStatus.accepted,
        idempotency_key=uuid.uuid4().hex + uuid.uuid4().hex,
        payload={},
        origin=Origin.evaluation,
    )
    db.add(accepted)
    db.commit()

    pages = [
        list_executions(db, org.id, ExecutionFilter(), page=number, page_size=1)
        for number in (1, 2, 3)
    ]
    assert [page.total for page in pages] == [3, 3, 3]
    started = [page.items[0].started_at for page in pages]
    assert started == sorted(started, reverse=True)
    assert pages[0].state_counts == {"succeeded": 1, "awaiting_approval": 1, "delegated": 1}
    # Handed to an external engine is not success.
    assert _page(db, org, state=ExecutionState.succeeded).items[0].id == studio.id
    finished = _page(db, org, source=ExecutionSource.studio_run).items[0]
    assert (finished.steps_done, finished.steps_total, finished.version) == (3, 3, 1)
    assert [record.type for record in finished.records] == ["task"]
    assert _page(db, org, needs_action=True).total == 1


def test_runs_stay_inside_their_workspace_and_studio_needs_an_admin(
    client: TestClient, db: Session
) -> None:
    org, actor = _workspace(db)
    other, other_actor = _workspace(db)
    mine = _studio_run(db, org, actor)
    foreign = _studio_run(db, other, other_actor)
    _requested_action(db, org, actor, ApprovalStatus.pending)

    assert _page(db, org, run_id=foreign.id).total == 0
    staff = make_user(db, f"staff-{uuid.uuid4().hex[:8]}@example.com")
    make_membership(db, staff, org, MembershipRole.staff)
    login(client, staff.email, PASSWORD)
    body = client.get(f"/api/v1/organizations/{org.id}/executions").json()
    assert body["total"] == 1
    assert str(mine.id) not in {item["id"] for item in body["items"]}
    assert client.get(f"/api/v1/organizations/{other.id}/executions").status_code == 404


def test_query_count_does_not_grow_with_the_page(db: Session) -> None:
    org, actor = _workspace(db)
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:
        statements.append(statement)

    def count() -> int:
        statements.clear()
        event.listen(engine, "before_cursor_execute", record)
        try:
            _page(db, org)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        return len(statements)

    _studio_run(db, org, actor)
    _requested_action(db, org, actor, ApprovalStatus.executed)
    small = count()
    for _ in range(3):
        _studio_run(db, org, actor)
        _requested_action(db, org, actor, ApprovalStatus.executed)
    assert count() == small


def test_failed_studio_runs_become_findings_and_waiting_runs_do_not(db: Session) -> None:
    org, actor = _workspace(db)
    failed = _studio_run(db, org, actor)
    waiting = _studio_run(db, org, actor)
    failed.state = StudioRunStatus.failed
    failed.error_code = "provider_unavailable"
    waiting.state = StudioRunStatus.awaiting_approval
    db.commit()

    run_detection(db, org.id)
    (finding,) = db.scalars(select(Insight).where(Insight.organization_id == org.id)).all()
    assert finding.deduplication_key == f"studio-run-failure:{failed.id}"
    assert finding.affected_entities[0]["type"] == "studio_run"

    run_detection(db, org.id)
    assert db.scalar(select(func.count()).where(Insight.organization_id == org.id)) == 1

    failed.state = StudioRunStatus.succeeded
    db.commit()
    run_detection(db, org.id)
    db.refresh(finding)
    assert finding.lifecycle_state == InsightState.resolved
