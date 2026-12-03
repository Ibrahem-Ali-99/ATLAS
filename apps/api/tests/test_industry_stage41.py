import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.identity.models import MembershipRole
from app.domains.industry.catalog import PACKS
from app.domains.platform.service import (
    grant_platform_operator,
    is_platform_operator,
    revoke_platform_operator,
)
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf
from tests.test_saas_onboarding_stage31 import WORKSPACE_PAYLOAD


def test_catalog_lists_versioned_packs(client: TestClient, db: Session) -> None:
    user = make_user(db, "catalog@example.com")
    login(client, user.email, PASSWORD)
    response = client.get("/api/v1/industry/catalog")
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["items"]}
    assert ids == {
        "general-business",
        "professional-services",
        "real-estate",
        "digital-agency",
    }
    assert all(item["version"] == "1.0" for item in response.json()["items"])
    assert "general-business" in PACKS


def test_new_workspace_applies_professional_services_pack(client: TestClient, db: Session) -> None:
    user = make_user(db, "ps-owner@example.com")
    session = login(client, user.email, PASSWORD)
    created = client.post(
        "/api/v1/organizations",
        json={**WORKSPACE_PAYLOAD, "industry_pack_id": "professional-services"},
        headers={**_csrf(session), "Idempotency-Key": "ps-pack-1"},
    )
    assert created.status_code == 201, created.text
    org_id = created.json()["organization"]["id"]
    industry = client.get(f"/api/v1/organizations/{org_id}/industry")
    assert industry.status_code == 200
    body = industry.json()
    assert body["state"]["pack_id"] == "professional-services"
    stages = client.get(f"/api/v1/organizations/{org_id}/pipeline/stages")
    keys = [row["key"] for row in stages.json()]
    assert keys[-2:] == ["won", "lost"]
    assert "proposal_sent" in keys
    fields = client.get(f"/api/v1/organizations/{org_id}/crm-fields?entity_type=lead")
    assert "requested_service" in {item["key"] for item in fields.json()["items"]}
    again = client.post(
        f"/api/v1/organizations/{org_id}/industry/apply",
        json={"pack_id": "professional-services"},
        headers=_csrf(session),
    )
    assert again.status_code == 200
    assert again.json()["state"]["pack_version"] == "1.0"


def test_existing_pipeline_conflict_is_not_overwritten(client: TestClient, db: Session) -> None:
    admin = make_user(db, "conflict@example.com")
    organization = make_organization(db, "Existing Firm", "existing-firm")
    make_membership(db, admin, organization, MembershipRole.admin)
    session = login(client, admin.email, PASSWORD)
    headers = _csrf(session)
    created = client.post(
        f"/api/v1/organizations/{organization.id}/pipeline/stages",
        json={"label": "Custom Stage", "position": 0, "probability": 0.1},
        headers=headers,
    )
    assert created.status_code == 201
    preview = client.post(
        f"/api/v1/organizations/{organization.id}/industry/preview",
        json={"pack_id": "professional-services"},
        headers=headers,
    )
    assert preview.status_code == 200
    assert preview.json()["conflicts"]
    applied = client.post(
        f"/api/v1/organizations/{organization.id}/industry/apply",
        json={"pack_id": "professional-services"},
        headers=headers,
    )
    assert applied.status_code == 409
    assert applied.json()["error"]["code"] == "industry_pack_conflict"
    stages = client.get(f"/api/v1/organizations/{organization.id}/pipeline/stages")
    assert stages.json()[0]["key"] == "custom-stage"


def test_custom_fields_validate_and_stay_tenant_scoped(client: TestClient, db: Session) -> None:
    owner = make_user(db, "fields@example.com")
    outsider = make_user(db, "other-fields@example.com")
    session = login(client, owner.email, PASSWORD)
    created = client.post(
        "/api/v1/organizations",
        json={
            **WORKSPACE_PAYLOAD,
            "name": "Field Firm",
            "industry_pack_id": "professional-services",
        },
        headers={**_csrf(session), "Idempotency-Key": "fields-1"},
    )
    org_id = created.json()["organization"]["id"]
    headers = _csrf(session)
    company = client.post(
        f"/api/v1/organizations/{org_id}/companies",
        json={"name": "Northbridge Client"},
        headers=headers,
    )
    company_id = company.json()["id"]
    saved = client.put(
        f"/api/v1/organizations/{org_id}/company/{company_id}/fields",
        json={"values": {"company_size": "21-100", "client_category": "Prospect"}},
        headers=headers,
    )
    assert saved.status_code == 200
    assert saved.json()["values"]["company_size"] == "21-100"
    invalid = client.put(
        f"/api/v1/organizations/{org_id}/company/{company_id}/fields",
        json={"values": {"company_size": "planet-sized"}},
        headers=headers,
    )
    assert invalid.status_code == 422
    secret = client.put(
        f"/api/v1/organizations/{org_id}/company/{company_id}/fields",
        json={"values": {"client_category": "sk_live_not_allowed"}},
        headers=headers,
    )
    assert secret.status_code == 422
    other = make_organization(db, "Other", "other-fields-org")
    make_membership(db, outsider, other, MembershipRole.admin)
    login(client, outsider.email, PASSWORD)
    denied = client.get(f"/api/v1/organizations/{org_id}/company/{company_id}/fields")
    assert denied.status_code in {403, 404}


def test_unknown_pack_and_version_are_rejected(client: TestClient, db: Session) -> None:
    user = make_user(db, "badpack@example.com")
    login(client, user.email, PASSWORD)
    missing = client.get("/api/v1/industry/packs/manufacturing")
    assert missing.status_code == 404
    session = login(client, user.email, PASSWORD)
    created = client.post(
        "/api/v1/organizations",
        json={**WORKSPACE_PAYLOAD, "name": "Version Firm", "industry_pack_id": "general-business"},
        headers={**_csrf(session), "Idempotency-Key": "version-1"},
    )
    org_id = created.json()["organization"]["id"]
    bad_version = client.post(
        f"/api/v1/organizations/{org_id}/industry/preview",
        json={"pack_id": "general-business", "version": "9.9"},
        headers=_csrf(session),
    )
    assert bad_version.status_code == 422


def test_pack_application_does_not_activate_workflows(client: TestClient, db: Session) -> None:
    user = make_user(db, "no-auto@example.com")
    session = login(client, user.email, PASSWORD)
    created = client.post(
        "/api/v1/organizations",
        json={
            **WORKSPACE_PAYLOAD,
            "name": "Quiet Firm",
            "industry_pack_id": "professional-services",
        },
        headers={**_csrf(session), "Idempotency-Key": "quiet-1"},
    )
    org_id = created.json()["organization"]["id"]
    studio = client.get(f"/api/v1/organizations/{org_id}/automation-studio/workflows")
    assert studio.status_code == 200
    assert studio.json() == []


def test_revoked_operator_is_not_regranted_from_bootstrap_email(
    client: TestClient, db: Session, monkeypatch
) -> None:
    from app.core.config import get_settings

    operator = make_user(db, "bootstrap-op@example.com")
    monkeypatch.setattr(get_settings(), "platform_operator_emails", operator.email)
    assert is_platform_operator(db, operator) is True
    revoke_platform_operator(db, operator, reason="Access no longer required")
    db.commit()
    assert is_platform_operator(db, operator) is False
    login(client, operator.email, PASSWORD)
    denied = client.get("/api/v1/platform/overview")
    assert denied.status_code == 403
    grant_platform_operator(db, operator, reason="Restored after configuration review")
    db.commit()
    assert is_platform_operator(db, operator) is True


def test_default_workspace_uses_general_business_pack(client: TestClient, db: Session) -> None:
    user = make_user(db, "general-pack@example.com")
    session = login(client, user.email, PASSWORD)
    created = client.post(
        "/api/v1/organizations",
        json={**WORKSPACE_PAYLOAD, "name": "General Firm"},
        headers={**_csrf(session), "Idempotency-Key": "general-1"},
    )
    assert created.status_code == 201, created.text
    org_id = created.json()["organization"]["id"]
    industry = client.get(f"/api/v1/organizations/{org_id}/industry")
    assert industry.json()["state"]["pack_id"] == "general-business"
    stages = [
        row["key"] for row in client.get(f"/api/v1/organizations/{org_id}/pipeline/stages").json()
    ]
    assert stages == ["new", "contacted", "qualified", "unqualified", "won", "lost"]


def test_suspended_workspace_cannot_apply_an_industry_pack(client: TestClient, db: Session) -> None:
    from app.domains.identity.lifecycle import suspend_workspace
    from app.domains.identity.models import Organization

    user = make_user(db, "suspended-pack@example.com")
    session = login(client, user.email, PASSWORD)
    created = client.post(
        "/api/v1/organizations",
        json={**WORKSPACE_PAYLOAD, "name": "Suspended Firm"},
        headers={**_csrf(session), "Idempotency-Key": "suspended-1"},
    )
    org_id = created.json()["organization"]["id"]
    organization = db.get(Organization, uuid.UUID(org_id))
    assert organization is not None
    suspend_workspace(organization, "Qualification")
    db.commit()
    applied = client.post(
        f"/api/v1/organizations/{org_id}/industry/apply",
        json={"pack_id": "professional-services"},
        headers=_csrf(session),
    )
    assert applied.status_code == 403
    assert applied.json()["error"]["code"] == "workspace_suspended"
