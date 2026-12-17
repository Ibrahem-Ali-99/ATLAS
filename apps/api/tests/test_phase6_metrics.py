"""Business and execution metrics against a small dataset whose results are worked out by hand."""

import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.analytics.service import snapshot
from app.domains.assistant.calculations import prioritize_opportunities
from app.domains.assistant.tools import ToolContext, execute_tool
from app.domains.automation.models import WorkflowKind, WorkflowRun, WorkflowStatus
from app.domains.crm.metrics import probability_fraction
from app.domains.crm.models import Lead, LeadStatus, Opportunity
from app.domains.identity.models import MembershipRole
from app.domains.monitoring.service import diagnostics
from app.domains.provenance.origin import Origin
from tests.ai_clients import HashEmbeddingClient
from tests.factories import PASSWORD, make_membership, make_user
from tests.helpers import login
from tests.test_executions import _studio_run, _workspace


def _run(db: Session, org, status: WorkflowStatus, started: datetime, seconds: int = 0) -> None:
    db.add(
        WorkflowRun(
            organization_id=org.id,
            kind=WorkflowKind.follow_up,
            status=status,
            idempotency_key=uuid.uuid4().hex + uuid.uuid4().hex,
            payload={},
            origin=Origin.operational,
            created_at=started,
            updated_at=started + timedelta(seconds=seconds),
        )
    )


def _dataset(db: Session, org) -> None:
    """Three UTC days across a month boundary, plus one run at the end of the previous year."""

    feb = datetime(2026, 2, 28, tzinfo=UTC)
    mar = datetime(2026, 3, 1, tzinfo=UTC)
    _run(db, org, WorkflowStatus.completed, feb, 10)  # first instant of the day
    _run(db, org, WorkflowStatus.failed, mar - timedelta(microseconds=1), 20)  # last instant
    _run(db, org, WorkflowStatus.needs_attention, feb + timedelta(hours=12), 500)
    # 01:00 at +02:00 is 23:00 UTC on 28 February.
    _run(db, org, WorkflowStatus.completed, datetime.fromisoformat("2026-03-01T01:00:00+02:00"), 30)
    _run(db, org, WorkflowStatus.accepted, mar)  # first instant of the next day
    _run(db, org, WorkflowStatus.pending, mar + timedelta(hours=1))
    _run(db, org, WorkflowStatus.not_configured, mar + timedelta(hours=2))
    _run(db, org, WorkflowStatus.completed, datetime(2025, 12, 31, 23, 59, tzinfo=UTC), 5)
    db.commit()


def _period(db: Session, org, first: date, last: date) -> dict:
    return snapshot(db, org.id, start_date=first, end_date=last)["executions"]["period"]


def test_execution_outcomes_follow_exact_utc_day_boundaries(db: Session) -> None:
    org, _actor = _workspace(db)
    _dataset(db, org)

    february = _period(db, org, date(2026, 2, 28), date(2026, 2, 28))
    assert february["by_state"] == {"succeeded": 2, "failed": 1, "needs_attention": 1}
    assert (february["success_rate"], february["completed_sample"]) == (round(2 / 3, 6), 3)
    # Durations of the succeeded and failed runs only: 10, 20 and 30 seconds.
    assert february["durations"] == {"sample": 3, "median_seconds": 20.0, "average_seconds": 20.0}

    march = _period(db, org, date(2026, 3, 1), date(2026, 3, 1))
    assert march["by_state"] == {"delegated": 1, "queued": 1, "not_configured": 1}
    assert march["success_rate"] is None
    assert march["durations"] == {"sample": 0, "median_seconds": None, "average_seconds": None}

    both = _period(db, org, date(2026, 2, 28), date(2026, 3, 1))
    assert both["total"] == 7
    assert [(row["day"], row["succeeded"], row["other"]) for row in both["trend"]] == [
        ("2026-02-28", 2, 0),
        ("2026-03-01", 0, 3),
    ]
    assert _period(db, org, date(2026, 1, 1), date(2026, 1, 31))["total"] == 0
    assert _period(db, org, date(2025, 12, 31), date(2025, 12, 31))["total"] == 1


def test_probability_is_read_on_either_scale_and_never_guessed() -> None:
    assert [probability_fraction(value) for value in (None, 0, 0.4, 1, 40, 100, 101, -1)] == [
        None,
        0.0,
        0.4,
        1.0,
        0.4,
        1.0,
        None,
        None,
    ]
    ranked = prioritize_opportunities(
        [
            {"id": "low", "title": "Low", "stage": "new", "probability": 20},
            {"id": "high", "title": "High", "stage": "new", "probability": 70},
        ],
        [],
        now=datetime.now(UTC),
    )
    strong = [
        row["title"] for row in ranked["opportunities"] if "strong probability" in row["reasons"]
    ]
    assert strong == ["High"]


def test_pipeline_and_leads_keep_currencies_apart(db: Session) -> None:
    org, actor = _workspace(db)
    for status, owner in (
        (LeadStatus.new, None),
        (LeadStatus.qualified, actor.id),
        (LeadStatus.contacted, None),
        (LeadStatus.won, None),
        (LeadStatus.lost, actor.id),
    ):
        db.add(
            Lead(
                organization_id=org.id,
                title=status.value,
                status=status,
                owner_user_id=owner,
                origin=Origin.operational,
            )
        )
    for stage, currency, value, probability in (
        ("new", "USD", 1000, 0.5),
        ("qualified", "USD", 2000, 40),
        ("new", "USD", 500, None),
        ("new", "EUR", 3000, 0.2),
        ("won", "USD", 7000, 100),
        ("lost", "EUR", 100, 0),
        ("new", "GBP", None, 0.9),
    ):
        db.add(
            Opportunity(
                organization_id=org.id,
                title=f"{stage} {currency}",
                stage=stage,
                currency=currency,
                value=value,
                probability=probability,
                owner_user_id=actor.id,
            )
        )
    db.commit()

    report = snapshot(db, org.id)
    keys = ("currency", "count", "value", "weighted_value", "weighted_count")
    assert [tuple(row[key] for key in keys) for row in report["pipeline"]["open"]] == [
        ("EUR", 1, 3000.0, 600.0, 1),
        ("GBP", 1, None, None, 0),
        ("USD", 3, 3500.0, 1300.0, 2),
    ]
    metrics = report["lead_metrics"]
    assert (metrics["total"], metrics["active"], metrics["unassigned_active"]) == (5, 3, 2)


def test_every_surface_agrees_and_studio_runs_stay_with_administrators(
    client: TestClient, db: Session
) -> None:
    org, actor = _workspace(db)
    staff = make_user(db, f"staff-{uuid.uuid4().hex[:8]}@example.com")
    make_membership(db, staff, org, MembershipRole.staff)
    now = datetime.now(UTC)
    _run(db, org, WorkflowStatus.failed, now - timedelta(minutes=3))
    _run(db, org, WorkflowStatus.needs_attention, now - timedelta(minutes=2))
    _run(db, org, WorkflowStatus.completed, now - timedelta(minutes=1))
    db.commit()
    _studio_run(db, org, actor)  # one succeeded Studio run

    base = f"/api/v1/organizations/{org.id}"
    # (user, role, runs, succeeded, success rate)
    for user, role, total, succeeded, rate in (
        (actor, MembershipRole.admin, 4, 2, round(2 / 3, 6)),
        (staff, MembershipRole.staff, 3, 1, 0.5),
    ):
        login(client, user.email, PASSWORD)
        listed = client.get(f"{base}/executions").json()
        analytics = client.get(f"{base}/analytics?scope=all").json()["executions"]
        monitoring = client.get(f"{base}/diagnostics?scope=all").json()["executions"]
        assert listed["total"] == analytics["period"]["total"] == total
        assert listed["state_counts"] == analytics["current_by_state"] == monitoring["by_state"]
        assert listed["state_counts"]["succeeded"] == succeeded
        assert analytics["period"]["success_rate"] == rate
        assert analytics["period"]["studio_included"] is (role == MembershipRole.admin)
        assert monitoring["problems_total"] == 2

        context = ToolContext(
            db=db,
            organization_id=org.id,
            user_id=user.id,
            role=role,
            embedder=HashEmbeddingClient(),
        )
        investigated = execute_tool(context, "workflow_investigation", {"days": 1}).payload
        assert investigated["run_totals"] == {
            "failed": 1,
            "needs_attention": 1,
            "succeeded": succeeded,
        }
        listing = execute_tool(context, "list_workflow_runs", {"failed_only": True}).payload
        assert sorted(row["status"] for row in listing["runs"]) == ["failed", "needs_attention"]
        counts = execute_tool(context, "business_analytics", {}).payload
        assert (counts["failed_runs"], counts["uncertain_runs"]) == (1, 1)

        exported = client.get(f"{base}/analytics/export?scope=all&report=executions")
        assert len(exported.text.strip().splitlines()) == total + 1


def test_empty_workspace_reports_unavailable_values_and_rejects_bad_ranges(
    client: TestClient, db: Session
) -> None:
    org, actor = _workspace(db)
    report = snapshot(db, org.id)
    assert report["executions"]["period"]["total"] == 0
    assert report["executions"]["period"]["success_rate"] is None
    assert report["pipeline"]["open"] == []
    assert diagnostics(db, org.id)["workers"] == []

    login(client, actor.email, PASSWORD)
    url = f"/api/v1/organizations/{org.id}/analytics?period=custom"
    assert client.get(f"{url}&start_date=2026-03-02&end_date=2026-03-01").status_code == 422
    assert client.get(f"{url}&start_date=2026-03-01&end_date=2026-03-01").status_code == 200
