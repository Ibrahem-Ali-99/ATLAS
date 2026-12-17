"""An explicit draft request stays a draft request, whatever words the record's name contains."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.crm.models import Contact, Inquiry, Lead, LeadStatus
from app.domains.identity.models import MembershipRole
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf


@pytest.mark.parametrize(
    "title",
    ["Harbor Desk", "Harbor Desk onboarding", "Harbor Desk pricing review", "Harbor contract"],
)
def test_draft_follow_up_for_a_named_lead_proposes_an_approval(
    client: TestClient, db: Session, title: str
) -> None:
    user = make_user(db, "ada@example.com", full_name="Ada Lovelace")
    org = make_organization(db, "Draft Co", "draft-co")
    make_membership(db, user, org, MembershipRole.admin)
    contact = Contact(organization_id=org.id, full_name="Harbor Ops", email="harbor@example.com")
    db.add(contact)
    db.flush()
    lead = Lead(
        organization_id=org.id,
        title=title,
        status=LeadStatus.qualified,
        contact_id=contact.id,
        owner_user_id=user.id,
    )
    db.add(lead)
    db.flush()
    db.add(Inquiry(organization_id=org.id, lead_id=lead.id, subject=title, body="Can you help?"))
    db.commit()
    headers = _csrf(login(client, "ada@example.com", PASSWORD))
    base = f"/api/v1/organizations/{org.id}/conversations"
    conversation = client.post(base, json={}, headers=headers).json()["id"]

    reply = client.post(
        f"{base}/{conversation}/messages",
        json={
            "content": f"Draft a follow-up for {title}",
            "context": [{"type": "lead", "id": str(lead.id)}],
        },
        headers=headers,
    )

    assert reply.status_code == 200, reply.text
    proposals = reply.json()["message"]["proposals"]
    assert [item["kind"] for item in proposals] == ["follow_up"], reply.json()["message"]["content"]
