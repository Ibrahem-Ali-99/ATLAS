"""Phase 4.2: approval context, directory, execution preconditions and governed delivery."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.api.v1.inbox import _register_inbound
from app.core.database import engine
from app.core.errors import AppError
from app.domains.agents.models import AgentRun, RunStatus
from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.approvals.service import create_approval, decide, execute_approved
from app.domains.automation.models import EmailMessage, ExecutionIntent
from app.domains.crm import service as crm
from app.domains.crm.models import Lead, LeadStatus
from app.domains.identity.models import Membership, MembershipRole, Organization, User
from app.domains.inbox.models import InboxConversation, InboxMessage, InboxStatus
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.smtp_sink import SINK


def _csrf(session: dict[str, object]) -> dict[str, str]:
    return {"X-CSRF-Token": str(session["csrf_token"])}


class World:
    """An organisation with an admin, a staff member and a small CRM."""

    def __init__(self, db: Session, label: str = "alpha") -> None:
        suffix = uuid.uuid4().hex[:6]
        self.db = db
        self.admin = make_user(db, f"admin-{label}-{suffix}@example.com", full_name="Ada Admin")
        self.staff = make_user(db, f"staff-{label}-{suffix}@example.com", full_name="Sam Staff")
        self.org = make_organization(db, f"Org {label} {suffix}", f"org-{label}-{suffix}")
        make_membership(db, self.admin, self.org, MembershipRole.admin)
        make_membership(db, self.staff, self.org, MembershipRole.staff)
        self.company = crm.create_company(db, self.org.id, {"name": "Harbor Dental"})
        self.contact = crm.create_contact(
            db,
            self.org.id,
            {
                "full_name": "Dana Fictional",
                "email": f"dana-{suffix}@example.com",
                "company_id": self.company.id,
            },
        )
        self.lead = crm.create_lead(
            db,
            self.org.id,
            self.admin.id,
            {
                "title": "Implant programme",
                "status": LeadStatus.new,
                "company_id": self.company.id,
                "contact_id": self.contact.id,
            },
        )
        self.inquiry = crm.create_inquiry(
            db,
            self.org.id,
            {"subject": "Implant pricing", "body": "Prices please", "lead_id": self.lead.id},
        )
        self.base = f"/api/v1/organizations/{self.org.id}"

    def run(self) -> AgentRun:
        run = AgentRun(
            organization_id=self.org.id,
            inquiry_id=self.inquiry.id,
            started_by=self.admin.id,
            status=RunStatus.awaiting_approval,
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    def approval(
        self, action: ActionType, payload: dict[str, object], *, position: int = 0
    ) -> Approval:
        return create_approval(
            self.db,
            organization_id=self.org.id,
            run_id=self.run().id,
            requested_by=self.admin.id,
            action_type=action,
            payload=payload,
            position=position,
        )

    def update_lead(self, status: str = "qualified") -> Approval:
        return self.approval(
            ActionType.update_lead,
            {"lead_id": str(self.lead.id), "status": status, "notes": "Customer confirmed budget"},
        )

    def reply(self, body: str = "We can see you Tuesday.") -> Approval:
        return self.approval(
            ActionType.prepare_customer_response,
            {
                "lead_id": str(self.lead.id),
                "contact_id": str(self.contact.id),
                "to": self.contact.email,
                "recipient_snapshot": self.contact.email,
                "subject": "Your appointment",
                "body": body,
            },
        )

    def login(self, client: TestClient, who: User) -> dict[str, object]:
        return login(client, who.email, PASSWORD)


@pytest.fixture
def world(db: Session) -> World:
    return World(db)


def _get(client: TestClient, world: World, approval: Approval) -> dict[str, object]:
    response = client.get(f"{world.base}/approvals/{approval.id}")
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


# --- Context enrichment -------------------------------------------------------------------


def test_context_resolves_real_records_instead_of_placeholders(
    client: TestClient, world: World
) -> None:
    approval = world.update_lead()
    world.login(client, world.admin)
    body = _get(client, world, approval)
    context = body["context"]
    assert isinstance(context, dict)
    labels = {record["role"]: record["label"] for record in context["records"]}
    assert labels["lead"] == "Implant programme"
    assert labels["company"] == "Harbor Dental"
    assert labels["contact"] == "Dana Fictional"
    assert labels["inquiry"] == "Implant pricing"
    assert context["operation"] == "Update lead"
    assert context["requested_by_name"] == "Ada Admin"
    assert context["origin"]["kind"] == "agent"
    change = context["changes"][0]
    assert (change["field"], change["proposed"], change["current"]) == (
        "status",
        "qualified",
        "new",
    )
    assert "snapshot" in context["snapshot_note"].lower() or "proposed" in context["snapshot_note"]
    # Enrichment is display-only: the stored payload and hash are untouched.
    stored = world.db.get(Approval, approval.id)
    assert stored is not None
    assert body["payload_hash"] == stored.payload_hash
    assert body["payload"] == stored.payload


def test_message_context_shows_actual_recipient_channel_subject_and_body(
    client: TestClient, world: World
) -> None:
    approval = world.reply("Hello Dana, Tuesday works.")
    world.login(client, world.admin)
    context = _get(client, world, approval)["context"]
    assert isinstance(context, dict)
    fields = {item["key"]: item["value"] for item in context["fields"]}
    assert fields["recipient"] == world.contact.email
    assert fields["subject"] == "Your appointment"
    assert fields["body"] == "Hello Dana, Tuesday works."
    assert context["consequence"]["kind"] == "external_message"
    assert context["consequence"]["irreversible"] is True
    assert "sandbox" in context["consequence"]["summary"].lower()
    assert context["drift"][0]["changed"] is False


def test_changed_recipient_is_reported_and_blocks_execution(
    client: TestClient, world: World
) -> None:
    approval = world.reply()
    world.contact.email = "someone.else@example.com"
    world.db.commit()
    world.login(client, world.admin)
    context = _get(client, world, approval)["context"]
    assert isinstance(context, dict)
    assert context["drift"][0]["changed"] is True
    assert context["drift"][0]["current"] == "someone.else@example.com"
    assert {item["code"] for item in context["blockers"]} == {"recipient_changed"}


def test_archived_and_missing_records_are_reported_not_hidden(
    client: TestClient, world: World
) -> None:
    approval = world.update_lead()
    ghost = world.approval(
        ActionType.update_lead, {"lead_id": str(uuid.uuid4()), "status": "qualified"}, position=1
    )
    crm.delete_lead(world.db, world.org.id, world.lead.id)
    world.login(client, world.admin)
    archived = _get(client, world, approval)["context"]
    missing = _get(client, world, ghost)["context"]
    assert isinstance(archived, dict) and isinstance(missing, dict)
    lead = next(item for item in archived["records"] if item["role"] == "lead")
    assert lead["state"] == "archived"
    assert archived["blockers"][0]["code"] == "record_unavailable"
    assert archived["can_decide"] is True  # a human can still reject it
    gone = next(item for item in missing["records"] if item["role"] == "lead")
    assert gone["state"] == "unavailable"
    assert "no longer available" in gone["label"]


def test_assistant_origin_and_resulting_record(client: TestClient, world: World) -> None:
    from app.domains.assistant.models import AssistantProposal, Conversation, Message

    approval = world.reply()
    conversation = Conversation(organization_id=world.org.id, user_id=world.admin.id, title="Chat")
    world.db.add(conversation)
    world.db.flush()
    message = Message(
        organization_id=world.org.id,
        conversation_id=conversation.id,
        role="assistant",
        content="Proposal",
    )
    world.db.add(message)
    world.db.flush()
    world.db.add(
        AssistantProposal(
            organization_id=world.org.id,
            conversation_id=conversation.id,
            message_id=message.id,
            kind="follow_up",
            status="submitted",
            title="Qualify the implant lead",
            summary="The customer confirmed budget.",
            payload={},
            approval_id=approval.id,
        )
    )
    world.db.commit()
    world.login(client, world.admin)
    context = _get(client, world, approval)["context"]
    assert isinstance(context, dict)
    assert context["origin"]["kind"] == "assistant"
    assert context["origin"]["detail"] == "Qualify the implant lead"
    proposal = next(r for r in context["records"] if r["role"] == "assistant_proposal")
    assert proposal["type"] == "assistant_conversation"
    assert proposal["id"] == str(conversation.id)
    assert context["justification"]


def test_permissions_come_from_the_server_not_the_client(client: TestClient, world: World) -> None:
    approval = world.update_lead()
    world.login(client, world.staff)
    staff_view = _get(client, world, approval)["context"]
    assert isinstance(staff_view, dict)
    assert staff_view["can_decide"] is False and staff_view["can_execute"] is False
    world.login(client, world.admin)
    admin_view = _get(client, world, approval)["context"]
    assert isinstance(admin_view, dict)
    assert admin_view["can_decide"] is True


# --- Directory ---------------------------------------------------------------------------


def _list(client: TestClient, world: World, **params: object) -> dict[str, object]:
    response = client.get(f"{world.base}/approvals", params=params)
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


def test_directory_filters_search_pagination_and_facets_cover_the_whole_set(
    client: TestClient, world: World
) -> None:
    for index in range(7):
        world.update_lead("qualified" if index % 2 else "contacted")
    replies = [world.reply(f"Reply {index}") for index in range(3)]
    old = world.update_lead("lost")
    old.expires_at = datetime.now(UTC) - timedelta(hours=1)
    decide(world.db, world.org.id, replies[0].id, world.admin.id, approved=False, note="no")
    world.db.commit()
    world.login(client, world.admin)

    everything = _list(client, world, page_size=5)
    assert everything["total"] == 11
    assert len(everything["items"]) == 5  # type: ignore[arg-type]
    last = _list(client, world, page_size=5, page=3)
    assert len(last["items"]) == 1  # type: ignore[arg-type]

    pending = _list(client, world, status="pending")
    assert pending["total"] == 9  # expired and rejected rows are not pending
    expired = _list(client, world, status="expired")
    assert expired["total"] == 1
    assert expired["items"][0]["context"]["effective_status"] == "expired"  # type: ignore[index]
    both = _list(client, world, status=["pending", "rejected"])
    assert both["total"] == 10

    only_replies = _list(client, world, operation="prepare_customer_response")
    assert only_replies["total"] == 3
    facets = only_replies["facets"]
    assert isinstance(facets, dict)
    # Operation facet ignores its own filter; status facet respects it.
    assert facets["operation"]["update_lead"] == 8
    assert sum(facets["status"].values()) == 3
    assert _list(client, world, origin="agent")["total"] == 11
    assert _list(client, world, origin="inbox")["total"] == 0

    assert _list(client, world, q="Reply 1")["total"] == 1
    assert _list(client, world, q="Implant programme")["total"] == 11  # lead title
    assert _list(client, world, q="Dana Fictional")["total"] == 3  # contact name
    assert _list(client, world, q="Ada Admin")["total"] == 11  # requester
    assert _list(client, world, q="100%_nothing")["total"] == 0  # wildcard characters are literal


def test_directory_rejects_unknown_filters(client: TestClient, world: World) -> None:
    world.login(client, world.admin)
    assert client.get(f"{world.base}/approvals", params={"status": "bogus"}).status_code == 422
    assert client.get(f"{world.base}/approvals", params={"origin": "nope"}).status_code == 422
    assert client.get(f"{world.base}/approvals", params={"sort": "random"}).status_code == 422


def test_directory_enrichment_does_not_scale_queries_with_page_size(
    client: TestClient, world: World
) -> None:
    for _ in range(12):
        world.reply()
    world.login(client, world.admin)
    counts: list[int] = []

    def measure(size: int) -> int:
        statements: list[str] = []

        def count(_c, _cur, statement, *_rest):  # type: ignore[no-untyped-def]
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", count)
        try:
            _list(client, world, page_size=size)
        finally:
            event.remove(engine, "before_cursor_execute", count)
        return len(statements)

    counts = [measure(2), measure(12)]
    assert counts[1] - counts[0] <= 2, counts


# --- Tenant isolation --------------------------------------------------------------------


def test_other_organisations_records_never_enter_context(
    client: TestClient, db: Session, world: World
) -> None:
    other = World(db, "bravo")
    foreign = world.approval(
        ActionType.update_lead, {"lead_id": str(other.lead.id), "status": "qualified"}
    )
    world.login(client, world.admin)
    context = _get(client, world, foreign)["context"]
    assert isinstance(context, dict)
    lead = next(item for item in context["records"] if item["role"] == "lead")
    assert lead["state"] == "unavailable"
    assert "Implant programme" not in str(context)
    # The other tenant's admin cannot read this approval at all.
    other.login(client, other.admin)
    assert client.get(f"{world.base}/approvals/{foreign.id}").status_code == 404
    assert _list(client, other)["total"] == 0


def test_cross_tenant_decision_and_execution_are_refused(
    client: TestClient, db: Session, world: World
) -> None:
    other = World(db, "charlie")
    approval = world.update_lead()
    session = other.login(client, other.admin)
    path = f"{world.base}/approvals/{approval.id}"
    assert client.post(f"{path}/approve", json={}, headers=_csrf(session)).status_code in {403, 404}
    assert client.post(f"{path}/execute", headers=_csrf(session)).status_code in {403, 404}
    db.expire_all()
    stored = db.get(Approval, approval.id)
    assert stored is not None and stored.status == ApprovalStatus.pending


# --- Execution preconditions -------------------------------------------------------------


def test_execution_rechecks_that_the_target_lead_is_still_active(world: World) -> None:
    approval = world.update_lead("qualified")
    decide(world.db, world.org.id, approval.id, world.admin.id, approved=True, note=None)
    crm.delete_lead(world.db, world.org.id, world.lead.id)  # archives
    with pytest.raises(AppError) as caught:
        execute_approved(world.db, world.org.id, approval.id)
    assert caught.value.code == "record_unavailable"
    world.db.expire_all()
    stored = world.db.get(Approval, approval.id)
    lead = world.db.get(Lead, world.lead.id)
    assert stored is not None and lead is not None
    assert stored.status == ApprovalStatus.failed
    assert stored.execution_error and "no longer available" in stored.execution_error
    assert lead.status == LeadStatus.new  # the outdated operation was not applied
    with pytest.raises(AppError):  # and it does not run later either
        execute_approved(world.db, world.org.id, approval.id)


def test_create_lead_does_not_attach_to_an_archived_company(world: World) -> None:
    approval = world.approval(
        ActionType.create_lead,
        {"title": "New lead", "status": "new", "company_id": str(world.company.id)},
    )
    decide(world.db, world.org.id, approval.id, world.admin.id, approved=True, note=None)
    crm.delete_company(world.db, world.org.id, world.company.id)
    before = world.db.scalar(select(func.count()).select_from(Lead)) or 0
    with pytest.raises(AppError) as caught:
        execute_approved(world.db, world.org.id, approval.id)
    assert caught.value.code == "record_unavailable"
    assert (world.db.scalar(select(func.count()).select_from(Lead)) or 0) == before


def test_execution_result_appears_as_a_linked_record(client: TestClient, world: World) -> None:
    approval = world.approval(
        ActionType.create_lead,
        {"title": "Referral from Dana", "status": "new", "company_id": str(world.company.id)},
    )
    session = world.login(client, world.admin)
    path = f"{world.base}/approvals/{approval.id}"
    approved = client.post(f"{path}/approve", json={}, headers=_csrf(session))
    assert approved.status_code == 200
    ctx = approved.json()["context"]
    assert ctx["effective_status"] == "approved" and ctx["can_execute"] is True
    assert ctx["execution"]["result_records"] == []  # approval is not execution
    executed = client.post(f"{path}/execute", headers=_csrf(session))
    assert executed.status_code == 200, executed.text
    body = executed.json()
    assert body["status"] == "executed"
    result = body["context"]["execution"]["result_records"][0]
    assert (result["type"], result["label"], result["state"]) == (
        "lead",
        "Referral from Dana",
        "available",
    )
    assert body["context"]["can_execute"] is False


def test_failed_and_uncertain_states_offer_no_recovery_control(
    client: TestClient, world: World
) -> None:
    failed = world.update_lead()
    failed.status = ApprovalStatus.failed
    failed.execution_error = "record_unavailable"
    uncertain = world.reply()
    uncertain.status = ApprovalStatus.needs_attention
    uncertain.execution_error = "execution_uncertain"
    world.db.commit()
    world.login(client, world.admin)
    for approval, word in ((failed, "new approval"), (uncertain, "not repeat")):
        execution = _get(client, world, approval)["context"]["execution"]  # type: ignore[index]
        assert execution["recovery_available"] is False
        assert word in execution["guidance"]
        assert execution["error_reason"]
    context = _get(client, world, failed)["context"]
    assert isinstance(context, dict)
    assert context["can_execute"] is False and context["can_decide"] is False


# --- Governed delivery through the Inbox -------------------------------------------------


def _messages() -> int:
    assert SINK is not None
    with SINK.lock:
        return len(SINK.messages)


def test_inbox_reply_is_approved_by_an_admin_and_delivered_once(
    client: TestClient, db: Session, world: World
) -> None:
    conversation = InboxConversation(
        organization_id=world.org.id,
        subject="Implant pricing",
        channel="email",
        status=InboxStatus.open,
        unread_count=1,
        contact_id=world.contact.id,
        lead_id=world.lead.id,
    )
    db.add(conversation)
    db.flush()
    db.add(
        InboxMessage(
            organization_id=world.org.id,
            conversation_id=conversation.id,
            channel="email",
            direction="inbound",
            sender=str(world.contact.email),
            recipient="support@example.com",
            provider_message_id=f"<{uuid.uuid4().hex}@example.com>",
            body="Could you confirm Tuesday?",
        )
    )
    db.commit()
    _ = _register_inbound  # imported for parity with the Inbox tests

    staff = world.login(client, world.staff)
    submitted = client.post(
        f"{world.base}/inbox/{conversation.id}/submit-for-approval",
        json={
            "recipient": world.contact.email,
            "subject": "Re: Implant pricing",
            "body": "Tuesday at 10:00 works for us.",
        },
        headers=_csrf(staff),
    )
    assert submitted.status_code == 200, submitted.text
    approval_id = submitted.json()["approval_id"]
    path = f"{world.base}/approvals/{approval_id}"

    # The staff member can review but not decide.
    detail = client.get(path).json()
    assert detail["context"]["origin"]["kind"] == "inbox"
    assert detail["context"]["can_decide"] is False
    refused = client.post(f"{path}/approve", json={}, headers=_csrf(staff))
    assert refused.status_code == 403

    admin = world.login(client, world.admin)
    detail = client.get(path).json()
    fields = {item["key"]: item["value"] for item in detail["context"]["fields"]}
    assert fields["recipient"] == world.contact.email
    assert fields["body"] == "Tuesday at 10:00 works for us."
    roles = {item["role"] for item in detail["context"]["records"]}
    assert {"conversation", "lead", "contact", "company"} <= roles
    sent_before = _messages()

    approved = client.post(f"{path}/approve", json={}, headers=_csrf(admin))
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert _messages() == sent_before  # approving is not delivering
    assert client.post(f"{path}/approve", json={}, headers=_csrf(admin)).status_code == 409

    executed = client.post(f"{path}/execute", headers=_csrf(admin))
    assert executed.status_code == 200, executed.text
    body = executed.json()
    assert body["status"] == "executed"
    assert body["context"]["execution"]["attempts"] == 1
    assert body["context"]["execution"]["result_records"][0]["type"] == "email"
    assert _messages() == sent_before + 1

    again = client.post(f"{path}/execute", headers=_csrf(admin))
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "already_executed"
    assert _messages() == sent_before + 1
    db.expire_all()
    emails = list(
        db.scalars(select(EmailMessage).where(EmailMessage.organization_id == world.org.id))
    )
    assert len(emails) == 1 and emails[0].recipient == world.contact.email
    outbound = list(
        db.scalars(
            select(InboxMessage).where(
                InboxMessage.conversation_id == conversation.id,
                InboxMessage.direction == "outbound",
            )
        )
    )
    assert len(outbound) == 1 and outbound[0].body == "Tuesday at 10:00 works for us."
    intents = list(
        db.scalars(select(ExecutionIntent).where(ExecutionIntent.organization_id == world.org.id))
    )
    assert len(intents) == 1 and intents[0].status.value == "succeeded"


def test_membership_roles_decide_authority(db: Session, world: World) -> None:
    roles = {
        row.user_id: row.role
        for row in db.scalars(select(Membership).where(Membership.organization_id == world.org.id))
    }
    assert roles[world.admin.id] == MembershipRole.admin
    assert roles[world.staff.id] == MembershipRole.staff
    assert isinstance(db.get(Organization, world.org.id), Organization)


def test_concurrent_conflicting_decisions_resolve_to_exactly_one(world: World) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from app.core.database import SessionLocal

    approval = world.update_lead()
    organization_id, approval_id, admin_id = world.org.id, approval.id, world.admin.id

    def attempt(approved: bool) -> str:
        session = SessionLocal()
        try:
            decide(session, organization_id, approval_id, admin_id, approved=approved, note=None)
            return "ok"
        except AppError as exc:
            return exc.code
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(attempt, [True, False]))
    assert results == ["already_decided", "ok"]
    world.db.expire_all()
    stored = world.db.get(Approval, approval_id)
    assert stored is not None
    assert stored.status in {ApprovalStatus.approved, ApprovalStatus.rejected}
    assert stored.decided_by == admin_id and stored.decided_at is not None
