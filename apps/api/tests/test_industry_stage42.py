from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.demo.digital_agency_workspace import seed_digital_agency_workspace
from app.domains.demo.real_estate_workspace import seed_real_estate_workspace
from app.domains.identity.models import MembershipRole
from app.domains.industry.catalog import DIGITAL_AGENCY, PACKS, REAL_ESTATE, get_pack
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf
from tests.test_saas_onboarding_stage31 import WORKSPACE_PAYLOAD


def _create_pack_workspace(client: TestClient, session, name: str, pack_id: str, key: str) -> str:
    created = client.post(
        "/api/v1/organizations",
        json={**WORKSPACE_PAYLOAD, "name": name, "industry_pack_id": pack_id},
        headers={**_csrf(session), "Idempotency-Key": key},
    )
    assert created.status_code == 201, created.text
    return created.json()["organization"]["id"]


def test_new_packs_are_complete_versioned_contracts() -> None:
    assert set(PACKS) == {
        "general-business",
        "professional-services",
        "real-estate",
        "digital-agency",
    }
    for pack in (REAL_ESTATE, DIGITAL_AGENCY):
        assert pack.version == "1.0"
        assert pack.pipeline[-2].key == "won"
        assert pack.pipeline[-1].key == "lost"
        assert pack.automation_templates
        assert all(item.calculation_type for item in pack.dashboard_metrics)
        assert "crm" in pack.required_capabilities
        assert any("not" in item.lower() or "does not" in item.lower() for item in pack.limitations)


def test_real_estate_workspace_applies_pipeline_and_fields(client: TestClient, db: Session) -> None:
    user = make_user(db, "re-owner@example.com")
    session = login(client, user.email, PASSWORD)
    org_id = _create_pack_workspace(client, session, "Oakline Qual", "real-estate", "re-pack-1")
    industry = client.get(f"/api/v1/organizations/{org_id}/industry")
    assert industry.json()["state"]["pack_id"] == "real-estate"
    stages = [
        row["key"] for row in client.get(f"/api/v1/organizations/{org_id}/pipeline/stages").json()
    ]
    assert stages == [item.key for item in get_pack("real-estate").pipeline]
    lead_fields = client.get(f"/api/v1/organizations/{org_id}/crm-fields?entity_type=lead").json()[
        "items"
    ]
    keys = {item["key"] for item in lead_fields}
    assert {"inquiry_type", "budget_min", "budget_max", "preferred_location"} <= keys
    studio = client.get(f"/api/v1/organizations/{org_id}/automation-studio/workflows")
    assert studio.json() == []


def test_digital_agency_workspace_applies_pipeline_and_fields(
    client: TestClient, db: Session
) -> None:
    user = make_user(db, "da-owner@example.com")
    session = login(client, user.email, PASSWORD)
    org_id = _create_pack_workspace(
        client, session, "Pixelwright Qual", "digital-agency", "da-pack-1"
    )
    body = client.get(f"/api/v1/organizations/{org_id}/industry").json()
    assert body["state"]["pack_id"] == "digital-agency"
    stages = [
        row["key"] for row in client.get(f"/api/v1/organizations/{org_id}/pipeline/stages").json()
    ]
    assert "proposal_sent" in stages
    assert "new_inquiry" in stages
    lead_fields = client.get(f"/api/v1/organizations/{org_id}/crm-fields?entity_type=lead").json()[
        "items"
    ]
    keys = {item["key"] for item in lead_fields}
    assert {"requested_service", "project_type", "estimated_budget"} <= keys
    company_keys = {
        item["key"]
        for item in client.get(
            f"/api/v1/organizations/{org_id}/crm-fields?entity_type=company"
        ).json()["items"]
    }
    assert "account_type" in company_keys


def test_budget_bounds_must_be_coherent(client: TestClient, db: Session) -> None:
    user = make_user(db, "budget@example.com")
    session = login(client, user.email, PASSWORD)
    org_id = _create_pack_workspace(client, session, "Budget Realty", "real-estate", "budget-1")
    csrf = _csrf(session)
    lead = client.post(
        f"/api/v1/organizations/{org_id}/leads",
        json={"title": "Budget inquiry", "status": "new"},
        headers=csrf,
    )
    lead_id = lead.json()["id"]
    invalid = client.put(
        f"/api/v1/organizations/{org_id}/lead/{lead_id}/fields",
        json={"values": {"budget_min": 20, "budget_max": 10}},
        headers=csrf,
    )
    assert invalid.status_code == 422
    valid = client.put(
        f"/api/v1/organizations/{org_id}/lead/{lead_id}/fields",
        json={"values": {"budget_min": 10, "budget_max": 20, "inquiry_type": "Buy"}},
        headers=csrf,
    )
    assert valid.status_code == 200, valid.text


def test_real_estate_and_digital_agency_fields_stay_isolated(
    client: TestClient, db: Session
) -> None:
    user = make_user(db, "multi-industry@example.com")
    session = login(client, user.email, PASSWORD)
    re_id = _create_pack_workspace(client, session, "Switch Realty", "real-estate", "iso-re")
    da_id = _create_pack_workspace(client, session, "Switch Agency", "digital-agency", "iso-da")
    csrf = _csrf(session)
    re_keys = {
        item["key"]
        for item in client.get(f"/api/v1/organizations/{re_id}/crm-fields?entity_type=lead").json()[
            "items"
        ]
    }
    da_keys = {
        item["key"]
        for item in client.get(f"/api/v1/organizations/{da_id}/crm-fields?entity_type=lead").json()[
            "items"
        ]
    }
    assert "inquiry_type" in re_keys
    assert "inquiry_type" not in da_keys
    assert "requested_service" in da_keys
    assert "requested_service" not in re_keys
    re_lead = client.post(
        f"/api/v1/organizations/{re_id}/leads",
        json={"title": "Buyer inquiry", "status": "new"},
        headers=csrf,
    ).json()["id"]
    client.put(
        f"/api/v1/organizations/{re_id}/lead/{re_lead}/fields",
        json={"values": {"preferred_location": "Garden City"}},
        headers=csrf,
    )
    da_read = client.get(f"/api/v1/organizations/{da_id}/lead/{re_lead}/fields")
    assert da_read.status_code in {403, 404} or da_read.json().get("values") in ({}, None)
    outsider = make_user(db, "iso-outsider@example.com")
    other = make_organization(db, "Other Iso", "other-iso")
    make_membership(db, outsider, other, MembershipRole.admin)
    login(client, outsider.email, PASSWORD)
    denied = client.get(f"/api/v1/organizations/{re_id}/lead/{re_lead}/fields")
    assert denied.status_code in {403, 404}


def test_incompatible_pack_switch_is_rejected(client: TestClient, db: Session) -> None:
    user = make_user(db, "switch@example.com")
    session = login(client, user.email, PASSWORD)
    org_id = _create_pack_workspace(client, session, "Stay General", "general-business", "switch-1")
    applied = client.post(
        f"/api/v1/organizations/{org_id}/industry/apply",
        json={"pack_id": "real-estate"},
        headers=_csrf(session),
    )
    assert applied.status_code == 409
    assert applied.json()["error"]["code"] == "industry_pack_conflict"
    state = client.get(f"/api/v1/organizations/{org_id}/industry").json()
    assert state["state"]["pack_id"] == "general-business"


def test_professional_services_behavior_is_unchanged(client: TestClient, db: Session) -> None:
    user = make_user(db, "ps-compat@example.com")
    session = login(client, user.email, PASSWORD)
    org_id = _create_pack_workspace(
        client, session, "Still Advisory", "professional-services", "ps-compat-1"
    )
    stages = [
        row["key"] for row in client.get(f"/api/v1/organizations/{org_id}/pipeline/stages").json()
    ]
    assert "discovery_consultation" in stages
    lead_fields = client.get(f"/api/v1/organizations/{org_id}/crm-fields?entity_type=lead").json()[
        "items"
    ]
    keys = {item["key"] for item in lead_fields}
    assert "requested_service" in keys
    assert "inquiry_type" not in keys


def test_optional_fictional_workspaces_produce_actual_metrics(db: Session) -> None:
    seed_real_estate_workspace(db, password=PASSWORD)
    seed_digital_agency_workspace(db, password=PASSWORD)
    from sqlalchemy import select

    from app.domains.identity.models import Organization
    from app.domains.industry.service import dashboard_metrics

    oakline = db.scalar(select(Organization).where(Organization.slug == "oakline-realty"))
    pixel = db.scalar(select(Organization).where(Organization.slug == "pixelwright-studio"))
    assert oakline is not None and pixel is not None
    re_values = dashboard_metrics(db, oakline.id)["values"]
    da_values = dashboard_metrics(db, pixel.id)["values"]
    assert re_values["open_inquiries"] >= 1
    assert re_values["viewings_awaiting"] >= 1
    assert re_values["offers_awaiting_response"] >= 1
    assert re_values["won_opportunities"] >= 1
    assert re_values["overdue_follow_up_tasks"] >= 1
    assert da_values["proposals_awaiting_response"] >= 1
    assert da_values["won_opportunities"] >= 1
    assert da_values["active_onboarding_tasks"] >= 1
    assert da_values["lead_to_opportunity_conversion"] == 1.0
