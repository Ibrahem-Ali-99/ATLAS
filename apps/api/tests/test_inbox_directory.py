"""Conversation directory, pending replies and duplicate-submission protection."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.crm.models import Company, Contact
from app.domains.identity.models import MembershipRole, User
from app.domains.inbox.models import InboxConversation, InboxMessage, InboxStatus
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf, _org


def _conversation(
    db: Session,
    organization_id: uuid.UUID,
    subject: str,
    *,
    channel: str = "email",
    assigned_to: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    body: str = "Hello team",
    unread: int = 0,
    age_minutes: int = 0,
    archived: bool = False,
) -> InboxConversation:
    moment = datetime.now(UTC) - timedelta(minutes=age_minutes)
    row = InboxConversation(
        organization_id=organization_id,
        subject=subject,
        channel=channel,
        status=InboxStatus.open,
        assigned_to=assigned_to,
        contact_id=contact_id,
        unread_count=unread,
        archived_at=moment if archived else None,
        updated_at=moment,
    )
    db.add(row)
    db.flush()
    db.add(
        InboxMessage(
            organization_id=organization_id,
            conversation_id=row.id,
            sender="customer@example.com",
            recipient="team@example.com",
            body=body,
            direction="inbound",
            channel=channel,
            delivery_status="received",
            provider_message_id=f"p-{uuid.uuid4()}",
            created_at=moment,
        )
    )
    db.commit()
    return row


def test_directory_filters_orders_and_paginates_over_every_conversation(
    client: TestClient, db: Session
) -> None:
    owner = make_user(db, "dir-owner@example.com", full_name="Dir Owner")
    other_user = make_user(db, "dir-other@example.com", full_name="Dir Other")
    organization = make_organization(db, "Dir Workspace", f"dir-{uuid.uuid4().hex[:8]}")
    foreign = make_organization(db, "Foreign Workspace", f"foreign-{uuid.uuid4().hex[:8]}")
    make_membership(db, owner, organization, MembershipRole.admin)
    make_membership(db, other_user, organization, MembershipRole.staff)
    company = Company(organization_id=organization.id, name="Quay Logistics")
    db.add(company)
    db.flush()
    contact = Contact(
        organization_id=organization.id,
        full_name="Mara Quay",
        email="mara@example.com",
        company_id=company.id,
    )
    db.add(contact)
    db.commit()
    for index in range(30):
        _conversation(
            db,
            organization.id,
            f"Thread {index:02d}",
            channel="whatsapp" if index % 5 == 0 else "email",
            assigned_to=owner.id if index % 3 == 0 else None,
            contact_id=contact.id if index % 10 == 0 else None,
            body="needs the pallet manifest" if index == 7 else "ordinary question",
            unread=1 if index % 4 == 0 else 0,
            age_minutes=index,
            archived=index >= 28,
        )
    _conversation(db, foreign.id, "Foreign thread", body="needs the pallet manifest")
    session = login(client, owner.email, PASSWORD)
    root = f"/api/v1/organizations/{_org(session)}/inbox/directory"

    first = client.get(root, params={"page_size": 10}).json()
    assert first["total"] == 28  # archived are excluded by default
    assert len(first["items"]) == 10 and first["page"] == 1
    third = client.get(root, params={"page_size": 10, "page": 3}).json()
    assert len(third["items"]) == 8
    seen = {
        item["id"]
        for page in (1, 2, 3)
        for item in client.get(root, params={"page_size": 10, "page": page}).json()["items"]
    }
    assert len(seen) == 28
    assert [item["subject"] for item in first["items"]][:2] == ["Thread 00", "Thread 01"]
    oldest = client.get(root, params={"sort": "oldest", "page_size": 1}).json()["items"][0]
    assert oldest["subject"] == "Thread 27"
    assert first["summary"] == {
        "active": 28,
        "unread": 7,
        "mine": 10,
        "unassigned": 18,
        "archived": 2,
    }

    mine = client.get(root, params={"assigned": "mine"}).json()
    assert mine["total"] == 10 and all(
        item["assigned_to"] == str(owner.id) for item in mine["items"]
    )
    assert client.get(root, params={"assigned": "unassigned"}).json()["total"] == 18
    assert client.get(root, params={"channel": "whatsapp"}).json()["total"] == 6
    assert client.get(root, params={"unread": "true"}).json()["total"] == 7
    assert client.get(root, params={"retention": "archived"}).json()["total"] == 2
    by_company = client.get(root, params={"company_id": str(company.id)}).json()
    assert by_company["total"] == 3
    assert {item["customer_name"] for item in by_company["items"]} == {"Mara Quay"}
    assert by_company["items"][0]["company_name"] == "Quay Logistics"
    found = client.get(root, params={"q": "pallet manifest"}).json()
    assert [item["subject"] for item in found["items"]] == ["Thread 07"]  # not the foreign one
    assert client.get(root, params={"q": "100%"}).json()["total"] == 0
    combined = client.get(
        root, params={"assigned": "mine", "channel": "whatsapp", "page_size": 2}
    ).json()
    assert combined["total"] == 2  # 0 and 15 satisfy both rules

    assert client.get(root, params={"page_size": 101}).status_code == 422
    assert client.get(root, params={"channel": "fax"}).status_code == 422
    assert client.get(root, params={"company_id": "not-a-uuid"}).status_code == 422
    assert client.get(root, params={"company_id": str(uuid.uuid4())}).json()["total"] == 0


def test_directory_is_tenant_scoped(client: TestClient, db: Session) -> None:
    owner = make_user(db, "iso-owner@example.com")
    outsider = make_user(db, "iso-outsider@example.com")
    mine = make_organization(db, "Iso A", f"isoa-{uuid.uuid4().hex[:8]}")
    theirs = make_organization(db, "Iso B", f"isob-{uuid.uuid4().hex[:8]}")
    make_membership(db, owner, mine, MembershipRole.admin)
    make_membership(db, outsider, theirs, MembershipRole.admin)
    _conversation(db, mine.id, "Mine")
    _conversation(db, theirs.id, "Theirs")
    login(client, owner.email, PASSWORD)
    session = login(client, owner.email, PASSWORD)
    own = client.get(f"/api/v1/organizations/{_org(session)}/inbox/directory").json()
    assert [item["subject"] for item in own["items"]] == ["Mine"]
    cross = client.get(f"/api/v1/organizations/{theirs.id}/inbox/directory")
    assert cross.status_code in {401, 403, 404}


def test_a_reply_submission_is_idempotent_and_visible_as_a_pending_reply(
    client: TestClient, db: Session
) -> None:
    owner = make_user(db, "reply-dup@example.com", full_name="Reply Dup")
    organization = make_organization(db, "Dup Workspace", f"dup-{uuid.uuid4().hex[:8]}")
    make_membership(db, owner, organization, MembershipRole.admin)
    session = login(client, owner.email, PASSWORD)
    headers = _csrf(session)
    root = f"/api/v1/organizations/{_org(session)}"
    conversation = _conversation(db, organization.id, "Dup thread", unread=1)
    company = client.post(f"{root}/companies", json={"name": "Dup Co"}, headers=headers).json()
    contact = client.post(
        f"{root}/contacts",
        json={"full_name": "Dup Person", "email": "dup@example.com", "company_id": company["id"]},
        headers=headers,
    ).json()
    conversation.contact_id = uuid.UUID(contact["id"])
    db.commit()
    intake = client.post(
        f"{root}/inbox/{conversation.id}/crm-intake", json={"title": "Dup request"}, headers=headers
    )
    assert intake.status_code == 200, intake.text
    body = {"recipient": "dup@example.com", "subject": "Dup thread", "body": "We will review it."}
    url = f"{root}/inbox/{conversation.id}/submit-for-approval"
    one = client.post(url, json=body, headers=headers).json()
    two = client.post(url, json=body, headers=headers).json()
    assert one["approval_id"] == two["approval_id"] and two["duplicate"] is True
    changed = client.post(url, json={**body, "body": "A different reply."}, headers=headers).json()
    assert changed["approval_id"] != one["approval_id"]

    detail = client.get(f"{root}/inbox/{conversation.id}").json()
    assert [item["body"] for item in detail["pending_replies"]] == [
        "We will review it.",
        "A different reply.",
    ]
    assert detail["pending_replies"][0]["requested_by"] == "Reply Dup"
    assert detail["delivery_mode"] in {"sandbox", "live"}
    # The thread still contains no outbound message: nothing was sent.
    assert all(message["direction"] == "inbound" for message in detail["messages"])


def test_unread_total_matches_the_conversation_list_without_downloading_it(
    client: TestClient, db: Session
) -> None:
    make_user(db, "unread@example.com")
    org = make_organization(db, "Unread", "unread-count")
    user = db.scalars(select(User).where(User.email == "unread@example.com")).one()
    make_membership(db, user, org, MembershipRole.admin)
    for unread, archived in ((2, False), (3, False), (0, False), (7, True)):
        db.add(
            InboxConversation(
                organization_id=org.id,
                subject="Fictional",
                unread_count=unread,
                archived_at=datetime.now(UTC) if archived else None,
            )
        )
    db.commit()
    session = login(client, "unread@example.com", PASSWORD)
    root = f"/api/v1/organizations/{_org(session)}/inbox"

    listed = sum(item["unread_count"] for item in client.get(root).json())

    response = client.get(f"{root}/unread-count")
    assert response.status_code == 200, response.text
    assert response.json() == {"unread_messages": listed} == {"unread_messages": 5}
