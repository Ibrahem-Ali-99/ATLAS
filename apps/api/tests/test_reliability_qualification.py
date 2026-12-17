"""Phase 7.3: ownership of in-flight work, suspension, and concurrent administration."""

import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.errors import AppError
from app.domains.agents.models import AgentRun, RunStatus
from app.domains.agents.service import recover_runs as recover_agent_runs
from app.domains.agents.service import start_run
from app.domains.approvals.models import ApprovalStatus
from app.domains.automation import intents, runtime, workflows
from app.domains.automation.models import (
    AutomationStudioRun,
    ExecutionIntent,
    IntentStatus,
    StudioRunStatus,
    WorkflowKind,
    WorkflowRun,
    WorkflowStatus,
)
from app.domains.crm.service import create_inquiry
from app.domains.identity.lifecycle import suspend_workspace
from app.domains.identity.models import Membership, MembershipRole, Organization
from app.domains.identity.service import update_membership_role
from app.domains.knowledge.models import Document, IngestionJob, IngestionJobStatus
from app.domains.knowledge.retrieval import search_chunks
from app.domains.knowledge.service import (
    claim_ingestion_job,
    replace_document,
    run_ingestion_job,
    store_upload,
)
from app.domains.provenance.origin import Origin
from tests.ai_clients import ClassificationDouble, HashEmbeddingClient
from tests.bootstrap import API_ROOT
from tests.factories import make_membership, make_organization, make_user
from tests.test_automation import _email_approval, _lead, _messages
from tests.test_automation_studio_runtime import _active_workflow, g, linear
from tests.test_studio_integrity import _queued, _workspace


class Gate:
    """Hold an operation at its slow step, as a long provider call would."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def wait(self) -> None:
        self.entered.set()
        assert self.release.wait(30), "the test did not release the operation"


@contextmanager
def running(gate: Gate, work: Callable[[Session], Any]) -> Iterator[None]:
    def target() -> None:
        with SessionLocal() as session:
            try:
                work(session)
            except Exception:  # the outcome is read back from the database
                session.rollback()

    thread = threading.Thread(target=target)
    thread.start()
    try:
        assert gate.entered.wait(30), "the operation never reached its slow step"
        yield
    finally:
        gate.release.set()
        thread.join(30)


def _suspend(db: Session, organization_id: uuid.UUID) -> None:
    suspend_workspace(db.get_one(Organization, organization_id), "qualification")
    db.commit()


def test_recovery_leaves_a_live_agent_run_alone(db: Session) -> None:
    org, actor = _workspace(db)
    inquiry = create_inquiry(db, org.id, {"subject": "Rates", "body": "Cold storage"})
    gate = Gate()

    class SlowChat(ClassificationDouble):
        def complete(self, system: str, user: str) -> str:
            gate.wait()
            return super().complete(system, user)

    db.commit()  # checkpoint setup waits for every open transaction
    with running(gate, lambda s: start_run(s, org.id, actor.id, inquiry.id, SlowChat())):
        recover_agent_runs(db)
        db.expire_all()
        assert db.scalars(select(AgentRun.status)).one() == RunStatus.running


def test_recovery_leaves_a_live_delivery_alone(db: Session, monkeypatch: Any) -> None:
    approval = _email_approval(db)
    payload = {**approval.payload, "lead_id": str(_lead(db, approval).id)}
    intent_id = intents.stage_intent(db, approval, payload).id
    approval.status = ApprovalStatus.executing
    db.commit()
    organization_id = approval.organization_id
    gate, send = Gate(), intents.send_email

    def slow_send(*args: Any, **kwargs: Any) -> Any:
        gate.wait()
        return send(*args, **kwargs)

    monkeypatch.setattr(intents, "send_email", slow_send)
    before = _messages()
    with running(gate, lambda s: intents.dispatch_intent(s, organization_id, intent_id)):
        # A zero threshold treats every claim as old; only ownership can protect it.
        intents.recover_intents(db)
        db.expire_all()
        assert db.get_one(ExecutionIntent, intent_id).status == IntentStatus.dispatching
    db.expire_all()
    assert db.get_one(ExecutionIntent, intent_id).status == IntentStatus.succeeded
    assert _messages() == before + 1


def test_recovery_leaves_a_live_studio_run_alone(db: Session, monkeypatch: Any) -> None:
    org, actor = _workspace(db)
    run_id = _queued(db, org, actor, _active_workflow(db, org, actor, linear(task=True))).id
    gate, create = Gate(), runtime._create_studio_task

    def slow_task(*args: Any) -> Any:
        gate.wait()
        return create(*args)

    monkeypatch.setattr(runtime, "_create_studio_task", slow_task)
    with running(gate, lambda s: runtime.execute_run(s, run_id, worker_id="a")):
        db.execute(
            update(AutomationStudioRun).values(lease_until=datetime.now(UTC) - timedelta(seconds=1))
        )
        db.commit()
        assert runtime.recover_runs(db) == 0
    db.expire_all()
    assert db.get_one(AutomationStudioRun, run_id).state == StudioRunStatus.succeeded


def _workflow_run(db: Session, organization_id: uuid.UUID) -> uuid.UUID:
    run = WorkflowRun(
        organization_id=organization_id,
        kind=WorkflowKind.follow_up,
        status=WorkflowStatus.pending,
        idempotency_key=uuid.uuid4().hex * 2,
        payload={"definition": {"actions": [{"type": "create_task", "title": "Call"}]}},
        origin=Origin.operational,
        attempt_count=0,
    )
    db.add(run)
    db.commit()
    return run.id


def test_recovery_leaves_a_live_workflow_dispatch_alone(db: Session, monkeypatch: Any) -> None:
    org, _actor = _workspace(db)
    run_id, organization_id = _workflow_run(db, org.id), org.id
    gate, execute = Gate(), workflows._execute_local_actions

    def slow_actions(session: Session, run: WorkflowRun) -> bool:
        gate.wait()
        return execute(session, run)

    monkeypatch.setattr(workflows, "_execute_local_actions", slow_actions)
    with running(gate, lambda s: workflows.dispatch_workflow(s, organization_id, run_id)):
        workflows.recover_workflows(db)
        db.expire_all()
        assert db.get_one(WorkflowRun, run_id).status == WorkflowStatus.dispatching
    db.expire_all()
    assert db.get_one(WorkflowRun, run_id).status == WorkflowStatus.completed


def test_intent_recovery_does_not_send_for_a_suspended_workspace(db: Session) -> None:
    approval = _email_approval(db)
    payload = {**approval.payload, "lead_id": str(_lead(db, approval).id)}
    intent_id = intents.stage_intent(db, approval, payload).id
    approval.status = ApprovalStatus.executing
    db.commit()
    _suspend(db, approval.organization_id)
    before = _messages()
    intents.recover_intents(db)
    db.expire_all()
    assert _messages() == before
    assert db.get_one(ExecutionIntent, intent_id).status == IntentStatus.pending


def test_workflow_recovery_does_not_run_for_a_suspended_workspace(db: Session) -> None:
    org, _actor = _workspace(db)
    run_id = _workflow_run(db, org.id)
    _suspend(db, org.id)
    workflows.recover_workflows(db)
    db.expire_all()
    assert db.get_one(WorkflowRun, run_id).status == WorkflowStatus.pending


def _scheduled(db: Session) -> tuple[Organization, Any]:
    org, actor = _workspace(db)
    graph = linear()
    graph.nodes[0].type = "scheduled"
    graph.nodes[0].config = {"interval_seconds": 3600}
    return org, _active_workflow(db, org, actor, g(*graph.nodes, edges=graph.edges))


def test_schedule_does_not_queue_runs_while_suspended(db: Session) -> None:
    org, _workflow = _scheduled(db)
    _suspend(db, org.id)
    assert runtime.dispatch_scheduled(db) == 0
    assert db.scalar(select(func.count()).select_from(AutomationStudioRun)) == 0


def test_suspended_queue_does_not_starve_other_workspaces(db: Session) -> None:
    held_org, held_actor = _workspace(db)
    held = _queued(db, held_org, held_actor, _active_workflow(db, held_org, held_actor, linear()))
    org, actor = _workspace(db)
    live = _queued(db, org, actor, _active_workflow(db, org, actor, linear()))
    _suspend(db, held_org.id)
    runtime.run_pending(db, limit=1)
    db.expire_all()
    assert db.get_one(AutomationStudioRun, live.id).state == StudioRunStatus.succeeded
    assert db.get_one(AutomationStudioRun, held.id).state == StudioRunStatus.queued


def test_two_administrators_cannot_demote_each_other(db: Session) -> None:
    org = make_organization(db, "Race", "race")
    ids = [
        make_membership(db, make_user(db, f"race-{n}@example.com"), org, MembershipRole.admin).id
        for n in range(2)
    ]
    organization_id = org.id
    first, second = SessionLocal(), SessionLocal()
    refused: list[str] = []

    def demote_second() -> None:
        try:
            update_membership_role(second, organization_id, ids[1], MembershipRole.staff)
            second.commit()
        except AppError as exc:
            refused.append(exc.code)
            second.rollback()

    try:
        update_membership_role(first, organization_id, ids[0], MembershipRole.staff)
        thread = threading.Thread(target=demote_second)
        thread.start()
        thread.join(1)
        first.commit()
        thread.join(30)
    finally:
        first.close()
        second.close()
    db.expire_all()
    admins = db.scalar(
        select(func.count()).select_from(Membership).where(Membership.role == MembershipRole.admin)
    )
    assert admins == 1
    assert refused == ["last_admin"]


def _upload(db: Session) -> uuid.UUID:
    org, actor = _workspace(db)
    return store_upload(
        db,
        org.id,
        actor.id,
        filename="policy.txt",
        media_type="text/plain",
        payload=b"The harbour gate code is ALPHA-7731.",
    ).id


def test_indexing_that_outlasts_its_lease_still_completes(db: Session) -> None:
    _upload(db)

    class SlowEmbedder(HashEmbeddingClient):
        def embed(self, texts: list[str]) -> list[list[float]]:
            time.sleep(3)
            return super().embed(texts)

    job = claim_ingestion_job("slow", lease_seconds=2)
    assert job is not None
    run_ingestion_job(job, "slow", SlowEmbedder())
    db.expire_all()
    stored = db.get_one(IngestionJob, job.id)
    assert stored.status == IngestionJobStatus.succeeded, stored.status


def test_a_job_that_keeps_killing_its_worker_stops_being_retried(db: Session) -> None:
    document_id = _upload(db)
    job = db.scalars(select(IngestionJob)).one()
    job.status = IngestionJobStatus.running
    job.attempts = job.max_attempts
    job.lease_owner = "dead"
    job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    assert claim_ingestion_job("next") is None
    db.expire_all()
    assert db.get_one(IngestionJob, job.id).status == IngestionJobStatus.failed
    assert db.get_one(Document, document_id).error_message


def test_the_standalone_knowledge_worker_can_claim_a_job(db: Session) -> None:
    """It runs without the API, so it must load every mapped table itself."""

    _upload(db)
    db.commit()
    code = (
        "import app.scripts.knowledge_worker\n"
        "from app.domains.knowledge.service import claim_ingestion_job\n"
        "assert claim_ingestion_job('standalone') is not None"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=API_ROOT, capture_output=True, text=True, timeout=90
    )
    assert result.returncode == 0, result.stderr[-600:]


def test_the_previous_version_stays_searchable_while_a_replacement_waits_or_runs(
    db: Session,
) -> None:
    document_id = _upload(db)
    organization_id = db.get_one(Document, document_id).organization_id
    job = claim_ingestion_job("first")
    assert job is not None
    run_ingestion_job(job, "first", HashEmbeddingClient())
    replace_document(
        db,
        organization_id,
        document_id,
        filename="policy.txt",
        media_type="text/plain",
        payload=b"The harbour gate code is BRAVO-9942.",
    )

    def found() -> str:
        rows = search_chunks(
            db, organization_id, "harbour gate code", HashEmbeddingClient(), limit=5
        )
        return " ".join(row.content for row in rows)

    assert "ALPHA-7731" in found()  # queued
    seen: list[str] = []

    class Observing(HashEmbeddingClient):
        def embed(self, texts: list[str]) -> list[list[float]]:
            db.rollback()
            seen.append(found())
            db.rollback()  # search holds a shared index lock until its transaction ends
            return super().embed(texts)

    job = claim_ingestion_job("second")
    assert job is not None
    run_ingestion_job(job, "second", Observing())
    db.rollback()
    assert seen and "ALPHA-7731" in seen[0] and "BRAVO" not in seen[0]
    assert "BRAVO-9942" in found() and "ALPHA-7731" not in found()
