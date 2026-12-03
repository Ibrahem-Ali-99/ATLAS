"""Prepare Summit Lane Group for owner recording: plan headroom and workflow slots."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
_ENV_FILE = _REPO_ROOT / "var" / "review" / "review.env"


def _prime_review_env() -> None:
    for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = line.split("=", 1)
        os.environ[key.strip()] = value.strip().strip('"').strip("'")


def main() -> int:
    _prime_review_env()
    from sqlalchemy import func, select

    from app.core.database import SessionLocal
    from app.domains.automation.models import AutomationStudioWorkflow, WorkflowDefinition
    from app.domains.billing.models import UsageLedgerEntry
    from app.domains.billing.service import change_subscription, usage
    from app.domains.identity.models import Membership, MembershipRole, Organization, User
    from app.scripts.review_client import review_owner_credentials

    db = SessionLocal()
    try:
        owner_email, _password = review_owner_credentials()
        owner = db.scalar(select(User).where(User.email == owner_email))
        organization = db.scalar(select(Organization).where(Organization.slug == "atlas-demo"))
        if owner is None or organization is None:
            raise RuntimeError("review flagship workspace missing")
        membership = db.scalar(
            select(Membership).where(
                Membership.user_id == owner.id,
                Membership.organization_id == organization.id,
                Membership.role == MembershipRole.admin,
            )
        )
        if membership is None:
            raise RuntimeError("review owner is not an admin on atlas-demo")
        change_subscription(db, organization.id, owner.id, "starter", "monthly")
        active = db.scalars(
            select(AutomationStudioWorkflow)
            .where(
                AutomationStudioWorkflow.organization_id == organization.id,
                AutomationStudioWorkflow.status == "active",
            )
            .order_by(AutomationStudioWorkflow.updated_at.desc())
        ).all()
        for studio_workflow in active:
            studio_workflow.status = "disabled"
        legacy = db.scalars(
            select(WorkflowDefinition).where(
                WorkflowDefinition.organization_id == organization.id,
                WorkflowDefinition.active.is_(True),
            )
        ).all()
        for legacy_workflow in legacy:
            legacy_workflow.active = False
        db.flush()
        used = db.scalar(
            select(func.coalesce(func.sum(UsageLedgerEntry.quantity), 0)).where(
                UsageLedgerEntry.organization_id == organization.id,
                UsageLedgerEntry.resource_type == "ai_requests",
                UsageLedgerEntry.state == "completed",
            )
        )
        entitlements = usage(db, organization.id)
        print(
            f"plan=starter active_workflows_disabled={len(active)} "
            f"active_workflows_now={entitlements.get('active_workflows')} "
            f"ai_requests_completed={used}"
        )
        db.commit()
    finally:
        db.close()
    print("prepare_review_recording=1")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
