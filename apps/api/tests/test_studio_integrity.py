"""Run claiming, interruption recovery, tenancy and draft/published separation."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.approvals import service as approval_service
from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.approvals.service import payload_hash
from app.domains.automation.intents import INTENT_STALE_AFTER, recover_intents, stage_intent
from app.domains.automation.models import (
    AutomationStudioRun,
    AutomationStudioStep,
    IntentStatus,
    StudioRunStatus,
    StudioStepStatus,
    WorkflowTask,
)
from app.domains.automation.runtime import (
    create_run,
    execute_run,
    record_reference_issues,
    recover_runs,
    retry_run,
)
from app.domains.identity.models import MembershipRole
from app.domains.provenance.origin import Origin
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_automation_studio_runtime import _active_workflow, _lead, approval_graph, linear


def _workspace(db: Session):
    token = uuid.uuid4().hex[:8]
    org = make_organization(db, "Integrity Workspace", f"integrity-{token}")
    actor = make_user(db, f"integrity-{token}@example.com")
    make_membership(db, actor, org, MembershipRole.admin)
    return org, actor


def _queued(db: Session, org, actor, workflow, key: str | None = None, **inputs):
    return create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input=inputs,
        idempotency_key=key or uuid.uuid4().hex,
        authorization_principal="manual_user",
    )


def _steps(db: Session, run_id: uuid.UUID) -> dict[str, AutomationStudioStep]:
    rows = db.scalars(select(AutomationStudioStep).where(AutomationStudioStep.run_id == run_id))
    return {row.node_id: row for row in rows}


def _task_count(db: Session, org) -> int:
    return db.scalar(
        select(func.count()).select_from(WorkflowTask).where(WorkflowTask.organization_id == org.id)
    )


def _abandon(db: Session, run: AutomationStudioRun, *, attempts: int) -> None:
    """Leave a run exactly as a worker that died inside a step would."""
    run.state = StudioRunStatus.running
    run.lease_until = datetime.now(UTC) - timedelta(seconds=1)
    step = _steps(db, run.id)["task"]
    step.state = StudioStepStatus.running
    step.attempts = attempts
    trigger = _steps(db, run.id)["trigger"]
    trigger.state = StudioStepStatus.succeeded
    trigger.output = {}
    db.commit()


def test_interrupted_run_resumes_and_performs_the_step_once(db: Session) -> None:
    org, actor = _workspace(db)
    run = _queued(db, org, actor, _active_workflow(db, org, actor, linear(task=True)))
    _abandon(db, run, attempts=1)

    assert recover_runs(db) >= 1
    assert execute_run(db, run.id, worker_id="test").state == StudioRunStatus.succeeded
    assert _task_count(db, org) == 1


def test_interrupted_run_out_of_attempts_fails_with_the_real_reason(db: Session) -> None:
    org, actor = _workspace(db)
    run = _queued(db, org, actor, _active_workflow(db, org, actor, linear(task=True)))
    _abandon(db, run, attempts=2)

    recover_runs(db)
    db.refresh(run)
    assert (run.state, run.error_code) == (StudioRunStatus.failed, "worker_interrupted")
    assert _steps(db, run.id)["task"].state == StudioStepStatus.failed
    assert _task_count(db, org) == 0


def test_a_claimed_run_is_not_executed_a_second_time(db: Session) -> None:
    org, actor = _workspace(db)
    run = _queued(db, org, actor, _active_workflow(db, org, actor, linear(task=True)))
    run.state = StudioRunStatus.running
    run.lease_until = datetime.now(UTC) + timedelta(minutes=5)
    db.commit()

    assert execute_run(db, run.id, worker_id="second").state == StudioRunStatus.running
    assert _task_count(db, org) == 0


def test_an_idempotency_key_never_returns_another_workspaces_run(db: Session) -> None:
    org_a, actor_a = _workspace(db)
    org_b, actor_b = _workspace(db)
    key = "shared-" + uuid.uuid4().hex
    _queued(db, org_a, actor_a, _active_workflow(db, org_a, actor_a, linear()), key)
    other = _active_workflow(db, org_b, actor_b, linear())

    with pytest.raises(AppError) as error:
        _queued(db, org_b, actor_b, other, key)
    assert error.value.code == "duplicate_run"


def test_failed_approved_operation_can_be_retried_only_behind_a_new_approval(
    db: Session,
) -> None:
    org, actor = _workspace(db)
    owner = make_user(db, f"owner-{uuid.uuid4().hex[:8]}@example.com")
    membership = make_membership(db, owner, org, MembershipRole.staff)
    lead = _lead(db, org, actor)
    run = _queued(
        db,
        org,
        actor,
        _active_workflow(db, org, actor, approval_graph()),
        lead_id=str(lead.id),
        owner_id=str(owner.id),
    )
    execute_run(db, run.id, worker_id="test")
    db.refresh(run)
    first = run.approval_id
    db.delete(membership)
    db.commit()

    with pytest.raises(AppError):
        approval_service.decide(db, org.id, first, actor.id, approved=True, note=None)
    db.refresh(run)
    db.refresh(lead)
    assert run.state == StudioRunStatus.failed
    assert lead.owner_user_id != owner.id
    assert _steps(db, run.id)["approval"].state == StudioStepStatus.failed

    make_membership(db, owner, org, MembershipRole.staff)
    retried = retry_run(db, org.id, run.id)
    assert retried.state == StudioRunStatus.awaiting_approval
    assert retried.approval_id != first
    assert db.get(Approval, retried.approval_id).status == "pending"


def test_activation_rejects_records_outside_the_workspace(db: Session) -> None:
    org, actor = _workspace(db)
    other, other_actor = _workspace(db)
    graph = linear(task=True)
    graph.nodes[1].config["lead_id"] = str(_lead(db, other, other_actor).id)

    codes = [issue.code for issue in record_reference_issues(db, org.id, graph)]
    assert codes == ["record_reference_unavailable"]


def test_editing_an_active_workflow_keeps_the_published_version_running(
    client: TestClient, db: Session
) -> None:
    org, actor = _workspace(db)
    headers = {"X-CSRF-Token": str(login(client, actor.email, PASSWORD)["csrf_token"])}
    base = f"/api/v1/organizations/{org.id}/automation-studio/workflows"
    graph = linear(task=True).model_dump(mode="json")
    created = client.post(
        base, json={"name": "Review", "slug": "review", "graph": graph}, headers=headers
    )
    assert created.status_code == 201, created.text
    url = f"{base}/{created.json()['id']}"
    assert client.post(f"{url}/publish", headers=headers).status_code == 200
    assert client.post(f"{url}/activate", headers=headers).status_code == 200
    again = client.post(f"{url}/publish", headers=headers)
    assert again.json()["error"]["code"] == "nothing_to_publish"

    graph["nodes"][1]["config"]["title"] = "Edited title"
    current = client.get(url).json()
    saved = client.patch(
        f"{url}/draft",
        json={"graph": graph, "expected_version": current["optimistic_version"]},
        headers=headers,
    ).json()
    assert saved["status"] == "active"
    assert saved["draft_version"] > saved["published_version"]

    run = client.post(f"{url}/runs", json={"input": {}}, headers=headers).json()
    assert run["version"] == saved["published_version"]
    assert run["graph"]["nodes"][1]["config"]["title"] == "Review lead"


def test_recovery_leaves_a_live_claim_alone(client: TestClient, db: Session) -> None:
    org, actor = _workspace(db)
    run = _queued(db, org, actor, _active_workflow(db, org, actor, linear()))
    approval = Approval(
        organization_id=org.id,
        run_id=None,
        automation_run_id=run.id,
        requested_by=actor.id,
        action_type=ActionType.prepare_customer_response,
        position=0,
        payload={},
        payload_hash=payload_hash({}),
        origin=Origin.evaluation,
        status=ApprovalStatus.approved,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    db.add(approval)
    db.flush()
    intent = stage_intent(db, approval, {})
    intent.status = IntentStatus.dispatching
    db.commit()

    recover_intents(db, stale_after=INTENT_STALE_AFTER)
    db.refresh(intent)
    assert intent.status == IntentStatus.dispatching
