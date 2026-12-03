from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.factories import PASSWORD, make_user
from tests.helpers import login
from tests.test_crm import _csrf
from tests.test_saas_onboarding_stage31 import WORKSPACE_PAYLOAD


def test_professional_services_pack_journey_persists_and_executes(
    client: TestClient, db: Session
) -> None:
    user = make_user(db, "journey@example.com")
    session = login(client, user.email, PASSWORD)
    headers = {**_csrf(session), "Idempotency-Key": "journey-1"}
    created = client.post(
        "/api/v1/organizations",
        json={
            **WORKSPACE_PAYLOAD,
            "name": "Journey Advisory",
            "industry_pack_id": "professional-services",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    org_id = created.json()["organization"]["id"]
    csrf = _csrf(session)
    company = client.post(
        f"/api/v1/organizations/{org_id}/companies",
        json={"name": "Vale Retail"},
        headers=csrf,
    )
    assert company.status_code == 201
    company_id = company.json()["id"]
    inquiry = client.post(
        f"/api/v1/organizations/{org_id}/inquiries",
        json={
            "subject": "Strategy advisory",
            "body": "Request a consultation.",
            "company_id": company_id,
        },
        headers=csrf,
    )
    assert inquiry.status_code == 201
    lead = client.post(
        f"/api/v1/organizations/{org_id}/leads",
        json={
            "title": "Vale strategy inquiry",
            "status": "new",
            "company_id": company_id,
            "source": "Referral",
        },
        headers=csrf,
    )
    assert lead.status_code == 201
    lead_id = lead.json()["id"]
    fields = client.put(
        f"/api/v1/organizations/{org_id}/lead/{lead_id}/fields",
        json={
            "values": {
                "requested_service": "Strategy advisory",
                "urgency": "Time-sensitive",
                "qualification_status": "Unreviewed",
            }
        },
        headers=csrf,
    )
    assert fields.status_code == 200, fields.text
    instantiated = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/templates/client-onboarding-checklist/instantiate",
        json={"name": "Client onboarding", "slug": "client-onboarding-journey"},
        headers=csrf,
    )
    assert instantiated.status_code == 201, instantiated.text
    workflow_id = instantiated.json()["id"]
    published = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{workflow_id}/publish",
        json={},
        headers=csrf,
    )
    assert published.status_code == 200, published.text
    activated = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{workflow_id}/activate",
        json={},
        headers=csrf,
    )
    assert activated.status_code == 200, activated.text
    run = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{workflow_id}/runs",
        json={"input": {"opportunity_id": lead_id}, "idempotency_key": "onboarding-run-1"},
        headers=csrf,
    )
    assert run.status_code == 201, run.text
    assert run.json()["state"] in {"awaiting_approval", "succeeded", "running"}
    opportunity = client.post(
        f"/api/v1/organizations/{org_id}/opportunities",
        json={
            "title": "Vale strategy engagement",
            "company_id": company_id,
            "lead_id": lead_id,
            "stage": "proposal_sent",
            "value": 25000,
            "currency": "USD",
        },
        headers=csrf,
    )
    assert opportunity.status_code == 201, opportunity.text
    metrics = client.get(f"/api/v1/organizations/{org_id}/industry")
    values = metrics.json()["metrics"]["values"]
    assert values["open_inquiries"] == 1
    assert values["proposals_awaiting_response"] == 1
    assert values["lead_to_opportunity_conversion"] == 1.0
    refreshed = client.post(
        f"/api/v1/organizations/{org_id}/insights/refresh", json={}, headers=csrf
    )
    assert refreshed.status_code in {200, 202}
    reloaded = client.get(f"/api/v1/organizations/{org_id}/industry")
    assert reloaded.json()["state"]["pack_id"] == "professional-services"
    assert reloaded.json()["state"]["pack_version"] == "1.0"
