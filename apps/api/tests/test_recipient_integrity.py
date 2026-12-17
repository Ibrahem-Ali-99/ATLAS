"""Customer replies must name a real, bound recipient. Nothing is ever substituted."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.approvals.recipients import recipient_problem
from app.domains.approvals.service import decide, execute_approved
from app.domains.crm import service as crm
from app.integrations.business_tools import _find_contact
from app.integrations.language import get_chat_client
from tests.ai_clients import ClassificationDouble
from tests.smtp_sink import SINK
from tests.test_agents import _EmbeddingEnv
from tests.test_approvals_phase42 import World


@pytest.fixture
def world(db: Session) -> World:
    return World(db)


@pytest.fixture
def chat_double(client: TestClient) -> Iterator[None]:
    """A classifier that names a contact unrelated to any record here."""

    client.app.dependency_overrides[get_chat_client] = lambda: ClassificationDouble()
    with _EmbeddingEnv():
        yield
    client.app.dependency_overrides.pop(get_chat_client, None)


def _reply(world: World, **overrides: object) -> Approval:
    payload: dict[str, object] = {
        "lead_id": str(world.lead.id),
        "contact_id": str(world.contact.id),
        "to": world.contact.email,
        "recipient_snapshot": world.contact.email,
        "subject": "Your appointment",
        "body": "Tuesday works.",
    }
    payload.update(overrides)
    return world.approval(ActionType.prepare_customer_response, payload)


def _approve_refusal(world: World, approval: Approval) -> str:
    with pytest.raises(Exception) as caught:
        decide(world.db, world.org.id, approval.id, world.admin.id, approved=True, note=None)
    world.db.refresh(approval)
    assert approval.status == ApprovalStatus.pending
    return str(caught.value.code)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        (
            {"to": "inbox@localhost", "contact_id": None, "recipient_snapshot": None},
            "recipient_unbound",
        ),
        ({"to": None, "recipient_issue": "recipient_missing"}, "recipient_missing"),
        ({"to": None, "recipient_issue": "recipient_ambiguous"}, "recipient_ambiguous"),
        ({"to": "someone-else@example.com"}, "recipient_changed"),
    ],
)
def test_unbound_or_missing_recipients_cannot_be_approved(
    world: World, overrides: dict[str, object], code: str
) -> None:
    assert _approve_refusal(world, _reply(world, **overrides)) == code


def test_the_refusal_still_allows_rejection(world: World) -> None:
    approval = _reply(world, to=None, recipient_issue="recipient_missing")
    decided = decide(
        world.db, world.org.id, approval.id, world.admin.id, approved=False, note="No address"
    )
    assert decided.status == ApprovalStatus.rejected


def test_archived_and_foreign_contacts_are_refused(db: Session, world: World) -> None:
    other = World(db, "beta")
    foreign = _reply(
        world,
        contact_id=str(other.contact.id),
        to=other.contact.email,
        recipient_snapshot=other.contact.email,
    )
    assert _approve_refusal(world, foreign) == "record_unavailable"
    archived = _reply(world)
    world.contact.archived_at = datetime.now(UTC)
    db.commit()
    assert _approve_refusal(world, archived) == "record_unavailable"


def test_an_intentionally_configured_local_contact_is_a_valid_recipient(
    db: Session, world: World
) -> None:
    world.contact.email = "inbox@localhost"
    db.commit()
    approval = _reply(world)
    assert recipient_problem(db, world.org.id, approval.payload) is None


def test_address_drift_after_approval_blocks_delivery_without_substitution(
    db: Session, world: World
) -> None:
    approval = _reply(world)
    original = dict(approval.payload)
    decide(db, world.org.id, approval.id, world.admin.id, approved=True, note=None)
    world.contact.email = "moved@example.com"
    db.commit()
    with SINK.lock:
        before = len(SINK.messages)
    with pytest.raises(Exception) as caught:
        execute_approved(db, world.org.id, approval.id)
    assert getattr(caught.value, "code", "") in {"recipient_changed", "needs_attention"}
    db.refresh(approval)
    assert approval.payload == original
    assert approval.status != ApprovalStatus.executed
    with SINK.lock:
        assert len(SINK.messages) == before


def test_contact_lookup_never_picks_among_namesakes(db: Session, world: World) -> None:
    exact = _find_contact(db, world.org.id, "Dana Fictional")
    assert exact is not None and exact["id"] == str(world.contact.id)
    assert _find_contact(db, world.org.id, "Dana") is None
    crm.create_contact(
        db, world.org.id, {"full_name": "Dana Fictional", "email": "dana.two@example.com"}
    )
    assert _find_contact(db, world.org.id, "Dana Fictional") == {"ambiguous": True, "matches": 2}


def test_agent_reply_uses_the_lead_contact_even_when_names_collide(
    client: TestClient, db: Session, world: World, chat_double: None
) -> None:
    crm.create_contact(
        db, world.org.id, {"full_name": "Dana Fictional", "email": "namesake@example.com"}
    )
    session = world.login(client, world.admin)
    response = client.post(
        f"{world.base}/agent-runs",
        json={"inquiry_id": str(world.inquiry.id)},
        headers={"X-CSRF-Token": str(session["csrf_token"])},
    )
    assert response.status_code == 201, response.text
    reply = next(
        item
        for item in response.json()["approvals"]
        if item["action_type"] == "prepare_customer_response"
    )
    assert reply["payload"]["to"] == world.contact.email
    assert reply["payload"]["contact_id"] == str(world.contact.id)


def test_agent_reply_without_a_contact_has_no_address_and_a_blocker(
    client: TestClient, db: Session, world: World, chat_double: None
) -> None:
    world.lead.contact_id = None
    db.commit()
    inquiry = crm.create_inquiry(
        db,
        world.org.id,
        {"subject": "Unknown caller", "body": "Please call", "lead_id": world.lead.id},
    )
    session = world.login(client, world.admin)
    headers = {"X-CSRF-Token": str(session["csrf_token"])}
    response = client.post(
        f"{world.base}/agent-runs", json={"inquiry_id": str(inquiry.id)}, headers=headers
    )
    assert response.status_code == 201, response.text
    reply = next(
        item
        for item in response.json()["approvals"]
        if item["action_type"] == "prepare_customer_response"
    )
    assert reply["payload"]["to"] is None
    assert "inbox@localhost" not in str(reply["payload"])
    detail = client.get(f"{world.base}/approvals/{reply['id']}").json()
    codes = {blocker["code"] for blocker in detail["context"]["blockers"]}
    assert codes & {"recipient_missing", "recipient_ambiguous"}
    refused = client.post(
        f"{world.base}/approvals/{uuid.UUID(reply['id'])}/approve", json={}, headers=headers
    )
    assert refused.status_code == 409
