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


def test_real_estate_inquiry_journey_persists_and_executes(client: TestClient, db: Session) -> None:
    user = make_user(db, "re-journey@example.com")
    session = login(client, user.email, PASSWORD)
    created = client.post(
        "/api/v1/organizations",
        json={
            **WORKSPACE_PAYLOAD,
            "name": "Journey Realty",
            "industry_pack_id": "real-estate",
        },
        headers={**_csrf(session), "Idempotency-Key": "re-journey-1"},
    )
    assert created.status_code == 201, created.text
    org_id = created.json()["organization"]["id"]
    csrf = _csrf(session)
    company = client.post(
        f"/api/v1/organizations/{org_id}/companies",
        json={"name": "Riverstone Holdings"},
        headers=csrf,
    )
    company_id = company.json()["id"]
    inquiry = client.post(
        f"/api/v1/organizations/{org_id}/inquiries",
        json={
            "subject": "Garden City apartment",
            "body": "Buy a three-bedroom apartment.",
            "company_id": company_id,
        },
        headers=csrf,
    )
    assert inquiry.status_code == 201
    lead = client.post(
        f"/api/v1/organizations/{org_id}/leads",
        json={
            "title": "Garden City buyer",
            "status": "new",
            "company_id": company_id,
            "source": "Website inquiry",
        },
        headers=csrf,
    )
    lead_id = lead.json()["id"]
    fields = client.put(
        f"/api/v1/organizations/{org_id}/lead/{lead_id}/fields",
        json={
            "values": {
                "inquiry_type": "Buy",
                "preferred_location": "Garden City",
                "budget_min": 8000000,
                "budget_max": 12000000,
                "qualification_status": "Fit",
            }
        },
        headers=csrf,
    )
    assert fields.status_code == 200, fields.text
    qualified = client.patch(
        f"/api/v1/organizations/{org_id}/leads/{lead_id}",
        json={"status": "qualified"},
        headers=csrf,
    )
    assert qualified.status_code == 200, qualified.text
    instantiated = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/templates/viewing-coordination-task/instantiate",
        json={"name": "Viewing coordination", "slug": "viewing-coordination-journey"},
        headers=csrf,
    )
    assert instantiated.status_code == 201, instantiated.text
    workflow_id = instantiated.json()["id"]
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/automation-studio/workflows/{workflow_id}/publish",
            json={},
            headers=csrf,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/automation-studio/workflows/{workflow_id}/activate",
            json={},
            headers=csrf,
        ).status_code
        == 200
    )
    run = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{workflow_id}/runs",
        json={"input": {"lead_id": lead_id}, "idempotency_key": "viewing-run-1"},
        headers=csrf,
    )
    assert run.status_code == 201, run.text
    opportunity = client.post(
        f"/api/v1/organizations/{org_id}/opportunities",
        json={
            "title": "Garden City viewing",
            "company_id": company_id,
            "lead_id": lead_id,
            "stage": "viewing_scheduled",
            "value": 10500000,
            "currency": "EGP",
        },
        headers=csrf,
    )
    assert opportunity.status_code == 201, opportunity.text
    opportunity_id = opportunity.json()["id"]
    client.put(
        f"/api/v1/organizations/{org_id}/opportunity/{opportunity_id}/fields",
        json={"values": {"viewing_status": "Coordinating", "offer_status": "None"}},
        headers=csrf,
    )
    overdue = client.post(
        f"/api/v1/organizations/{org_id}/workflow-tasks",
        json={
            "title": "Offer follow-up: Garden City",
            "opportunity_id": opportunity_id,
            "due_at": "2020-01-01T00:00:00Z",
        },
        headers=csrf,
    )
    assert overdue.status_code == 201, overdue.text
    metrics = client.get(f"/api/v1/organizations/{org_id}/industry").json()["metrics"]["values"]
    assert metrics["open_inquiries"] == 1
    assert metrics["qualified_leads"] == 1
    assert metrics["viewings_awaiting"] == 1
    assert metrics["overdue_follow_up_tasks"] >= 1
    refreshed = client.post(
        f"/api/v1/organizations/{org_id}/insights/refresh", json={}, headers=csrf
    )
    assert refreshed.status_code in {200, 202}
    reloaded = client.get(f"/api/v1/organizations/{org_id}/industry")
    assert reloaded.json()["state"]["pack_id"] == "real-estate"


def test_digital_agency_acquisition_journey_persists_and_executes(
    client: TestClient, db: Session
) -> None:
    user = make_user(db, "da-journey@example.com")
    session = login(client, user.email, PASSWORD)
    created = client.post(
        "/api/v1/organizations",
        json={
            **WORKSPACE_PAYLOAD,
            "name": "Journey Agency",
            "industry_pack_id": "digital-agency",
        },
        headers={**_csrf(session), "Idempotency-Key": "da-journey-1"},
    )
    assert created.status_code == 201, created.text
    org_id = created.json()["organization"]["id"]
    csrf = _csrf(session)
    company = client.post(
        f"/api/v1/organizations/{org_id}/companies",
        json={"name": "Meadow and Co"},
        headers=csrf,
    )
    company_id = company.json()["id"]
    inquiry = client.post(
        f"/api/v1/organizations/{org_id}/inquiries",
        json={"subject": "Website rebuild", "body": "Need a rebuild.", "company_id": company_id},
        headers=csrf,
    )
    assert inquiry.status_code == 201
    lead = client.post(
        f"/api/v1/organizations/{org_id}/leads",
        json={
            "title": "Meadow rebuild",
            "status": "qualified",
            "company_id": company_id,
            "source": "Referral",
        },
        headers=csrf,
    )
    lead_id = lead.json()["id"]
    fields = client.put(
        f"/api/v1/organizations/{org_id}/lead/{lead_id}/fields",
        json={
            "values": {
                "requested_service": "Website rebuild",
                "estimated_budget": 42000,
                "urgency": "Planned",
            }
        },
        headers=csrf,
    )
    assert fields.status_code == 200, fields.text
    opportunity = client.post(
        f"/api/v1/organizations/{org_id}/opportunities",
        json={
            "title": "Meadow rebuild proposal",
            "company_id": company_id,
            "lead_id": lead_id,
            "stage": "proposal_sent",
            "value": 42000,
            "currency": "USD",
        },
        headers=csrf,
    )
    assert opportunity.status_code == 201
    opportunity_id = opportunity.json()["id"]
    follow_up = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/templates/overdue-opportunity-follow-up/instantiate",
        json={"name": "Proposal follow-up", "slug": "proposal-follow-up-journey"},
        headers=csrf,
    )
    assert follow_up.status_code == 201, follow_up.text
    follow_id = follow_up.json()["id"]
    client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{follow_id}/publish",
        json={},
        headers=csrf,
    )
    client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{follow_id}/activate",
        json={},
        headers=csrf,
    )
    run = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{follow_id}/runs",
        json={"input": {"opportunity_id": opportunity_id}, "idempotency_key": "proposal-run-1"},
        headers=csrf,
    )
    assert run.status_code == 201, run.text
    won = client.patch(
        f"/api/v1/organizations/{org_id}/opportunities/{opportunity_id}",
        json={"stage": "won"},
        headers=csrf,
    )
    assert won.status_code == 200, won.text
    onboarding = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/templates/client-onboarding-checklist/instantiate",
        json={"name": "Client onboarding", "slug": "agency-onboarding-journey"},
        headers=csrf,
    )
    onboarding_id = onboarding.json()["id"]
    client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{onboarding_id}/publish",
        json={},
        headers=csrf,
    )
    client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{onboarding_id}/activate",
        json={},
        headers=csrf,
    )
    approval_run = client.post(
        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{onboarding_id}/runs",
        json={"input": {"opportunity_id": opportunity_id}, "idempotency_key": "onboard-run-1"},
        headers=csrf,
    )
    assert approval_run.status_code == 201, approval_run.text
    assert approval_run.json()["state"] in {"awaiting_approval", "succeeded", "running"}
    metrics = client.get(f"/api/v1/organizations/{org_id}/industry").json()["metrics"]["values"]
    assert metrics["open_inquiries"] == 1
    assert metrics["qualified_leads"] == 1
    assert metrics["won_opportunities"] == 1
    assert metrics["lead_to_opportunity_conversion"] == 1.0
    refreshed = client.post(
        f"/api/v1/organizations/{org_id}/insights/refresh", json={}, headers=csrf
    )
    assert refreshed.status_code in {200, 202}
    reloaded = client.get(f"/api/v1/organizations/{org_id}/industry")
    assert reloaded.json()["state"]["pack_id"] == "digital-agency"
