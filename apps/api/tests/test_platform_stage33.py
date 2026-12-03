from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.billing.service import PLAN_DEFINITIONS, get_subscription
from app.domains.identity.models import Membership, MembershipRole
from app.domains.platform.service import grant_platform_operator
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


def test_ordinary_admin_cannot_access_platform_routes(client: TestClient, db: Session) -> None:
    admin = make_user(db, "org-admin@example.com")
    organization = make_organization(db, "Customer Org", "customer-org")
    make_membership(db, admin, organization, MembershipRole.admin)
    session = login(client, admin.email, PASSWORD)
    headers = _csrf(session)
    denied = client.get("/api/v1/platform/overview")
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "forbidden"
    forbidden = client.post(
        f"/api/v1/platform/organizations/{organization.id}/suspend",
        json={"reason": "attempted escalation"},
        headers=headers,
    )
    assert forbidden.status_code == 403


def test_operator_can_suspend_and_restore_without_changing_subscription(
    client: TestClient, db: Session, monkeypatch
) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "billing_provider", "sandbox")
    operator_user = make_user(db, "operator@example.com")
    admin = make_user(db, "held-admin@example.com")
    organization = make_organization(db, "Held Org", "held-org")
    make_membership(db, admin, organization, MembershipRole.admin)
    grant_platform_operator(db, operator_user, reason="Qualified Stage 3.3 operator")
    db.commit()
    member = login(client, admin.email, PASSWORD)
    member_headers = _csrf(member)
    path = f"/api/v1/organizations/{organization.id}"
    upgraded = client.post(
        f"{path}/billing/checkout", json={"plan_code": "starter"}, headers=member_headers
    )
    assert upgraded.status_code == 200, upgraded.text
    before = client.get(f"{path}/billing").json()["subscription"]["entitled_plan_code"]
    operator = login(client, operator_user.email, PASSWORD)
    headers = _csrf(operator)
    suspended = client.post(
        f"/api/v1/platform/organizations/{organization.id}/suspend",
        json={"reason": "Abuse review for disposable workspace"},
        headers=headers,
    )
    assert suspended.status_code == 200, suspended.text
    assert suspended.json()["lifecycle_status"] == "suspended"
    member = login(client, admin.email, PASSWORD)
    member_headers = _csrf(member)
    blocked = client.post(f"{path}/companies", json={"name": "Should Fail"}, headers=member_headers)
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "workspace_suspended"
    readable = client.get(f"{path}/billing")
    assert readable.status_code == 200
    operator = login(client, operator_user.email, PASSWORD)
    headers = _csrf(operator)
    restored = client.post(
        f"/api/v1/platform/organizations/{organization.id}/restore",
        json={"reason": "Review completed for disposable workspace"},
        headers=headers,
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["lifecycle_status"] == "active"
    assert restored.json()["plan_code"] == before
    events = client.get("/api/v1/platform/events").json()
    assert {item["action"] for item in events} >= {"workspace_suspended", "workspace_restored"}
    member = login(client, admin.email, PASSWORD)
    member_headers = _csrf(member)
    created = client.post(
        f"{path}/companies", json={"name": "Restored Company"}, headers=member_headers
    )
    assert created.status_code == 201, created.text


def test_cross_tenant_billing_and_usage_are_hidden(client: TestClient, db: Session) -> None:
    left_admin = make_user(db, "left-admin@example.com")
    right_admin = make_user(db, "right-admin@example.com")
    left = make_organization(db, "Left Org", "left-org")
    right = make_organization(db, "Right Org", "right-org")
    make_membership(db, left_admin, left, MembershipRole.admin)
    make_membership(db, right_admin, right, MembershipRole.admin)
    session = login(client, left_admin.email, PASSWORD)
    headers = _csrf(session)
    missing = client.get(f"/api/v1/organizations/{right.id}/billing")
    assert missing.status_code == 404
    denied = client.post(
        f"/api/v1/organizations/{right.id}/billing/checkout",
        json={"plan_code": "business"},
        headers=headers,
    )
    assert denied.status_code == 404


def test_invitation_revoke_prevents_replay(client: TestClient, db: Session) -> None:
    admin = make_user(db, "invite-admin@example.com")
    organization = make_organization(db, "Invite Org", "invite-org")
    make_membership(db, admin, organization, MembershipRole.admin)
    session = login(client, admin.email, PASSWORD)
    headers = _csrf(session)
    created = client.post(
        f"/api/v1/organizations/{organization.id}/invitations",
        json={"email": "new-seat@example.com"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    token = created.json()["token"]
    revoked = client.post(
        f"/api/v1/organizations/{organization.id}/invitations/{created.json()['id']}/revoke",
        headers=headers,
    )
    assert revoked.status_code == 200, revoked.text
    replay = client.post(
        "/api/v1/invitations/accept",
        json={"token": token, "full_name": "New Seat", "password": PASSWORD},
    )
    assert replay.status_code == 400
    from sqlalchemy import func, select

    seats = db.scalar(
        select(func.count(Membership.id)).where(Membership.organization_id == organization.id)
    )
    assert seats == 1


def test_csrf_is_required_for_platform_suspension(client: TestClient, db: Session) -> None:
    operator_user = make_user(db, "csrf-operator@example.com")
    organization = make_organization(db, "CSRF Org", "csrf-org")
    grant_platform_operator(db, operator_user, reason="Operator fixture")
    db.commit()
    login(client, operator_user.email, PASSWORD)
    denied = client.post(
        f"/api/v1/platform/organizations/{organization.id}/suspend",
        json={"reason": "Missing CSRF should fail"},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "csrf_failed"
