"""A pending approval past its deadline can no longer be decided, so it is not waiting."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256

from sqlalchemy.orm import Session

from app.domains.agents.models import AgentRun, RunStatus
from app.domains.analytics.service import snapshot
from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.crm.models import Inquiry
from app.domains.executions.service import ExecutionFilter, summarize
from app.domains.identity.models import MembershipRole
from app.domains.intelligence.service import _approval_bottlenecks, _context
from app.domains.monitoring.service import _activity
from app.domains.platform.service import overview
from app.domains.provenance.origin import DataScope, Origin
from tests.factories import make_membership, make_organization, make_user


def test_expired_pending_approvals_are_not_counted_as_waiting(db: Session) -> None:
    now = datetime.now(UTC)
    user = make_user(db, "expiry-admin@example.com")
    organization = make_organization(db, "Expiry Test", "expiry-test")
    make_membership(db, user, organization, MembershipRole.admin)
    inquiry = Inquiry(
        organization_id=organization.id,
        subject="Intake",
        body="A recorded inquiry.",
        origin=Origin.operational,
    )
    db.add(inquiry)
    db.flush()
    run = AgentRun(
        organization_id=organization.id,
        inquiry_id=inquiry.id,
        started_by=user.id,
        status=RunStatus.awaiting_approval,
        origin=Origin.operational,
    )
    db.add(run)
    db.flush()
    waiting, lapsed = (
        Approval(
            organization_id=organization.id,
            run_id=run.id,
            requested_by=user.id,
            action_type=action_type,
            position=position,
            payload={"status": "qualified"},
            payload_hash=sha256(f"approval-{position}".encode()).hexdigest(),
            status=ApprovalStatus.pending,
            expires_at=expires_at,
            created_at=now - timedelta(days=5),
            origin=Origin.operational,
        )
        for position, (action_type, expires_at) in enumerate(
            (
                (ActionType.update_lead, now + timedelta(days=1)),
                (ActionType.create_lead, now - timedelta(hours=1)),
            )
        )
    )
    db.add_all([waiting, lapsed])
    db.commit()

    assert snapshot(db, organization.id)["approvals"]["pending"] == 1
    assert overview(db)["pending_approvals"] == 1
    monitored = _activity(db, organization.id, DataScope.operational, now)
    assert monitored["approvals"]["pending"] == 1
    findings = _approval_bottlenecks(_context(db, organization.id)).candidates
    assert [f.evidence[0]["record_id"] for f in findings] == [str(waiting.id)]

    # A run whose only approval lapsed is expired, not still awaiting one.
    stale = AgentRun(
        organization_id=organization.id,
        inquiry_id=inquiry.id,
        started_by=user.id,
        status=RunStatus.awaiting_approval,
        origin=Origin.operational,
    )
    db.add(stale)
    db.flush()
    lapsed.run_id = stale.id
    db.commit()

    states = summarize(db, organization.id, ExecutionFilter()).by_state
    assert states == {"awaiting_approval": 1, "expired": 1}
