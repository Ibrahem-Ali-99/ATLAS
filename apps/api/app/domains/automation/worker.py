"""Durable background dispatch for persisted automation intents."""

from __future__ import annotations

import logging
import threading
import time

import structlog
from sqlalchemy import select

from app.core.database import SessionLocal
from app.domains.agents.service import recover_runs as recover_agent_runs
from app.domains.automation.intents import (
    INTENT_STALE_AFTER,
    dispatch_intent,
    recover_intents,
)
from app.domains.automation.models import ExecutionIntent, IntentStatus, WorkflowRun, WorkflowStatus
from app.domains.automation.runtime import recover_runs as recover_studio_runs
from app.domains.automation.runtime import run_pending as run_studio_pending
from app.domains.automation.workflows import (
    dispatch_scheduled,
    dispatch_workflow,
    recover_abandoned_dispatches,
)
from app.domains.campaigns.dispatch import dispatch_due
from app.domains.identity.lifecycle import active_organizations, workspace_is_active
from app.domains.observability.workers import touch

logger = structlog.get_logger(__name__)
_stdlib_logger = logging.getLogger(__name__)


def run_once(*, evaluate_intelligence: bool = False) -> int:
    """Dispatch pending approval intents and workflow runs.

    Claiming remains in ``dispatch_intent`` so multiple worker processes are safe.
    """
    session = SessionLocal()
    try:
        worker_id = "automation-process"
        touch(session, worker_id, "automation", status="idle")
        recover_agent_runs(session)
        recover_studio_runs(session)
        recover_abandoned_dispatches(session)
        recover_intents(session, stale_after=INTENT_STALE_AFTER)
        processed = run_studio_pending(session, worker_id=worker_id)
        dispatch_scheduled(session)
        pending = list(
            session.execute(
                select(ExecutionIntent.id, ExecutionIntent.organization_id).where(
                    ExecutionIntent.status == IntentStatus.pending
                )
            ).all()
        )
        for intent_id, organization_id in pending:
            if not workspace_is_active(session, organization_id):
                continue
            try:
                dispatch_intent(session, organization_id, intent_id)
            except Exception:
                session.rollback()
                logger.exception("automation_intent_failed", intent_id=str(intent_id))
            processed += 1
        workflows = session.execute(
            select(WorkflowRun.id, WorkflowRun.organization_id)
            .where(
                WorkflowRun.status == WorkflowStatus.pending,
                WorkflowRun.organization_id.in_(active_organizations()),
            )
            .order_by(WorkflowRun.created_at, WorkflowRun.id)
            .limit(50)
        ).all()
        for run_id, organization_id in workflows:
            try:
                dispatch_workflow(session, organization_id, run_id)
            except Exception:
                session.rollback()
                logger.exception("automation_workflow_failed", workflow_run_id=str(run_id))
            processed += 1
        try:
            processed += dispatch_due(session)
        except Exception:
            session.rollback()
            logger.exception("campaign_dispatch_failed")
            raise
        if evaluate_intelligence:
            try:
                from app.domains.intelligence.service import run_all_organizations

                processed += run_all_organizations(session)
            except Exception:
                session.rollback()
                logger.exception("intelligence_detection_failed")
        if processed:
            logger.info("automation_worker_processed", count=processed)
            touch(session, worker_id, "automation", status="idle", success=True)
        return processed
    except Exception as exc:
        try:
            touch(
                session,
                "automation-process",
                "automation",
                status="error",
                error=type(exc).__name__,
            )
        except Exception:
            session.rollback()
        raise
    finally:
        session.close()


# How often this process asks whether periodic Intelligence detection is due. The
# five-minute cadence itself is decided from persisted runs, so several processes
# sharing one database produce one periodic run per workspace per interval.
INTELLIGENCE_CHECK_SECONDS = 30.0


def start(stop_event: threading.Event, interval_seconds: float = 1.0) -> threading.Thread:
    def loop() -> None:
        logger.info("automation_worker_loop_started")
        last_intelligence = 0.0
        while not stop_event.is_set():
            try:
                now = time.monotonic()
                evaluate_intelligence = now - last_intelligence >= INTELLIGENCE_CHECK_SECONDS
                if evaluate_intelligence:
                    last_intelligence = now
                run_once(evaluate_intelligence=evaluate_intelligence)
            except Exception:
                logger.exception("automation_worker_poll_failed")
                _stdlib_logger.exception("automation_worker_poll_failed")
            stop_event.wait(interval_seconds)
        logger.info("automation_worker_loop_stopped")

    logger.info("automation_worker_started", interval_seconds=interval_seconds)
    _stdlib_logger.info("automation_worker_started interval_seconds=%s", interval_seconds)
    thread = threading.Thread(target=loop, name="atlas-automation-worker", daemon=True)
    thread.start()
    return thread


def stop(stop_event: threading.Event, thread: threading.Thread) -> None:
    stop_event.set()
    thread.join(timeout=5)
