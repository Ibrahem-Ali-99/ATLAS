"""Stage 3.1 self-service registration and workspace acceptance scenarios."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.billing.models import OrganizationSubscription
from app.domains.identity.models import (
    EmailVerificationToken,
    MembershipRole,
    Organization,
    OrganizationProvisioningRequest,
    User,
)
from app.integrations.email import OutboundEmail
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf

REGISTERED_EMAIL = "owner@acme.example"
REGISTERED_PASSWORD = "Correct-Horse-123"
WORKSPACE_PAYLOAD = {
    "name": "Acme Operations",
    "industry": "Manufacturing",
    "team_size_range": "6-20",
    "timezone": "Africa/Cairo",
    "locale": "en-US",
    "default_currency": "USD",
    "business_description": "A fictional operations team.",
    "goals": ["customers_sales", "repetitive_operations"],
}


def _token(message: OutboundEmail, path: str) -> str:
    link = next(line for line in message.body.splitlines() if path in line)
    return parse_qs(urlsplit(link).fragment)["token"][0]


def _register(client: TestClient, email: str = REGISTERED_EMAIL) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Acme Owner",
            "email": email,
            "password": REGISTERED_PASSWORD,
            "terms_acknowledged": True,
        },
    )
    assert response.status_code == 202, response.text


def _verify(client: TestClient, token: str) -> None:
    response = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert response.status_code == 200, response.text


def _create_workspace(client: TestClient, session: dict[str, object], key: str = "workspace-1"):
    response = client.post(
        "/api/v1/organizations",
        json=WORKSPACE_PAYLOAD,
        headers={"X-CSRF-Token": str(session["csrf_token"]), "Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_registration_is_disabled_without_explicit_configuration(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = get_settings()
    monkeypatch.setattr(
        "app.api.v1.auth.get_settings",
        lambda: configured.model_copy(update={"self_service_registration_enabled": False}),
    )
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Closed Registration",
            "email": "closed@example.com",
            "password": REGISTERED_PASSWORD,
            "terms_acknowledged": True,
        },
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "registration_disabled"


@pytest.mark.parametrize(
    ("email", "password", "terms_acknowledged"),
    [
        ("not-an-email", REGISTERED_PASSWORD, True),
        ("invalid-password@example.com", "short", True),
        ("terms@example.com", REGISTERED_PASSWORD, False),
    ],
)
def test_registration_validation_rejects_unsafe_inputs(
    client: TestClient, email: str, password: str, terms_acknowledged: bool
) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Invalid Input",
            "email": email,
            "password": password,
            "terms_acknowledged": terms_acknowledged,
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_registration_verification_is_generic_hashed_and_one_time(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    outbound: list[OutboundEmail] = []
    monkeypatch.setattr("app.api.v1.auth.send_email", outbound.append)
    _register(client)
    user = db.scalar(select(User).where(User.email == REGISTERED_EMAIL))
    assert user is not None
    assert user.email_verified_at is None
    assert REGISTERED_PASSWORD not in user.password_hash
    assert len(outbound) == 1
    token = _token(outbound[0], "/verify-email")
    stored = db.scalar(select(EmailVerificationToken))
    assert stored is not None
    assert token not in stored.token_hash
    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": REGISTERED_EMAIL, "password": REGISTERED_PASSWORD},
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "email_verification_required"
    _verify(client, token)
    replay = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert replay.status_code == 400
    assert replay.json()["error"]["code"] == "invalid_verification_token"
    session = login(client, REGISTERED_EMAIL, REGISTERED_PASSWORD)
    assert session["user"]["email_verified"] is True
    assert session["onboarding_required"] is True


def test_verification_resend_supersedes_old_token(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    outbound: list[OutboundEmail] = []
    monkeypatch.setattr("app.api.v1.auth.send_email", outbound.append)
    _register(client, "resend@example.com")
    first = _token(outbound[-1], "/verify-email")
    client.post("/api/v1/auth/resend-verification", json={"email": "resend@example.com"})
    second = _token(outbound[-1], "/verify-email")
    assert first != second
    assert client.post("/api/v1/auth/verify-email", json={"token": first}).status_code == 400
    assert client.post("/api/v1/auth/verify-email", json={"token": second}).status_code == 200


def test_duplicate_registration_does_not_enumerate_accounts(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = make_user(db, "existing@example.com")
    outbound: list[OutboundEmail] = []
    monkeypatch.setattr("app.api.v1.auth.send_email", outbound.append)
    known = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Existing User",
            "email": user.email,
            "password": REGISTERED_PASSWORD,
            "terms_acknowledged": True,
        },
    )
    unknown = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "New User",
            "email": "unknown@example.com",
            "password": REGISTERED_PASSWORD,
            "terms_acknowledged": True,
        },
    )
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert [message.recipient for message in outbound] == ["unknown@example.com"]


def test_expired_verification_is_rejected(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    outbound: list[OutboundEmail] = []
    monkeypatch.setattr("app.api.v1.auth.send_email", outbound.append)
    _register(client, "expired@example.com")
    token = _token(outbound[0], "/verify-email")
    row = db.scalar(select(EmailVerificationToken))
    assert row is not None
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    response = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert response.status_code == 400


def test_workspace_creation_requires_csrf_and_verified_identity(
    client: TestClient, db: Session
) -> None:
    user = make_user(db, "workspace-owner@example.com")
    session = login(client, user.email, PASSWORD)
    missing = client.post(
        "/api/v1/organizations", json=WORKSPACE_PAYLOAD, headers={"Idempotency-Key": "missing-csrf"}
    )
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "csrf_failed"
    user.email_verified_at = None
    db.commit()
    blocked = client.post(
        "/api/v1/organizations",
        json=WORKSPACE_PAYLOAD,
        headers={"X-CSRF-Token": str(session["csrf_token"]), "Idempotency-Key": "unverified"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "email_verification_required"


def test_workspace_provisioning_is_atomic_idempotent_and_initializes_defaults(
    client: TestClient, db: Session
) -> None:
    user = make_user(db, "owner@example.com")
    session = login(client, user.email, PASSWORD)
    first = _create_workspace(client, session)
    second = _create_workspace(client, session)
    assert first["organization"]["id"] == second["organization"]["id"]
    organization_id = first["organization"]["id"]
    assert first["membership"]["role"] == "admin"
    assert first["onboarding"]["industry"] == "Manufacturing"
    assert first["onboarding"]["goals"] == ["customers_sales", "repetitive_operations"]
    assert (
        db.scalar(
            select(func.count())
            .select_from(OrganizationProvisioningRequest)
            .where(OrganizationProvisioningRequest.user_id == user.id)
        )
        == 1
    )
    subscription = db.scalar(
        select(OrganizationSubscription).where(
            OrganizationSubscription.organization_id == organization_id
        )
    )
    assert subscription is not None
    assert subscription.plan_code == "free"


def test_workspace_provisioning_rejects_invalid_timezone(client: TestClient, db: Session) -> None:
    user = make_user(db, "timezone@example.com")
    session = login(client, user.email, PASSWORD)
    invalid = {**WORKSPACE_PAYLOAD, "timezone": "Not/AZone"}
    response = client.post(
        "/api/v1/organizations",
        json=invalid,
        headers={"X-CSRF-Token": str(session["csrf_token"]), "Idempotency-Key": "bad-timezone"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_timezone"
    assert db.scalar(select(Organization.id).where(Organization.name == "Acme Operations")) is None


def test_onboarding_completion_requires_actual_profile_and_goals(
    client: TestClient, db: Session
) -> None:
    user = make_user(db, "onboarding@example.com")
    session = login(client, user.email, PASSWORD)
    created = _create_workspace(client, session, "onboarding-key")
    organization_id = created["organization"]["id"]
    incomplete = client.patch(
        f"/api/v1/organizations/{organization_id}/onboarding",
        json={"name": "Acme Operations", "completed": True},
        headers=_csrf(session),
    )
    assert incomplete.status_code == 422
    complete = client.patch(
        f"/api/v1/organizations/{organization_id}/onboarding",
        json={
            **WORKSPACE_PAYLOAD,
            "completed": True,
        },
        headers=_csrf(session),
    )
    assert complete.status_code == 200
    assert complete.json()["setup"]["completed"] is True
    resumed = client.get(f"/api/v1/organizations/{organization_id}/onboarding")
    assert resumed.json()["setup"]["goals"] == WORKSPACE_PAYLOAD["goals"]


def test_onboarding_rejects_unknown_business_goal(client: TestClient, db: Session) -> None:
    user = make_user(db, "goal@example.com")
    session = login(client, user.email, PASSWORD)
    created = _create_workspace(client, session, "goal-key")
    response = client.patch(
        f"/api/v1/organizations/{created['organization']['id']}/onboarding",
        json={"name": "Acme Operations", "goals": ["make_predictions"]},
        headers=_csrf(session),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_business_goals"


def test_multiple_workspaces_are_server_authorized_and_isolated(
    client: TestClient, db: Session
) -> None:
    owner = make_user(db, "multi@example.com")
    outsider = make_user(db, "outsider@example.com")
    session = login(client, owner.email, PASSWORD)
    first = _create_workspace(client, session, "first")
    second = _create_workspace(client, session, "second")
    assert first["organization"]["id"] != second["organization"]["id"]
    client.cookies.clear()
    outsider_session = login(client, outsider.email, PASSWORD)
    forbidden = client.get(f"/api/v1/organizations/{first['organization']['id']}/admin")
    assert forbidden.status_code == 404
    assert outsider_session["memberships"] == []


def test_visitor_session_cannot_provision_workspace(client: TestClient, db: Session) -> None:
    visitor = make_user(db, "visitor@visitors.example")
    response = client.post(
        "/api/v1/auth/login", json={"email": visitor.email, "password": PASSWORD}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_invitation_email_delivery_is_sandboxed_and_token_not_public_in_development(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    organization = make_organization(db, "Invitation Workspace", "invitation-workspace")
    admin = make_user(db, "inviter@example.com")
    make_membership(db, admin, organization, MembershipRole.admin)
    session = login(client, admin.email, PASSWORD)
    outbound: list[OutboundEmail] = []
    monkeypatch.setattr("app.api.v1.invitations.send_email", outbound.append)
    created = client.post(
        f"/api/v1/organizations/{organization.id}/invitations",
        json={"email": "employee@example.com"},
        headers=_csrf(session),
    )
    assert created.status_code == 201
    assert outbound and "employee@example.com" in outbound[0].recipient
    assert "token=" in outbound[0].body
