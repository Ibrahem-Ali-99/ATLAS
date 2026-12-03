from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.automation.models import WorkflowDefinition
from app.domains.billing.service import PLAN_DEFINITIONS, get_subscription, usage
from app.domains.identity.invitation_service import accept_invitation, create_invitation
from app.domains.identity.models import MembershipRole
from app.domains.knowledge.models import Document, DocumentStatus
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf


def _limit_plan(db: Session, organization_id: object, **limits: int) -> None:
    from sqlalchemy import select

    from app.domains.billing.models import SubscriptionPlan
    from app.domains.billing.service import ensure_plans

    ensure_plans(db)
    subscription = get_subscription(db, organization_id)  # type: ignore[arg-type]
    plan = db.scalar(
        select(SubscriptionPlan).where(SubscriptionPlan.code == subscription.plan_code)
    )
    assert plan is not None
    plan.entitlements = {**PLAN_DEFINITIONS[subscription.plan_code], **limits}
    db.commit()


def test_downgrade_does_not_delete_existing_members_or_documents(
    client: TestClient, db: Session, monkeypatch
) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "billing_provider", "sandbox")
    admin = make_user(db, "downgrade-admin@example.com")
    extra = make_user(db, "downgrade-staff@example.com")
    organization = make_organization(db, "Downgrade Org", "downgrade-org")
    make_membership(db, admin, organization, MembershipRole.admin)
    make_membership(db, extra, organization, MembershipRole.staff)
    db.add(
        Document(
            organization_id=organization.id,
            uploaded_by=admin.id,
            title="Kept",
            filename="kept.txt",
            media_type="text/plain",
            byte_size=5_000,
            storage_path="",
            status=DocumentStatus.ready,
        )
    )
    db.add(
        WorkflowDefinition(
            organization_id=organization.id,
            slug="kept-flow",
            name="Kept flow",
            active=True,
            definition={},
            created_by=admin.id,
        )
    )
    db.commit()
    session = login(client, admin.email, PASSWORD)
    headers = _csrf(session)
    path = f"/api/v1/organizations/{organization.id}/billing"
    assert (
        client.post(f"{path}/checkout", json={"plan_code": "business"}, headers=headers).status_code
        == 200
    )
    scheduled = client.post(f"{path}/checkout", json={"plan_code": "free"}, headers=headers)
    assert scheduled.status_code == 200, scheduled.text
    body = client.get(path).json()
    assert body["subscription"]["entitled_plan_code"] == "business"
    assert usage(db, organization.id)["seats"] == 2
    assert usage(db, organization.id)["knowledge_storage_bytes"] == 5_000
    assert usage(db, organization.id)["active_workflows"] == 1


def test_expired_invitation_cannot_be_accepted(db: Session) -> None:
    admin = make_user(db, "expire-admin@example.com")
    organization = make_organization(db, "Expire Org", "expire-org")
    make_membership(db, admin, organization, MembershipRole.admin)
    invitation, token = create_invitation(db, organization.id, admin.id, "expired@example.com")
    invitation.expires_at = datetime.now(UTC) - timedelta(hours=1)
    db.commit()
    try:
        accept_invitation(db, token, full_name="Expired", password=PASSWORD)
        raise AssertionError("expired invitation was accepted")
    except AppError as exc:
        assert exc.code == "invalid_invitation"


def test_staff_cannot_change_roles(client: TestClient, db: Session) -> None:
    admin = make_user(db, "role-admin@example.com")
    staff = make_user(db, "role-staff@example.com")
    organization = make_organization(db, "Role Org", "role-org")
    make_membership(db, admin, organization, MembershipRole.admin)
    membership = make_membership(db, staff, organization, MembershipRole.staff)
    session = login(client, staff.email, PASSWORD)
    denied = client.patch(
        f"/api/v1/organizations/{organization.id}/members/{membership.id}",
        json={"role": "admin"},
        headers=_csrf(session),
    )
    assert denied.status_code == 403
