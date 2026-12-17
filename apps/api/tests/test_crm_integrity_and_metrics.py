"""Phase 1.1: metric contract and CRM relationship integrity."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.analytics import service as analytics
from app.domains.crm import service as crm
from app.domains.crm.metrics import ACTIVE_LEAD_STATUSES
from app.domains.crm.models import LeadStatus
from app.domains.identity.models import MembershipRole
from app.domains.provenance.origin import DataScope
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login


class _Ctx:
    def __init__(self, client: TestClient, db: Session, slug: str) -> None:
        self.user = make_user(db, f"{slug}@example.com")
        self.org = make_organization(db, slug, slug)
        make_membership(db, self.user, self.org, MembershipRole.admin)
        session = login(client, self.user.email, PASSWORD)
        self.client = client
        self.root = f"/api/v1/organizations/{self.org.id}"
        self.headers = {"X-CSRF-Token": str(session["csrf_token"])}

    def post(self, path: str, body: dict[str, object]) -> dict[str, object]:
        response = self.client.post(f"{self.root}{path}", json=body, headers=self.headers)
        assert response.status_code in {200, 201}, response.text
        return response.json()

    def attempt(self, method: str, path: str, body: dict[str, object]):  # type: ignore[no-untyped-def]
        return self.client.request(method, f"{self.root}{path}", json=body, headers=self.headers)


def _setup(client: TestClient, db: Session, slug: str) -> _Ctx:
    return _Ctx(client, db, slug)


def _company(ctx: _Ctx, name: str) -> str:
    return str(ctx.post("/companies", {"name": name})["id"])


def _contact(ctx: _Ctx, name: str, company_id: str | None) -> str:
    body: dict[str, object] = {"full_name": name}
    if company_id:
        body["company_id"] = company_id
    return str(ctx.post("/contacts", body)["id"])


def _error(response) -> dict[str, object]:  # type: ignore[no-untyped-def]
    return response.json()["error"]


# --- Workstream A: metric contract ------------------------------------------------------


def test_lead_metrics_are_consistent_and_sum_to_total(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "metrics-consistent")
    for status in ("new", "contacted", "qualified", "qualified", "unqualified", "won", "lost"):
        ctx.post("/leads", {"title": f"Lead {status}", "status": status})
    snapshot = analytics.snapshot(db, ctx.org.id, scope=DataScope.all)
    metrics = snapshot["lead_metrics"]
    assert metrics["total"] == snapshot["leads_total"] == 7
    assert metrics["active"] == 4
    assert (metrics["won"], metrics["lost"], metrics["unqualified"]) == (1, 1, 1)
    assert metrics["active"] + metrics["won"] + metrics["lost"] + metrics["unqualified"] == 7
    assert sum(row["count"] for row in snapshot["lead_status"]) == metrics["total"]
    assert {s.value for s in ACTIVE_LEAD_STATUSES} == {"new", "contacted", "qualified"}


def test_lead_metrics_empty_workspace_and_zero_denominator(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "metrics-empty")
    snapshot = analytics.snapshot(db, ctx.org.id, scope=DataScope.all)
    metrics = snapshot["lead_metrics"]
    assert (metrics["total"], metrics["active"], metrics["converted"]) == (0, 0, 0)
    assert (
        snapshot["qualification"]["conversion"]["rate"] is None
        if "conversion" in snapshot["qualification"]
        else True
    )
    assert snapshot["conversion"]["rate"] is None
    assert snapshot["sales"]["open_opportunities"] == 0


def test_lead_metrics_are_tenant_scoped(client: TestClient, db: Session) -> None:
    first = _setup(client, db, "metrics-tenant-a")
    first.post("/leads", {"title": "Mine", "status": "new"})
    other = make_organization(db, "metrics-tenant-b", "metrics-tenant-b")
    assert analytics.snapshot(db, other.id, scope=DataScope.all)["lead_metrics"]["total"] == 0
    assert analytics.snapshot(db, first.org.id, scope=DataScope.all)["lead_metrics"]["total"] == 1


def test_open_opportunities_exclude_won_and_lost_and_converted_counts_leads(
    client: TestClient, db: Session
) -> None:
    ctx = _setup(client, db, "metrics-opps")
    lead = str(ctx.post("/leads", {"title": "Converted lead", "status": "qualified"})["id"])
    ctx.post("/leads", {"title": "Plain lead", "status": "new"})
    ctx.post("/opportunities", {"title": "Open", "stage": "qualified", "lead_id": lead})
    ctx.post("/opportunities", {"title": "Won", "stage": "won", "lead_id": lead})
    ctx.post("/opportunities", {"title": "Lost", "stage": "lost"})
    snapshot = analytics.snapshot(db, ctx.org.id, scope=DataScope.all)
    assert snapshot["sales"]["opportunities_total"] == 3
    assert snapshot["sales"]["open_opportunities"] == 1
    assert snapshot["lead_metrics"]["converted"] == 1  # two opportunities, one lead


def test_metrics_honour_provenance_scope(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "metrics-scope")
    ctx.post("/leads", {"title": "Operational", "status": "new"})
    ctx.post("/leads", {"title": "Demo", "status": "new", "origin": "demo"})
    everything = analytics.snapshot(db, ctx.org.id, scope=DataScope.all)["lead_metrics"]["total"]
    operational = analytics.snapshot(db, ctx.org.id, scope=DataScope.operational)["lead_metrics"][
        "total"
    ]
    assert everything == 2
    assert operational == 1


# --- Workstream B: relationship integrity -----------------------------------------------


def test_valid_relationships_and_nullable_links_are_accepted(
    client: TestClient, db: Session
) -> None:
    ctx = _setup(client, db, "rel-valid")
    company = _company(ctx, "Acme")
    contact = _contact(ctx, "Ada", company)
    free_contact = _contact(ctx, "Freelancer", None)
    lead = ctx.post("/leads", {"title": "L", "company_id": company, "contact_id": contact})
    ctx.post("/leads", {"title": "Free", "company_id": company, "contact_id": free_contact})
    ctx.post("/leads", {"title": "Bare"})
    ctx.post("/leads", {"title": "Contact only", "contact_id": contact})
    ctx.post("/opportunities", {"title": "O", "company_id": company, "lead_id": lead["id"]})
    assert ctx.attempt("PATCH", f"/leads/{lead['id']}", {"company_id": None}).status_code == 200


def test_lead_rejects_contact_from_another_company(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "rel-lead-mismatch")
    acme, globex = _company(ctx, "Acme"), _company(ctx, "Globex")
    contact = _contact(ctx, "Ada", acme)
    response = ctx.attempt(
        "POST", "/leads", {"title": "Bad", "company_id": globex, "contact_id": contact}
    )
    assert response.status_code == 422
    error = _error(response)
    assert error["code"] == "contact_company_mismatch"
    assert error["details"][0]["loc"] == ["body", "contact_id"]  # type: ignore[index]
    assert "Acme" in str(error["message"])


def test_partial_update_checks_the_effective_relationship(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "rel-partial")
    acme, globex = _company(ctx, "Acme"), _company(ctx, "Globex")
    contact = _contact(ctx, "Ada", acme)
    lead = ctx.post("/leads", {"title": "L", "company_id": acme, "contact_id": contact})
    # Changing only the company must be checked against the stored contact.
    response = ctx.attempt("PATCH", f"/leads/{lead['id']}", {"company_id": globex})
    assert response.status_code == 422
    assert _error(response)["code"] == "contact_company_mismatch"
    # Unrelated edits still pass, and so does reassigning both together to a coherent pair.
    assert ctx.attempt("PATCH", f"/leads/{lead['id']}", {"title": "Renamed"}).status_code == 200
    other_contact = _contact(ctx, "Gil", globex)
    both = ctx.attempt(
        "PATCH", f"/leads/{lead['id']}", {"company_id": globex, "contact_id": other_contact}
    )
    assert both.status_code == 200, both.text
    unchanged = ctx.attempt("GET", f"/leads/{lead['id']}", {})
    assert unchanged.json()["company_id"] == globex


def test_cross_tenant_references_are_rejected_everywhere(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "rel-tenant-a")
    foreign = _setup(client, db, "rel-tenant-b")
    foreign_company = _company(foreign, "Foreign Co")
    foreign_contact = _contact(foreign, "Foreign Person", foreign_company)
    foreign_lead = str(foreign.post("/leads", {"title": "Foreign"})["id"])
    # Log back in as the first tenant.
    client.cookies.clear()
    session = login(client, ctx.user.email, PASSWORD)
    ctx.headers = {"X-CSRF-Token": str(session["csrf_token"])}
    for method, path, body in (
        ("POST", "/leads", {"title": "x", "company_id": foreign_company}),
        ("POST", "/leads", {"title": "x", "contact_id": foreign_contact}),
        ("POST", "/opportunities", {"title": "x", "lead_id": foreign_lead}),
        ("POST", "/inquiries", {"subject": "s", "body": "x", "lead_id": foreign_lead}),
        ("POST", "/workflow-tasks", {"title": "x", "lead_id": foreign_lead}),
        ("POST", "/workflow-tasks", {"title": "x", "contact_id": foreign_contact}),
    ):
        response = ctx.attempt(method, path, body)
        assert response.status_code == 404, (path, response.text)
        assert _error(response)["code"] in {"related_record_not_found", "not_found"}, path


def test_multiple_opportunities_per_lead_stay_supported(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "rel-multi-opp")
    company = _company(ctx, "Acme")
    lead = str(
        ctx.post("/leads", {"title": "L", "status": "qualified", "company_id": company})["id"]
    )
    for stage in ("qualified", "won", "lost"):
        ctx.post(
            "/opportunities",
            {"title": f"Deal {stage}", "stage": stage, "lead_id": lead, "company_id": company},
        )
    # Lead status is not forced to follow any opportunity stage.
    assert crm.get_lead(db, ctx.org.id, uuid.UUID(lead)).status == LeadStatus.qualified


def test_opportunity_relationship_validation_on_create_update_and_restore(
    client: TestClient, db: Session
) -> None:
    ctx = _setup(client, db, "rel-opp")
    acme, globex = _company(ctx, "Acme"), _company(ctx, "Globex")
    ada = _contact(ctx, "Ada", acme)
    lead = str(ctx.post("/leads", {"title": "L", "company_id": acme})["id"])
    created = ctx.attempt(
        "POST", "/opportunities", {"title": "x", "company_id": globex, "lead_id": lead}
    )
    assert created.status_code == 422
    assert _error(created)["code"] == "lead_company_mismatch"
    created = ctx.attempt(
        "POST", "/opportunities", {"title": "x", "company_id": globex, "contact_id": ada}
    )
    assert _error(created)["code"] == "contact_company_mismatch"
    ok = ctx.post("/opportunities", {"title": "ok", "company_id": acme, "contact_id": ada})
    patched = ctx.attempt("PATCH", f"/opportunities/{ok['id']}", {"company_id": globex})
    assert patched.status_code == 422
    assert _error(patched)["code"] == "contact_company_mismatch"
    cleared = ctx.attempt("PATCH", f"/opportunities/{ok['id']}", {"contact_id": None})
    assert cleared.status_code == 200, cleared.text


def test_archived_records_cannot_be_newly_linked_but_old_links_survive(
    client: TestClient, db: Session
) -> None:
    ctx = _setup(client, db, "rel-archived")
    company = _company(ctx, "Acme")
    lead = str(ctx.post("/leads", {"title": "L", "company_id": company})["id"])
    assert ctx.attempt("DELETE", f"/companies/{company}", {}).status_code in {200, 204}
    blocked = ctx.attempt("POST", "/leads", {"title": "New", "company_id": company})
    assert blocked.status_code == 409
    assert _error(blocked)["code"] == "related_record_archived"
    assert ctx.attempt("PATCH", f"/leads/{lead}", {"title": "Edited"}).status_code == 200
    archived = ctx.attempt("DELETE", f"/leads/{lead}", {})
    assert archived.status_code in {200, 204}
    restored = ctx.attempt("POST", f"/leads/{lead}/restore", {})
    assert restored.status_code == 200, restored.text


def test_contact_company_change_is_blocked_while_active_records_depend_on_it(
    client: TestClient, db: Session
) -> None:
    ctx = _setup(client, db, "rel-contact-move")
    acme, globex = _company(ctx, "Acme"), _company(ctx, "Globex")
    contact = _contact(ctx, "Ada", acme)
    lead = ctx.post("/leads", {"title": "L", "company_id": acme, "contact_id": contact})
    response = ctx.attempt("PATCH", f"/contacts/{contact}", {"company_id": globex})
    assert response.status_code == 409
    assert _error(response)["code"] == "contact_company_in_use"
    # No silent reassignment happened.
    assert ctx.attempt("GET", f"/contacts/{contact}", {}).json()["company_id"] == acme
    ctx.attempt("PATCH", f"/leads/{lead['id']}", {"contact_id": None})
    assert ctx.attempt("PATCH", f"/contacts/{contact}", {"company_id": globex}).status_code == 200


def test_inquiry_company_must_match_lead_company(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "rel-inquiry")
    acme, globex = _company(ctx, "Acme"), _company(ctx, "Globex")
    lead = str(ctx.post("/leads", {"title": "L", "company_id": acme})["id"])
    bad = ctx.attempt(
        "POST", "/inquiries", {"subject": "s", "body": "hi", "company_id": globex, "lead_id": lead}
    )
    assert bad.status_code == 422
    assert _error(bad)["code"] == "lead_company_mismatch"
    ctx.post("/inquiries", {"subject": "s", "body": "hi", "company_id": acme, "lead_id": lead})
    ctx.post("/inquiries", {"subject": "s", "body": "no links"})


def test_task_links_must_be_coherent(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "rel-task")
    acme, globex = _company(ctx, "Acme"), _company(ctx, "Globex")
    ada = _contact(ctx, "Ada", acme)
    lead = str(ctx.post("/leads", {"title": "L", "company_id": globex})["id"])
    bad = ctx.attempt("POST", "/workflow-tasks", {"title": "t", "lead_id": lead, "contact_id": ada})
    assert bad.status_code == 422
    assert _error(bad)["code"] == "contact_company_mismatch"
    other_lead = str(ctx.post("/leads", {"title": "M"})["id"])
    opportunity = ctx.post("/opportunities", {"title": "O", "lead_id": other_lead})
    mismatch = ctx.attempt(
        "POST",
        "/workflow-tasks",
        {"title": "t", "lead_id": lead, "opportunity_id": opportunity["id"]},
    )
    assert _error(mismatch)["code"] == "opportunity_lead_mismatch"
    assert ctx.attempt("POST", "/workflow-tasks", {"title": "free"}).status_code == 201


def test_inbox_contact_change_no_longer_drops_the_lead_silently(
    client: TestClient, db: Session
) -> None:
    from app.domains.inbox.models import InboxConversation, InboxStatus

    ctx = _setup(client, db, "rel-inbox")
    company = _company(ctx, "Acme")
    ada, bob = _contact(ctx, "Ada", company), _contact(ctx, "Bob", company)
    lead = str(ctx.post("/leads", {"title": "L", "company_id": company, "contact_id": ada})["id"])
    conversation = InboxConversation(
        organization_id=ctx.org.id,
        subject="s",
        status=InboxStatus.open,
        unread_count=0,
        channel="email",
        contact_id=uuid.UUID(ada),
        lead_id=uuid.UUID(lead),
    )
    db.add(conversation)
    db.commit()
    response = ctx.attempt("PATCH", f"/inbox/{conversation.id}/contact", {"contact_id": bob})
    assert response.status_code == 409
    assert _error(response)["code"] == "inbox_contact_mismatch"
    db.refresh(conversation)
    assert conversation.lead_id == uuid.UUID(lead)
    assert conversation.contact_id == uuid.UUID(ada)


# --- internal service / automation paths ------------------------------------------------


def test_service_layer_enforces_the_same_rules_as_http(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "rel-service")
    acme, globex = _company(ctx, "Acme"), _company(ctx, "Globex")
    contact = uuid.UUID(_contact(ctx, "Ada", acme))
    try:
        crm.create_lead(
            db,
            ctx.org.id,
            ctx.user.id,
            {"title": "Agent lead", "company_id": uuid.UUID(globex), "contact_id": contact},
            commit=False,
        )
    except AppError as error:
        assert error.code == "contact_company_mismatch"
        assert error.details and error.details[0]["loc"] == ["body", "contact_id"]
    else:
        raise AssertionError("service accepted a contact of another company")
    db.rollback()


def test_assistant_task_proposal_uses_relationship_validation(
    client: TestClient, db: Session
) -> None:
    from app.domains.assistant import operations

    ctx = _setup(client, db, "rel-assistant")
    acme, globex = _company(ctx, "Acme"), _company(ctx, "Globex")
    contact = uuid.UUID(_contact(ctx, "Ada", acme))
    lead = uuid.UUID(str(ctx.post("/leads", {"title": "L", "company_id": globex})["id"]))

    class _Row:
        organization_id = ctx.org.id

    class _Proposal:
        title = "Follow up"
        payload = {"lead_id": str(lead), "contact_id": str(contact)}
        status = "pending"
        task_id = None

    try:
        operations._create_task(db, _Row(), _Proposal(), ctx.user.id)  # type: ignore[arg-type]
    except AppError as error:
        assert error.code == "contact_company_mismatch"
    else:
        raise AssertionError("assistant created an inconsistent task")
    db.rollback()


# --- terminal opportunity rules ----------------------------------------------------------


def test_terminal_opportunity_values_are_checked_only_when_supplied(
    client: TestClient, db: Session
) -> None:
    ctx = _setup(client, db, "rel-terminal")
    future = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    bad_probability = ctx.attempt(
        "POST", "/opportunities", {"title": "w", "stage": "won", "probability": 0.4}
    )
    assert _error(bad_probability)["code"] == "terminal_probability_mismatch"
    bad_date = ctx.attempt(
        "POST", "/opportunities", {"title": "w", "stage": "won", "expected_close_date": future}
    )
    assert _error(bad_date)["code"] == "terminal_close_date_in_future"
    open_deal = ctx.post(
        "/opportunities", {"title": "o", "stage": "new", "expected_close_date": future}
    )
    # Moving a deal with a future forecast date to won is refused with an actionable error;
    # nothing is rewritten.
    moved = ctx.attempt("PATCH", f"/opportunities/{open_deal['id']}", {"stage": "won"})
    assert moved.status_code == 422
    fixed = ctx.attempt(
        "PATCH",
        f"/opportunities/{open_deal['id']}",
        {"stage": "won", "expected_close_date": datetime.now(UTC).isoformat()},
    )
    assert fixed.status_code == 200, fixed.text
    assert ctx.post("/opportunities", {"title": "ok", "stage": "won", "probability": 1})["id"]
    assert ctx.post("/opportunities", {"title": "ok", "stage": "lost", "probability": 0})["id"]
