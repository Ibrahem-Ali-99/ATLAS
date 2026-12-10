"""Qualification through the normal Assistant message endpoint."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.automation.models import WorkflowKind, WorkflowRun, WorkflowStatus, WorkflowTask
from app.domains.crm.models import Company, Contact, Inquiry, Lead, LeadStatus, Opportunity
from app.domains.identity.models import MembershipRole
from app.integrations.language import get_chat_client, get_embedding_client
from tests.ai_clients import HashEmbeddingClient
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_assistant import _process_ingestion
from tests.test_assistant_routing import ForbiddenChat
from tests.test_crm import _csrf, _org


@pytest.fixture
def business(client: TestClient, db: Session):
    user = make_user(db, "evaluation@example.com")
    org = make_organization(db, "Fictional Freight", "fictional-business")
    foreign = make_organization(db, "Other Freight", "foreign-business")
    make_membership(db, user, org, MembershipRole.admin)
    company = Company(organization_id=org.id, name="Maple Freight", industry="Logistics")
    overseas = Company(organization_id=foreign.id, name="Foreign Freight")
    db.add_all([company, overseas])
    db.flush()
    contact = Contact(
        organization_id=org.id,
        company_id=company.id,
        full_name="Casey Pine",
        email="casey@maple.example",
    )
    db.add(contact)
    db.flush()
    lead = Lead(
        organization_id=org.id,
        company_id=company.id,
        contact_id=contact.id,
        owner_user_id=user.id,
        title="Maple renewal",
        status=LeadStatus.qualified,
    )
    unassigned = Lead(organization_id=org.id, title="Ash storage", status=LeadStatus.qualified)
    db.add_all([lead, unassigned])
    db.flush()
    db.add_all(
        [
            Inquiry(
                organization_id=org.id,
                company_id=company.id,
                lead_id=lead.id,
                subject="Extended loading hours",
                body="Can we load after 18:00?",
            ),
            Opportunity(
                organization_id=org.id,
                lead_id=lead.id,
                company_id=company.id,
                title="Maple expansion",
                value=120000,
                currency="GBP",
                stage="proposal",
                probability=0.8,
                owner_user_id=user.id,
            ),
            Opportunity(
                organization_id=org.id,
                title="Pine pilot",
                value=40000,
                currency="EUR",
                stage="new",
                probability=0.5,
                owner_user_id=user.id,
            ),
            WorkflowRun(
                organization_id=org.id,
                kind=WorkflowKind.lead_processing,
                status=WorkflowStatus.failed,
                idempotency_key="a" * 64,
                lead_id=lead.id,
                payload={},
                last_error="Fixture webhook timeout",
            ),
        ]
    )
    db.commit()
    client.app.dependency_overrides[get_chat_client] = lambda: ForbiddenChat()
    client.app.dependency_overrides[get_embedding_client] = lambda: HashEmbeddingClient()
    session = login(client, user.email, PASSWORD)
    base = f"/api/v1/organizations/{_org(session)}"
    headers = _csrf(session)

    def ask(prompt: str):
        created = client.post(base + "/conversations", json={}, headers=headers)
        assert created.is_success, created.text
        response = client.post(
            base + f"/conversations/{created.json()['id']}/messages",
            json={"content": prompt},
            headers=headers,
        )
        assert response.is_success, response.text
        return response.json()["message"]

    return ask, base, headers, overseas.id


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [
        (
            "/business customer Maple Freight",
            ("Maple Freight", "Extended loading hours", "Maple expansion"),
        ),
        ("/business lead Ash storage", ("qualified", "Contact unassigned", "Owner unassigned")),
        ("/business unassigned", ("Ash storage",)),
        ("/business priorities", ("Maple expansion", "score")),
        (
            "/business compare Maple expansion | Pine pilot",
            ("Maple expansion", "Pine pilot", "GBP", "EUR"),
        ),
        ("/business failures", ("lead_processing", "timeout")),
        ("/business analytics", ("120000", "40000", "GBP", "EUR")),
    ],
)
def test_explicit_business_reads(business, request_text, expected):
    ask, _, _, _ = business
    message = ask(request_text)
    assert all(value.casefold() in message["content"].casefold() for value in expected), message
    assert message["steps"] and not message["proposals"]
    if request_text.endswith("unassigned"):
        assert "Maple renewal" not in message["content"]


@pytest.mark.parametrize(
    ("request_text", "kind"),
    [
        ("/business follow-ups", "task"),
        ("/business appointment Maple renewal", "appointment"),
        ("/business response Maple renewal", "follow_up"),
    ],
)
def test_explicit_proposals_require_confirmation(business, db: Session, request_text, kind):
    ask, _, _, _ = business
    count = db.query(WorkflowTask).count()
    message = ask(request_text)
    assert any(p["kind"] == kind and p["approval_id"] is None for p in message["proposals"])
    assert db.query(WorkflowTask).count() == count


def test_business_research_cites_workspace_evidence(business, client: TestClient):
    ask, base, headers, _ = business
    uploaded = client.post(
        base + "/documents",
        headers=headers,
        files={
            "file": (
                "maple-rate-card.txt",
                b"The Maple storage rate is 26 pounds per pallet.",
                "text/plain",
            )
        },
    )
    assert uploaded.is_success, uploaded.text
    _process_ingestion()
    message = ask("/business research According to the Maple rate card, what is the storage rate?")
    assert "26 pounds" in message["content"]
    assert any(source["kind"] == "document" for source in message["sources"])


@pytest.mark.parametrize("pipeline", ["empty", "archived", "zero"])
def test_analytics_distinguishes_empty_and_zero_pipelines(business, db: Session, pipeline):
    ask, _, _, _ = business
    opportunities = list(db.query(Opportunity).all())
    for opportunity in opportunities:
        if pipeline == "empty":
            db.delete(opportunity)
        elif pipeline == "archived":
            opportunity.archived_at = datetime.now(UTC)
        else:
            opportunity.value = 0
    db.commit()

    answer = ask("/business analytics")["content"]
    if pipeline == "zero":
        assert "No eligible" not in answer and "GBP 0.00" in answer and "EUR 0.00" in answer
        assert "recorded at zero" in answer
    else:
        assert "No eligible pipeline opportunities were found." in answer
        assert "0.00" not in answer
    if pipeline == "empty":
        assert "no stored opportunities" in answer
    if pipeline == "archived":
        assert "2 stored opportunities are archived" in answer


def test_analytics_reports_opportunities_without_values(business, db: Session):
    ask, _, _, _ = business
    for opportunity in db.query(Opportunity).all():
        opportunity.value = None
    db.commit()

    answer = ask("/business analytics")["content"]
    assert "2 eligible opportunities have no recorded value" in answer
    assert "No eligible" not in answer and "0.00" not in answer
    assert "proposal: 1 opportunities" in answer and "new: 1 opportunities" in answer


def test_analytics_separates_valued_unvalued_and_archived_rows(business, db: Session):
    ask, _, _, _ = business
    anchor = db.query(Opportunity).filter(Opportunity.title == "Maple expansion").one()
    organization_id, owner_id = anchor.organization_id, anchor.owner_user_id
    db.add_all(
        [
            Opportunity(
                organization_id=organization_id,
                owner_user_id=owner_id,
                title="Unpriced survey",
                stage="new",
                currency="EUR",
            ),
            Opportunity(
                organization_id=organization_id,
                owner_user_id=owner_id,
                title="Closed archive",
                value=999,
                currency="USD",
                stage="won",
                archived_at=datetime.now(UTC),
            ),
        ]
    )
    db.commit()

    answer = ask("/business analytics")["content"]
    assert "GBP 120000.00" in answer and "EUR 40000.00" in answer
    assert "USD" not in answer and "999" not in answer
    assert "no value is recorded: 1 eligible opportunity" in answer
    assert "Excluded from pipeline totals: 1 archived opportunity" in answer


def test_analytics_retrieval_failure_reports_no_totals(business, monkeypatch):
    ask, _, _, _ = business

    def unavailable(*_args, **_kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr("app.domains.assistant.tools.intelligence_analytics", unavailable)
    message = ask("/business analytics")
    assert "No eligible" not in message["content"]
    assert "120000" not in message["content"] and "0.00" not in message["content"]
    assert any(step.get("status") == "failed" for step in message["steps"]), message


def test_business_missing_data_and_cross_tenant_ids(business):
    ask, _, _, foreign_id = business
    assert "No matching stored record" in ask(f"/business customer {foreign_id}")["content"]
    assert "two distinct" in ask("/business compare Pine pilot | Pine pilot")["content"]
    assert not ask("/business appointment Ash storage")["proposals"]
    assert not ask("/business response Ash storage")["proposals"]
    assert "/business customer" in ask("/business")["content"]


@pytest.mark.parametrize(
    "prompt",
    [
        "Compare the Maple expansion opportunity to Pine pilot.",
        "Compare Pine pilot against Maple expansion.",
        "Please compare opportunities Maple expansion and Pine pilot.",
        "Compare Maple expansion with Pine pilot.",
    ],
)
def test_natural_opportunity_comparison(business, prompt):
    ask, _, _, _ = business
    message = ask(prompt)
    assert all(
        value in message["content"] for value in ("Maple expansion", "Pine pilot", "GBP", "EUR")
    )


def test_natural_opportunity_comparison_clarifies_missing_record(business):
    ask, _, _, _ = business
    message = ask("Compare the Maple expansion opportunity to Alder freight.")
    assert "No stored opportunity matches 'Alder freight'" in message["content"]
    assert [step["tool_name"] for step in message["steps"]] == ["clarify"]


def test_natural_opportunity_comparison_clarifies_similar_names(business, db: Session):
    ask, _, _, _ = business
    original = db.query(Opportunity).filter_by(title="Maple expansion").one()
    db.add(
        Opportunity(
            organization_id=original.organization_id,
            owner_user_id=original.owner_user_id,
            title="Maple extension",
            currency="USD",
            stage="new",
        )
    )
    db.commit()
    ambiguous = ask("Compare the Maple opportunity to Pine pilot.")
    assert "Choose a specific opportunity" in ambiguous["content"]
    assert "Maple expansion" in ambiguous["content"]
    assert "Maple extension" in ambiguous["content"]
    specific = ask("Compare Maple expansion against Pine pilot.")
    assert "GBP" in specific["content"] and "EUR" in specific["content"]
    assert "USD" not in specific["content"]
