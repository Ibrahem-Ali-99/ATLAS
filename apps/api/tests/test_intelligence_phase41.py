"""Phase 4.1 regression coverage for the Intelligence Center.

Covers severity bands and their boundaries, terminal-record exclusion, shared business
definitions, honest result limits, lifecycle and recurrence, concurrency, configuration
validation, authorization and tenant isolation. Fixtures are fictional and isolated.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.errors import AppError
from app.domains.analytics.service import snapshot
from app.domains.automation.models import WorkflowTask
from app.domains.crm.metrics import overdue_task_conditions
from app.domains.crm.models import Company, Lead, LeadStatus, Opportunity
from app.domains.identity.models import Membership, MembershipRole, Organization, User
from app.domains.intelligence import service
from app.domains.intelligence import severity as sev
from app.domains.intelligence.models import (
    Insight,
    InsightEventType,
    InsightLifecycleEvent,
    InsightSeverity,
    InsightState,
)
from app.domains.intelligence.service import run_detection, save_config, transition
from app.domains.provenance.origin import DataScope, Origin
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login

NOW = datetime.now(UTC)


def _workspace(
    db: Session, slug: str, role: MembershipRole = MembershipRole.admin
) -> tuple[Organization, User]:
    user = make_user(db, f"{slug}@example.com", full_name=f"{slug} user")
    organization = make_organization(db, slug.title(), slug)
    make_membership(db, user, organization, role)
    return organization, user


def _opportunity(
    db: Session,
    organization: Organization,
    *,
    title: str = "Atlas renewal",
    stage: str = "qualified",
    days_idle: float = 20,
    value: float | None = 1000,
    currency: str = "USD",
    company: Company | None = None,
    archived: bool = False,
) -> Opportunity:
    owner_id = db.scalar(
        select(Membership.user_id).where(Membership.organization_id == organization.id)
    )
    row = Opportunity(
        organization_id=organization.id,
        owner_user_id=owner_id,
        company_id=company.id if company else None,
        title=title,
        stage=stage,
        value=value,
        currency=currency,
        created_at=NOW - timedelta(days=days_idle + 5),
        updated_at=NOW - timedelta(days=days_idle),
        archived_at=NOW if archived else None,
    )
    db.add(row)
    db.flush()
    return row


def _task(
    db: Session,
    organization: Organization,
    *,
    title: str = "Call buyer",
    days_overdue: float = 5,
    status: str = "open",
    priority: str = "normal",
    opportunity: Opportunity | None = None,
) -> WorkflowTask:
    row = WorkflowTask(
        organization_id=organization.id,
        opportunity_id=opportunity.id if opportunity else None,
        title=title,
        status=status,
        priority=priority,
        due_at=NOW - timedelta(days=days_overdue),
    )
    db.add(row)
    db.flush()
    return row


def _findings(
    db: Session, organization: Organization, detector: str | None = None
) -> list[Insight]:
    stmt = select(Insight).where(Insight.organization_id == organization.id)
    if detector:
        stmt = stmt.where(Insight.detector_id == detector)
    return list(db.scalars(stmt.order_by(Insight.created_at, Insight.id)).all())


def _events(db: Session, row: Insight) -> list[str]:
    return [
        str(item)
        for item in db.scalars(
            select(InsightLifecycleEvent.event_type)
            .where(InsightLifecycleEvent.insight_id == row.id)
            .order_by(InsightLifecycleEvent.created_at, InsightLifecycleEvent.id)
        ).all()
    ]


# --------------------------------------------------------------------------- severity rules


@pytest.mark.parametrize(
    ("days", "priority", "expected"),
    [
        (1.9, "normal", "low"),
        (2.0, "normal", "medium"),
        (6.9, "normal", "medium"),
        (7.0, "normal", "high"),
        (13.9, "normal", "high"),
        (14.0, "normal", "critical"),
        (1.0, "urgent", "medium"),
        (7.0, "high", "high"),  # a priority bump never creates critical
        (14.0, "high", "critical"),
    ],
)
def test_follow_up_severity_bands_and_priority_cap(days: float, priority: str, expected: str):
    decision = sev.overdue_follow_up(days, priority)
    assert decision.severity.value == expected
    assert decision.as_basis()["summary"] and decision.as_basis()["escalates_when"]


@pytest.mark.parametrize(
    ("inactive", "stage", "expected"),
    [
        (14, "qualified", "low"),  # the default threshold is no longer critical
        (20, "qualified", "low"),
        (21, "qualified", "medium"),
        (35, "qualified", "high"),
        (56, "qualified", "critical"),
        (14, "negotiation", "medium"),  # late stage adds one level
        (35, "proposal", "high"),  # but never to critical on its own
        (56, "negotiation", "critical"),
    ],
)
def test_stalled_severity_scales_with_the_threshold_multiple(inactive, stage, expected):
    assert sev.stalled_opportunity(inactive, 14, stage).severity.value == expected


def test_stalled_bands_scale_with_a_configured_threshold():
    # 30 idle days is high for a 10-day threshold (3x) but low for a 30-day threshold (1x).
    assert sev.stalled_opportunity(30, 10, "new").severity == InsightSeverity.high
    assert sev.stalled_opportunity(30, 30, "new").severity == InsightSeverity.low


@pytest.mark.parametrize(
    ("status", "attempts", "days", "expected"),
    [
        ("failed", 1, 0, "medium"),
        ("failed", 3, 0, "high"),
        ("needs_attention", 1, 0, "high"),
        ("needs_attention", 3, 0, "critical"),
        ("needs_attention", 3, 8, "critical"),  # age never lowers an unresolved failure
        ("failed", 1, 90, "medium"),
    ],
)
def test_workflow_failure_severity_reflects_consequence_not_age(status, attempts, days, expected):
    assert sev.workflow_failure(status, attempts, days).severity.value == expected


def test_ownerless_leads_and_queued_approvals_are_capped_at_high():
    assert sev.unassigned_lead(30, "qualified").severity == InsightSeverity.high
    assert sev.unassigned_lead(1, "qualified").severity == InsightSeverity.medium
    assert sev.unassigned_lead(1, "new").severity == InsightSeverity.low
    assert sev.approval_wait(24 * 30, 24).severity == InsightSeverity.high
    assert sev.overdue_task(40, "urgent").severity == InsightSeverity.high


def test_concentration_severity_uses_share_not_currency_amount():
    assert sev.pipeline_concentration(0.6, 0.5).severity == InsightSeverity.medium
    assert sev.pipeline_concentration(0.8, 0.5).severity == InsightSeverity.high


def test_every_detector_records_its_severity_basis(db: Session) -> None:
    organization, _user = _workspace(db, "basis")
    opportunity = _opportunity(db, organization, days_idle=40)
    _task(db, organization, opportunity=opportunity, days_overdue=9)
    _task(db, organization, title="Internal", days_overdue=4)
    db.commit()
    run_detection(db, organization.id)
    rows = _findings(db, organization)
    assert {row.detector_id for row in rows} >= {
        "stalled_opportunity",
        "overdue_opportunity_follow_up",
        "overdue_operational_task",
    }
    for row in rows:
        basis = row.metrics["severity_basis"]
        assert basis["severity"] == row.severity
        assert basis["inputs"] and basis["rule"] and basis["deescalates_when"]


# --------------------------------------------------------------------------- detector eligibility


def test_stalled_detector_boundary_and_terminal_exclusion(db: Session) -> None:
    organization, _user = _workspace(db, "stalled-boundary")
    _opportunity(db, organization, title="Just under", days_idle=13.5)
    _opportunity(db, organization, title="Just over", days_idle=14.5)
    _opportunity(db, organization, title="Won", stage="won", days_idle=90)
    _opportunity(db, organization, title="Lost", stage="LOST", days_idle=90)
    _opportunity(db, organization, title="Archived", days_idle=90, archived=True)
    db.commit()
    run_detection(db, organization.id)
    titles = {row.title for row in _findings(db, organization, "stalled_opportunity")}
    assert titles == {"Opportunity may be stalled: Just over"}
    (row,) = _findings(db, organization, "stalled_opportunity")
    assert row.severity == "low"  # at the default threshold: not critical


def test_closed_records_cannot_consume_the_result_limit(db: Session) -> None:
    organization, _user = _workspace(db, "closed-limit")
    for index in range(6):
        _opportunity(db, organization, title=f"Won {index}", stage="won", days_idle=200 + index)
    _opportunity(db, organization, title="Genuinely stalled", days_idle=30)
    db.commit()
    ctx = service._context(db, organization.id, limit=3)
    result = service._stalled_opportunities(ctx)
    assert [item.title for item in result.candidates] == [
        "Opportunity may be stalled: Genuinely stalled"
    ]
    assert result.qualifying == 1 and not result.truncated


def test_task_grace_period_boundary(db: Session) -> None:
    organization, _user = _workspace(db, "grace")
    _task(db, organization, title="Within grace", days_overdue=0.5)
    _task(db, organization, title="Past grace", days_overdue=1.5)
    db.commit()
    run_detection(db, organization.id)
    titles = {row.title for row in _findings(db, organization, "overdue_operational_task")}
    assert titles == {"Operational task overdue: Past grace"}
    save_config(db, organization.id, _user.id, {"follow_up_inactivity_days": 0})
    run_detection(db, organization.id)
    titles = {
        row.title
        for row in _findings(db, organization, "overdue_operational_task")
        if row.lifecycle_state == InsightState.active
    }
    assert "Operational task overdue: Within grace" in titles


def test_every_overdue_task_is_covered_by_exactly_one_detector(db: Session) -> None:
    """Root cause of the Overview/Analytics versus Intelligence overdue-task difference.

    Tasks on closed or archived opportunities used to fall between the two detectors, and the
    Assistant counted only status "open". All surfaces now share one definition.
    """

    organization, user = _workspace(db, "overdue-parity")
    save_config(db, organization.id, user.id, {"follow_up_inactivity_days": 0})
    open_opp = _opportunity(db, organization, title="Open", days_idle=1)
    won_opp = _opportunity(db, organization, title="Won", stage="won", days_idle=1)
    archived_opp = _opportunity(db, organization, title="Archived", days_idle=1, archived=True)
    _task(db, organization, title="Open opp", opportunity=open_opp, days_overdue=3)
    _task(db, organization, title="Won opp", opportunity=won_opp, days_overdue=3)
    _task(db, organization, title="Archived opp", opportunity=archived_opp, days_overdue=3)
    _task(db, organization, title="No opp", days_overdue=3)
    _task(db, organization, title="In progress", status="in_progress", days_overdue=3)
    _task(db, organization, title="Legacy status", status="overdue", days_overdue=3)
    _task(db, organization, title="Done", status="completed", days_overdue=3)
    _task(db, organization, title="Not due yet", days_overdue=-2)
    db.commit()
    run_detection(db, organization.id)
    covered = {
        row.title
        for detector in ("overdue_opportunity_follow_up", "overdue_operational_task")
        for row in _findings(db, organization, detector)
    }
    shared = db.scalar(
        select(func.count())
        .select_from(WorkflowTask)
        .where(
            WorkflowTask.organization_id == organization.id,
            *overdue_task_conditions(datetime.now(UTC)),
        )
    )
    followups = _findings(db, organization, "overdue_opportunity_follow_up")
    operational = _findings(db, organization, "overdue_operational_task")
    assert len(followups) + len(operational) == shared == 6
    assert len(followups) == 1
    assert not any("Done" in item or "Not due yet" in item for item in covered)
    assert (
        snapshot(db, organization.id, DataScope.operational, days=30)["sales"]["tasks_overdue"]
        == shared
    )


def test_unassigned_leads_use_the_shared_active_definition(db: Session) -> None:
    organization, _user = _workspace(db, "leads")

    def lead(title: str, status: LeadStatus, origin: Origin, archived: bool = False) -> Lead:
        return Lead(
            organization_id=organization.id,
            title=title,
            status=status,
            origin=origin,
            archived_at=NOW if archived else None,
            created_at=NOW - timedelta(days=2),
        )

    db.add_all(
        [
            lead("Active", LeadStatus.contacted, Origin.operational),
            lead("Won", LeadStatus.won, Origin.operational),
            lead("Lost", LeadStatus.lost, Origin.operational),
            lead("Unqualified", LeadStatus.unqualified, Origin.operational),
            lead("Archived", LeadStatus.new, Origin.operational, archived=True),
            lead("Demo", LeadStatus.new, Origin.demo),
        ]
    )
    db.commit()
    run_detection(db, organization.id)
    assert {row.title for row in _findings(db, organization, "unassigned_lead")} == {
        "Lead needs an owner: Active"
    }


def test_concentration_needs_enough_opportunities_and_customers(db: Session) -> None:
    organization, _user = _workspace(db, "concentration")
    only = Company(organization_id=organization.id, name="Only Customer")
    db.add(only)
    db.flush()
    _opportunity(db, organization, company=only, days_idle=0, value=500)
    db.commit()
    run_detection(db, organization.id)
    assert _findings(db, organization, "pipeline_concentration") == []


def test_concentration_is_currency_safe_and_marks_sampled_evidence(db: Session) -> None:
    organization, _user = _workspace(db, "currency")
    big = Company(organization_id=organization.id, name="Big Customer")
    small = Company(organization_id=organization.id, name="Small Customer")
    db.add_all([big, small])
    db.flush()
    for index in range(service.MAX_CONTRIBUTING_OPPORTUNITIES + 2):
        _opportunity(db, organization, title=f"Big {index}", company=big, days_idle=0, value=10_000)
    _opportunity(db, organization, title="Small USD", company=small, days_idle=0, value=100)
    # A large EUR deal never changes the USD share.
    _opportunity(
        db,
        organization,
        title="Small EUR",
        company=small,
        days_idle=0,
        value=9_999_999,
        currency="EUR",
    )
    db.commit()
    run_detection(db, organization.id)
    rows = _findings(db, organization, "pipeline_concentration")
    assert [(row.currency, row.title) for row in rows] == [
        ("USD", "Pipeline concentration: Big Customer")
    ]
    metrics = rows[0].metrics
    assert metrics["evidence_sampled"] is True
    assert metrics["contributing_opportunities_total"] == service.MAX_CONTRIBUTING_OPPORTUNITIES + 2
    assert metrics["contributing_opportunities_shown"] == service.MAX_CONTRIBUTING_OPPORTUNITIES
    opportunity_records = [e for e in rows[0].evidence if e["record_type"] == "opportunity"]
    assert len(opportunity_records) == service.MAX_CONTRIBUTING_OPPORTUNITIES
    assert all(e["fields"]["sampled"] is True for e in opportunity_records)


def test_workflow_failure_evidence_discloses_step_sampling(db: Session) -> None:
    from hashlib import sha256

    from app.domains.automation.models import WorkflowKind, WorkflowRun, WorkflowStatus

    organization, _user = _workspace(db, "steps")
    steps = [{"name": f"step-{i}", "status": "failed", "error": "boom"} for i in range(8)]
    db.add(
        WorkflowRun(
            organization_id=organization.id,
            kind=WorkflowKind.follow_up,
            status=WorkflowStatus.needs_attention,
            idempotency_key=sha256(b"steps").hexdigest(),
            payload={"steps": steps},
            last_error="boom",
            attempt_count=3,
        )
    )
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "workflow_failure")
    fields = row.evidence[0]["fields"]
    assert fields["failed_steps_total"] == 8
    assert len(fields["failed_steps"]) == service.MAX_FAILED_STEPS
    assert fields["failed_steps_sampled"] is True
    assert row.severity == "critical"


# --------------------------------------------------------------------------- result limits


def _limit_to(monkeypatch: pytest.MonkeyPatch, limit: int) -> None:
    original = service._context

    def limited(db: Session, organization_id: uuid.UUID, **_: Any):
        return original(db, organization_id, limit=limit)

    monkeypatch.setattr(service, "_context", limited)


def test_truncation_is_reported_and_worst_cases_come_first(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    organization, _user = _workspace(db, "truncation")
    for index in range(5):
        _opportunity(db, organization, title=f"Idle {index}", days_idle=20 + index * 10)
    db.commit()
    _limit_to(monkeypatch, 2)
    run = run_detection(db, organization.id)
    stalled = next(item for item in run.coverage if item["detector_id"] == "stalled_opportunity")
    assert (stalled["qualifying"], stalled["evaluated"], stalled["truncated"]) == (5, 2, True)
    titles = {row.title for row in _findings(db, organization, "stalled_opportunity")}
    assert titles == {
        "Opportunity may be stalled: Idle 4",
        "Opportunity may be stalled: Idle 3",
    }


def test_a_truncated_detector_never_resolves_findings_it_did_not_evaluate(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    organization, _user = _workspace(db, "no-false-resolve")
    for index in range(4):
        _opportunity(db, organization, title=f"Idle {index}", days_idle=30 + index)
    db.commit()
    run_detection(db, organization.id)
    assert len(_findings(db, organization, "stalled_opportunity")) == 4
    _limit_to(monkeypatch, 2)
    run = run_detection(db, organization.id)
    assert run.resolved_insights == 0
    assert all(
        row.lifecycle_state == InsightState.active
        for row in _findings(db, organization, "stalled_opportunity")
    )


def test_coverage_counts_all_qualifying_records_without_writing(db: Session) -> None:
    organization, _user = _workspace(db, "coverage")
    for index in range(3):
        _opportunity(db, organization, title=f"Idle {index}", days_idle=30)
    db.commit()
    before = db.scalar(select(func.count()).select_from(Insight))
    coverage = service.detector_coverage(db, organization.id)
    row = next(
        item for item in coverage["detectors"] if item["detector_id"] == "stalled_opportunity"
    )
    assert row["qualifying"] == 3 and row["recorded"] == 0 and row["truncated"] is False
    assert coverage["record_limit"] == service.DETECTOR_RECORD_LIMIT
    assert db.scalar(select(func.count()).select_from(Insight)) == before


# --------------------------------------------------------------------------- lifecycle


def test_repeated_detection_is_silent_and_deduplicated(db: Session) -> None:
    organization, _user = _workspace(db, "repeat")
    _opportunity(db, organization, days_idle=30)
    db.commit()
    for _ in range(3):
        run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    assert _events(db, row) == ["detected"]


def test_acknowledging_never_resolves_and_survives_refresh(db: Session) -> None:
    organization, user = _workspace(db, "ack")
    _opportunity(db, organization, days_idle=30)
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    transition(db, organization.id, row.id, user.id, InsightState.acknowledged)
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.acknowledged
    assert row.resolved_at is None and row.resolution_reason is None
    assert row.acknowledged_by == user.id


def test_dismissing_is_not_resolution_and_persists(db: Session) -> None:
    organization, user = _workspace(db, "dismiss")
    _opportunity(db, organization, days_idle=30)
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    transition(db, organization.id, row.id, user.id, InsightState.dismissed)
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.dismissed
    assert row.resolution_reason is None and row.resolved_at is None
    assert _events(db, row) == ["detected", "dismissed"]


def test_invalid_transitions_are_rejected(db: Session) -> None:
    organization, user = _workspace(db, "transitions")
    _opportunity(db, organization, days_idle=30)
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    transition(db, organization.id, row.id, user.id, InsightState.dismissed)
    with pytest.raises(AppError) as error:
        transition(db, organization.id, row.id, user.id, InsightState.acknowledged)
    assert error.value.status_code == 409
    with pytest.raises(AppError) as error:
        transition(db, organization.id, row.id, user.id, InsightState.resolved)
    assert error.value.status_code == 422
    # Idempotent: repeating the current state writes no second event.
    transition(db, organization.id, row.id, user.id, InsightState.dismissed)
    assert _events(db, row).count("dismissed") == 1


def test_resolved_findings_cannot_be_acknowledged_or_dismissed(db: Session) -> None:
    organization, user = _workspace(db, "resolved-locked")
    opportunity = _opportunity(db, organization, days_idle=30)
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    opportunity.stage = "won"
    db.commit()
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.resolved
    for target in (InsightState.acknowledged, InsightState.dismissed):
        with pytest.raises(AppError) as error:
            transition(db, organization.id, row.id, user.id, target)
        assert error.value.status_code == 409


def test_recurrence_starts_a_new_episode_with_history(db: Session) -> None:
    organization, user = _workspace(db, "recurrence")
    opportunity = _opportunity(db, organization, days_idle=30)
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    transition(db, organization.id, row.id, user.id, InsightState.acknowledged)
    opportunity.updated_at = NOW  # activity recorded: the condition clears
    db.commit()
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.resolved
    assert "no longer found" in (row.resolution_reason or "")
    opportunity.updated_at = NOW - timedelta(days=30)  # and the condition returns
    db.commit()
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.active
    assert row.acknowledged_by is None and row.resolved_at is None
    assert _events(db, row) == ["detected", "acknowledged", "resolved", "recurred"]
    assert len(_findings(db, organization, "stalled_opportunity")) == 1


def test_a_dismissed_condition_that_clears_is_resolved_with_the_prior_state_recorded(
    db: Session,
) -> None:
    organization, user = _workspace(db, "dismiss-clear")
    opportunity = _opportunity(db, organization, days_idle=30)
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    transition(db, organization.id, row.id, user.id, InsightState.dismissed)
    opportunity.stage = "lost"
    db.commit()
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.resolved
    resolved = db.scalar(
        select(InsightLifecycleEvent).where(
            InsightLifecycleEvent.insight_id == row.id,
            InsightLifecycleEvent.event_type == InsightEventType.resolved,
        )
    )
    assert resolved is not None and resolved.detail["previous_state"] == "dismissed"


def test_escalation_supersedes_an_acknowledgement(db: Session) -> None:
    organization, user = _workspace(db, "escalation")
    opportunity = _opportunity(db, organization, days_idle=15)
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    assert row.severity == "low"
    transition(db, organization.id, row.id, user.id, InsightState.acknowledged)
    opportunity.updated_at = NOW - timedelta(days=40)
    db.commit()
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.severity == "high"
    assert row.lifecycle_state == InsightState.active
    assert _events(db, row)[-1] == "refreshed"
    refreshed = db.scalars(
        select(InsightLifecycleEvent).where(
            InsightLifecycleEvent.insight_id == row.id,
            InsightLifecycleEvent.event_type == InsightEventType.refreshed,
        )
    ).one()
    assert refreshed.detail == {
        "severity_from": "low",
        "severity_to": "high",
        "reactivated": True,
    }


def test_resolution_reasons_distinguish_disabled_detectors_and_minimum_severity(
    db: Session,
) -> None:
    from app.domains.intelligence.models import InsightDetectorConfig

    organization, user = _workspace(db, "reasons")
    _opportunity(db, organization, title="Idle", days_idle=15)
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    save_config(db, organization.id, user.id, {"minimum_severity": "high"})
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.resolved
    assert "below the workspace minimum" in (row.resolution_reason or "")
    save_config(db, organization.id, user.id, {"minimum_severity": "low"})
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.active
    db.add(
        InsightDetectorConfig(
            organization_id=organization.id,
            detector_id="stalled_opportunity",
            settings={},
            enabled=False,
        )
    )
    db.commit()
    run_detection(db, organization.id)
    db.refresh(row)
    assert row.lifecycle_state == InsightState.resolved
    assert "disabled" in (row.resolution_reason or "")


def test_concurrent_detection_runs_never_duplicate_findings(db: Session) -> None:
    organization, _user = _workspace(db, "concurrent")
    for index in range(6):
        _opportunity(db, organization, title=f"Idle {index}", days_idle=30)
    db.commit()
    failures: list[BaseException] = []

    def worker() -> None:
        session = SessionLocal()
        try:
            run_detection(session, organization.id, trigger="manual")
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            failures.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert failures == []
    keys = [row.deduplication_key for row in _findings(db, organization)]
    assert len(keys) == len(set(keys)) == 6
    for row in _findings(db, organization):
        assert _events(db, row).count("detected") == 1


# --------------------------------------------------------------------------- configuration


def test_configuration_is_validated_in_the_service_and_the_api(
    db: Session, client: TestClient
) -> None:
    organization, admin = _workspace(db, "config-admin")
    staff = make_user(db, "config-staff@example.com")
    make_membership(db, staff, organization, MembershipRole.staff)
    with pytest.raises(AppError) as error:
        save_config(db, organization.id, admin.id, {"stalled_opportunity_days": 400})
    assert error.value.status_code == 422
    with pytest.raises(AppError):
        save_config(db, organization.id, admin.id, {"unknown_setting": 1})
    base = f"/api/v1/organizations/{organization.id}/insight-config"
    session = login(client, staff.email, PASSWORD)
    headers = {"X-CSRF-Token": str(session["csrf_token"])}
    read = client.get(base, headers=headers)
    assert read.status_code == 200
    body = read.json()
    assert body["editable"] is False and body["required_role"] == "admin"
    stalled = next(item for item in body["fields"] if item["key"] == "stalled_opportunity_days")
    assert (stalled["default"], stalled["minimum"], stalled["maximum"], stalled["unit"]) == (
        14,
        1,
        365,
        "days",
    )
    assert (
        client.patch(base, json={"stalled_opportunity_days": 20}, headers=headers).status_code
        == 403
    )
    client.post("/api/v1/auth/logout", headers=headers)
    session = login(client, admin.email, PASSWORD)
    headers = {"X-CSRF-Token": str(session["csrf_token"])}
    assert (
        client.patch(base, json={"stalled_opportunity_days": 0}, headers=headers).status_code == 422
    )
    assert client.patch(base, json={"bogus": 1}, headers=headers).status_code == 422
    saved = client.patch(base, json={"stalled_opportunity_days": 20}, headers=headers)
    assert saved.status_code == 200 and saved.json()["settings"]["stalled_opportunity_days"] == 20
    assert saved.json()["editable"] is True


# --------------------------------------------------------------------------- API and isolation


def test_listing_filters_search_pagination_and_facets_are_server_side(
    db: Session, client: TestClient
) -> None:
    organization, user = _workspace(db, "listing")
    for index in range(7):
        _opportunity(db, organization, title=f"Idle {index}", days_idle=20 + index * 12)
    _task(db, organization, title="Reconcile ledger", days_overdue=5)
    db.commit()
    run_detection(db, organization.id)
    session = login(client, user.email, PASSWORD)
    headers = {"X-CSRF-Token": str(session["csrf_token"])}
    base = f"/api/v1/organizations/{organization.id}/insights"
    page = client.get(f"{base}?page_size=5&page=2&sort=priority", headers=headers).json()
    assert page["total"] == 8 and len(page["items"]) == 3 and page["page"] == 2
    assert sum(page["facets"]["detector"].values()) == 8
    assert page["last_run"]["status"] == "completed"
    searched = client.get(f"{base}?q=ledger", headers=headers).json()
    assert [item["title"] for item in searched["items"]] == [
        "Operational task overdue: Reconcile ledger"
    ]
    only_ops = client.get(
        f"{base}?category=operations&severity=medium&severity=high", headers=headers
    )
    assert all(item["category"] == "operations" for item in only_ops.json()["items"])
    assert client.get(f"{base}?sort=nope", headers=headers).status_code == 422
    assert client.get(f"{base}?detector_id=nope", headers=headers).status_code == 422
    # Facet counts ignore the facet's own filter, so the count beside a chip is what it yields.
    filtered = client.get(f"{base}?category=operations", headers=headers).json()
    assert filtered["facets"]["category"].get("sales") == 7
    coverage = client.get(f"{base}/coverage", headers=headers)
    assert coverage.status_code == 200 and coverage.json()["partial"] is False


def test_detail_explains_rule_severity_and_validates_entities(
    db: Session, client: TestClient
) -> None:
    organization, user = _workspace(db, "detail")
    opportunity = _opportunity(db, organization, days_idle=40)
    db.commit()
    run_detection(db, organization.id)
    (row,) = _findings(db, organization, "stalled_opportunity")
    session = login(client, user.email, PASSWORD)
    headers = {"X-CSRF-Token": str(session["csrf_token"])}
    base = f"/api/v1/organizations/{organization.id}/insights/{row.id}"
    detail = client.get(base, headers=headers).json()
    assert detail["rule"]["thresholds"][0]["value"] == 14
    assert detail["severity_basis"]["severity"] == detail["severity"]
    assert detail["affected_record_count"] == 1
    assert detail["entities"][0]["available"] is True
    opportunity.archived_at = NOW
    db.commit()
    detail = client.get(base, headers=headers).json()
    assert detail["entities"][0]["available"] is False


def test_findings_never_cross_organizations(db: Session, client: TestClient) -> None:
    mine, me = _workspace(db, "isolation-a")
    theirs, other = _workspace(db, "isolation-b")
    _opportunity(db, mine, title="Mine", days_idle=30)
    _opportunity(db, theirs, title="Theirs", days_idle=30)
    db.commit()
    run_detection(db, mine.id)
    run_detection(db, theirs.id)
    their_row = _findings(db, theirs)[0]
    session = login(client, me.email, PASSWORD)
    headers = {"X-CSRF-Token": str(session["csrf_token"])}
    listing = client.get(f"/api/v1/organizations/{mine.id}/insights", headers=headers).json()
    assert [item["title"] for item in listing["items"]] == ["Opportunity may be stalled: Mine"]
    searched = client.get(f"/api/v1/organizations/{mine.id}/insights?q=Theirs", headers=headers)
    assert searched.json()["total"] == 0
    for path, method in (
        (f"/api/v1/organizations/{mine.id}/insights/{their_row.id}", "get"),
        (f"/api/v1/organizations/{mine.id}/insights/{their_row.id}/acknowledge", "post"),
        (f"/api/v1/organizations/{theirs.id}/insights", "get"),
        (f"/api/v1/organizations/{theirs.id}/insights/coverage", "get"),
    ):
        response = getattr(client, method)(path, headers=headers)
        assert response.status_code == 404, (path, response.status_code)
    db.refresh(their_row)
    assert their_row.lifecycle_state == InsightState.active
    assert other.id != me.id


def test_unauthenticated_requests_are_rejected(db: Session, client: TestClient) -> None:
    organization, _user = _workspace(db, "anonymous")
    base = f"/api/v1/organizations/{organization.id}"
    assert client.get(f"{base}/insights").status_code in {401, 403}
    assert client.post(f"{base}/insights/refresh").status_code in {401, 403}
    assert client.get(f"{base}/insight-config").status_code in {401, 403}
