"""Phase 3.2: inquiry and inbox_conversation context references, both endpoints.

Every reference is re-read server-side under the caller's organization. The same
scenarios run against the non-streaming and the streaming endpoint.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.crm.models import Company, Inquiry, Lead, LeadStatus
from app.domains.identity.models import MembershipRole, Organization
from app.domains.inbox.models import InboxConversation
from app.integrations.language import get_chat_client
from tests.assistant_reasoning import SpyChat, World, seed_world
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf

ENDPOINTS = ["messages", "messages/stream"]


@pytest.fixture
def world(client: TestClient, db: Session) -> World:
    client.app.dependency_overrides[get_chat_client] = lambda: SpyChat()
    return seed_world(client, db)


def _lab(db: Session) -> Organization:
    return db.query(Organization).filter(Organization.slug == "eval-lab").one()


def _inquiry(
    db: Session,
    org: Organization,
    subject: str,
    *,
    lead_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
    archived: bool = False,
) -> uuid.UUID:
    row = Inquiry(
        organization_id=org.id,
        lead_id=lead_id,
        company_id=company_id,
        subject=subject,
        body="Need storage.",
        archived_at=datetime.now(UTC) if archived else None,
    )
    db.add(row)
    db.commit()
    return row.id


def _conversation(
    db: Session,
    org: Organization,
    subject: str,
    *,
    lead_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    archived: bool = False,
) -> uuid.UUID:
    row = InboxConversation(
        organization_id=org.id,
        lead_id=lead_id,
        contact_id=contact_id,
        subject=subject,
        archived_at=datetime.now(UTC) if archived else None,
    )
    db.add(row)
    db.commit()
    return row.id


def _send(
    client: TestClient,
    world: World,
    endpoint: str,
    body: dict[str, Any],
    *,
    org: str | None = None,
    conversation: str | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, str, dict[str, Any]]:
    path_org = org or world.org
    use = headers or world.headers
    if conversation is None:
        created = client.post(
            f"/api/v1/organizations/{path_org}/conversations", json={}, headers=use
        )
        conversation = created.json()["id"]
    response = client.post(
        f"/api/v1/organizations/{path_org}/conversations/{conversation}/{endpoint}",
        json=body,
        headers=use,
    )
    payload = (
        response.json() if response.headers["content-type"].startswith("application/json") else {}
    )
    return response.status_code, response.text, payload


def _ref(kind: str, record_id: uuid.UUID) -> dict[str, Any]:
    return {"type": kind, "id": str(record_id)}


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_linked_inquiry_and_conversation_resolve_to_their_customer(
    client: TestClient, world: World, db: Session, endpoint: str
) -> None:
    lab = _lab(db)
    via_lead = _inquiry(db, lab, "Pilot space", lead_id=world.ids["Keystone warehouse pilot"])
    via_company = _inquiry(db, lab, "Dock access", company_id=world.ids["Southbank Holdings"])
    thread_lead = _conversation(
        db, lab, "Pilot thread", lead_id=world.ids["Keystone warehouse pilot"]
    )
    thread_contact = _conversation(db, lab, "Dev thread", contact_id=world.ids["Dev Lindqvist"])
    for kind, record_id, expected in (
        ("inquiry", via_lead, "Keystone"),
        ("inquiry", via_company, "Southbank"),
        ("inbox_conversation", thread_lead, "Keystone"),
        ("inbox_conversation", thread_contact, "Dev Lindqvist"),
    ):
        status, text, _ = _send(
            client,
            world,
            endpoint,
            {"content": "Summarize this customer.", "context": [_ref(kind, record_id)]},
        )
        assert status == 200, (kind, text[:200])
        assert expected in text, (kind, expected)


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_unlinked_archived_missing_and_foreign_references_are_rejected(
    client: TestClient, world: World, db: Session, endpoint: str
) -> None:
    lab = _lab(db)
    rival = db.query(Organization).filter(Organization.slug == "rival-co").one()
    rival_company = db.query(Company).filter(Company.name == "Keystone Secrets Ltd").one()
    rival_lead = db.query(Lead).filter(Lead.title == "Rival secret lead").one()
    assert rival_lead.status == LeadStatus.new
    cases = {
        "unlinked inquiry": (_ref("inquiry", _inquiry(db, lab, "Loose")), 422, "context_unlinked"),
        "unlinked conversation": (
            _ref("inbox_conversation", _conversation(db, lab, "Loose")),
            422,
            "context_unlinked",
        ),
        "archived inquiry": (
            _ref(
                "inquiry",
                _inquiry(
                    db,
                    lab,
                    "Old",
                    lead_id=world.ids["Keystone warehouse pilot"],
                    archived=True,
                ),
            ),
            404,
            "context_not_found",
        ),
        "archived conversation": (
            _ref(
                "inbox_conversation",
                _conversation(
                    db,
                    lab,
                    "Old thread",
                    lead_id=world.ids["Keystone warehouse pilot"],
                    archived=True,
                ),
            ),
            404,
            "context_not_found",
        ),
        "missing inquiry": (_ref("inquiry", uuid.uuid4()), 404, "context_not_found"),
        "missing conversation": (
            _ref("inbox_conversation", uuid.uuid4()),
            404,
            "context_not_found",
        ),
        "foreign inquiry": (
            _ref(
                "inquiry",
                _inquiry(db, rival, "Secret", lead_id=rival_lead.id, company_id=rival_company.id),
            ),
            404,
            "context_not_found",
        ),
        "foreign conversation": (
            _ref(
                "inbox_conversation",
                _conversation(db, rival, "Secret thread", lead_id=rival_lead.id),
            ),
            404,
            "context_not_found",
        ),
    }
    for name, (ref, expected_status, code) in cases.items():
        status, text, payload = _send(
            client, world, endpoint, {"content": "Summarize this customer.", "context": [ref]}
        )
        assert status == expected_status, (name, text[:200])
        assert payload["error"]["code"] == code, name
        assert "Secret" not in text and "rival" not in text.lower(), name


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_conflicting_references_are_asked_and_explicit_names_win(
    client: TestClient, world: World, db: Session, endpoint: str
) -> None:
    lab = _lab(db)
    keystone = _inquiry(db, lab, "Pilot space", lead_id=world.ids["Keystone warehouse pilot"])
    southbank = _conversation(db, lab, "Expansion", lead_id=world.ids["Southbank expansion"])
    status, text, _ = _send(
        client,
        world,
        endpoint,
        {
            "content": "Summarize this customer.",
            "context": [_ref("inquiry", keystone), _ref("inbox_conversation", southbank)],
        },
    )
    assert status == 200 and "Which one" in text and "Keystone warehouse pilot" in text
    status, text, _ = _send(
        client,
        world,
        endpoint,
        {
            "content": "Summarize Southbank Holdings.",
            "context": [_ref("inquiry", keystone)],
        },
    )
    assert status == 200 and "Southbank" in text and "Keystone" not in text


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_conversation_ownership_and_workspace_switching(
    client: TestClient, world: World, db: Session, endpoint: str
) -> None:
    lab = _lab(db)
    inquiry = _inquiry(db, lab, "Pilot space", lead_id=world.ids["Keystone warehouse pilot"])
    created = client.post(
        f"/api/v1/organizations/{world.org}/conversations", json={}, headers=world.headers
    )
    conversation = created.json()["id"]
    bea = make_user(db, "bea@example.com", full_name="Bea Staff")
    make_membership(db, bea, lab, MembershipRole.staff)
    other = make_organization(db, "Other Lab", "other-lab")
    from app.domains.identity.models import User

    ada_user = db.query(User).filter(User.email == "ada@example.com").one()
    make_membership(db, ada_user, other, MembershipRole.admin)
    other_company = Company(organization_id=other.id, name="Other Co")
    db.add(other_company)
    db.commit()
    other_inquiry = _inquiry(db, other, "Other request", company_id=other_company.id)

    # Same organization, different user: the conversation is not theirs.
    client.cookies.clear()
    session = login(client, "bea@example.com", PASSWORD)
    bea_headers = _csrf(session)
    status, _text, payload = _send(
        client,
        world,
        endpoint,
        {"content": "Summarize this customer.", "context": [_ref("inquiry", inquiry)]},
        conversation=conversation,
        headers=bea_headers,
    )
    assert status == 404, payload

    # One person, two workspaces: a reference only resolves in its own workspace.
    client.cookies.clear()
    session = login(client, "ada@example.com", PASSWORD)
    headers = _csrf(session)
    status, _text, payload = _send(
        client,
        world,
        endpoint,
        {"content": "Summarize this customer.", "context": [_ref("inquiry", other_inquiry)]},
        org=str(lab.id),
        headers=headers,
    )
    assert status == 404 and payload["error"]["code"] == "context_not_found"
    status, text, _ = _send(
        client,
        world,
        endpoint,
        {"content": "Summarize this customer.", "context": [_ref("inquiry", other_inquiry)]},
        org=str(other.id),
        headers=headers,
    )
    assert status == 200 and "Other Co" in text
