"""Periodic Intelligence detection is coordinated through the shared database.

Each API process that starts background workers evaluates detection on its own clock.
These tests model a second process with a second session against the same database.
"""

from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.domains.intelligence.models import InsightDetectionRun
from app.domains.intelligence.service import run_all_organizations, run_detection
from tests.factories import make_organization


def _periodic_runs(db: Session) -> list[InsightDetectionRun]:
    db.expire_all()
    return list(
        db.scalars(
            select(InsightDetectionRun).where(InsightDetectionRun.trigger == "periodic")
        ).all()
    )


def test_second_process_does_not_repeat_a_recent_periodic_cycle(db: Session) -> None:
    first = make_organization(db, "Periodic One", "periodic-one")
    second = make_organization(db, "Periodic Two", "periodic-two")

    assert run_all_organizations(db) == 2

    other_process = SessionLocal()
    try:
        assert run_all_organizations(other_process) == 0
    finally:
        other_process.close()

    runs = _periodic_runs(db)
    assert sorted(str(run.organization_id) for run in runs) == sorted(
        [str(first.id), str(second.id)]
    )


def test_periodic_cycle_resumes_once_the_interval_has_elapsed(db: Session) -> None:
    organization = make_organization(db, "Periodic Due", "periodic-due")
    assert run_all_organizations(db) == 1
    db.execute(
        update(InsightDetectionRun)
        .where(InsightDetectionRun.organization_id == organization.id)
        .values(started_at=InsightDetectionRun.started_at - timedelta(minutes=6))
    )
    db.commit()

    assert run_all_organizations(db) == 1
    assert len(_periodic_runs(db)) == 2


def test_manual_detection_does_not_consume_the_periodic_slot(db: Session) -> None:
    organization = make_organization(db, "Periodic Manual", "periodic-manual")
    run_detection(db, organization.id, trigger="manual")

    assert run_all_organizations(db) == 1
    assert len(_periodic_runs(db)) == 1


def test_each_workspace_is_scheduled_independently(db: Session) -> None:
    recent = make_organization(db, "Periodic Recent", "periodic-recent")
    assert run_all_organizations(db) == 1
    make_organization(db, "Periodic New", "periodic-new")

    assert run_all_organizations(db) == 1
    runs = _periodic_runs(db)
    assert len(runs) == 2
    assert sum(1 for run in runs if run.organization_id == recent.id) == 1


def test_worker_checks_between_intervals_do_not_add_periodic_runs(db: Session) -> None:
    from app.domains.automation.worker import run_once

    make_organization(db, "Periodic Worker", "periodic-worker")
    run_once(evaluate_intelligence=True)
    run_once(evaluate_intelligence=True)

    assert len(_periodic_runs(db)) == 1
