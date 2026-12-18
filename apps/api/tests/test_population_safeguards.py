"""The flagship population script rebuilds one fictional workspace, and only on request."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import engine
from app.db.tenant_relationships import cross_tenant_violations
from app.domains.crm.models import Company, Contact, Inquiry, Interaction, Lead, Opportunity
from app.domains.identity.models import Organization
from app.domains.inbox.models import InboxConversation, InboxMessage
from app.domains.knowledge.models import Document
from app.scripts import populate_review_flagship as populate
from app.scripts.schema import describe
from app.scripts.seed import SeedSettings, seed_identity
from tests.bootstrap import TEST_DATABASE_URL

TARGET = describe(TEST_DATABASE_URL)
APPLY = ["--apply", "--target", TARGET, "--workspace", "atlas-demo"]
RESET = [*APPLY, "--reset"]


@pytest.fixture
def workspaces(db: Session, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    settings = populate.get_settings().model_copy(update={"storage_dir": str(tmp_path)})
    monkeypatch.setattr(populate, "get_settings", lambda: settings)
    seed_identity(
        db,
        SeedSettings(
            seed_admin_email="admin@example.com",
            seed_admin_password="fictional-admin-pw",
            seed_admin_name="Avery Admin",
            seed_staff_email="staff@example.com",
            seed_staff_password="fictional-staff-pw",
            seed_staff_name="Sam Staff",
            seed_outsider_email="outsider@example.com",
            seed_outsider_password="fictional-outsider-pw",
            seed_outsider_name="Olivia Outsider",
        ),
    )
    ids = {o.slug: o.id for o in db.scalars(select(Organization))}
    db.add(Company(organization_id=ids["northwind"], name="Untouched Ltd"))
    db.commit()
    return ids


def _company_ids(db: Session, organization_id: Any) -> set[Any]:
    db.rollback()
    return set(db.scalars(select(Company.id).where(Company.organization_id == organization_id)))


def test_the_default_is_a_dry_run(
    db: Session, workspaces: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    before = _company_ids(db, workspaces["atlas-demo"])

    assert populate.main([]) == 0

    output = capsys.readouterr().out
    assert TARGET in output and "Dry run" in output
    assert _company_ids(db, workspaces["atlas-demo"]) == before


@pytest.mark.parametrize(
    "argv",
    [
        ["--apply"],
        ["--apply", "--workspace", "atlas-demo"],
        ["--apply", "--workspace", "atlas-demo", "--target", "127.0.0.1:5434/atlas"],
        ["--apply", "--target", TARGET],
        ["--apply", "--target", TARGET, "--workspace", "northwind"],
    ],
)
def test_writing_needs_the_exact_target_and_workspace(
    db: Session, workspaces: dict[str, Any], argv: list[str]
) -> None:
    before = _company_ids(db, workspaces["atlas-demo"])

    assert populate.main([*argv, "--reset"]) != 0
    assert _company_ids(db, workspaces["atlas-demo"]) == before


@pytest.mark.parametrize(
    ("update", "url"),
    [
        ({"environment": "production"}, TEST_DATABASE_URL),
        ({"public_demo": True}, TEST_DATABASE_URL),
        ({}, "postgresql+psycopg://u:p@db.example.com:5432/atlas"),
    ],
)
def test_unsafe_targets_are_refused(update: dict[str, Any], url: str) -> None:
    settings = populate.get_settings().model_copy(update=update)

    with pytest.raises(populate.UnsafeTarget):
        populate.check_target(settings, url)


def test_population_is_coherent_and_stays_in_its_workspace(
    db: Session, workspaces: dict[str, Any]
) -> None:
    other = _company_ids(db, workspaces["northwind"])

    assert populate.main(RESET) == 0

    flagship = workspaces["atlas-demo"]
    assert len(_company_ids(db, flagship)) == populate.COMPANY_COUNT
    assert _company_ids(db, workspaces["northwind"]) == other
    values = list(
        db.scalars(select(Opportunity.probability).where(Opportunity.organization_id == flagship))
    )
    assert len(values) == populate.OPPORTUNITY_COUNT
    assert all(0 <= value <= 1 for value in values)
    assert {0, 1} <= set(values)
    emails = db.scalars(select(Contact.email).where(Contact.organization_id == flagship))
    assert all(email.endswith(".example") for email in emails)
    documents = db.scalar(
        select(func.count()).select_from(Document).where(Document.organization_id == flagship)
    )
    assert documents == len(populate._POLICIES)
    with engine.connect() as connection:
        assert cross_tenant_violations(connection) == {}


def test_flagship_scenarios_are_varied_and_commercially_related(
    db: Session, workspaces: dict[str, Any]
) -> None:
    assert populate.main(RESET) == 0
    flagship = workspaces["atlas-demo"]

    companies = {
        row.id: row
        for row in db.scalars(select(Company).where(Company.organization_id == flagship))
    }
    contacts = list(db.scalars(select(Contact).where(Contact.organization_id == flagship)))
    leads = {
        row.id: row for row in db.scalars(select(Lead).where(Lead.organization_id == flagship))
    }
    opportunities = list(
        db.scalars(select(Opportunity).where(Opportunity.organization_id == flagship))
    )
    inquiries = list(db.scalars(select(Inquiry).where(Inquiry.organization_id == flagship)))
    interactions = list(
        db.scalars(select(Interaction).where(Interaction.organization_id == flagship))
    )
    conversations = list(
        db.scalars(select(InboxConversation).where(InboxConversation.organization_id == flagship))
    )
    messages = list(
        db.scalars(select(InboxMessage).where(InboxMessage.organization_id == flagship))
    )

    names = [contact.full_name for contact in contacts]
    assert len(names) == len(set(names))
    assert all(contact.phone for contact in contacts)
    assert all(contact.title for contact in contacts)
    assert all(
        company.website and company.website.endswith(".example") for company in companies.values()
    )
    assert all("Fictional record" not in (company.notes or "") for company in companies.values())

    for lead in leads.values():
        contact = next(item for item in contacts if item.id == lead.contact_id)
        assert contact.company_id == lead.company_id
        assert companies[lead.company_id].name.split()[0] in lead.title

    for opportunity in opportunities:
        lead = leads[opportunity.lead_id]
        assert opportunity.company_id == lead.company_id
        assert opportunity.contact_id == lead.contact_id
        assert "opportunity" not in opportunity.title.lower()

    inquiry_subjects = [item.subject for item in inquiries]
    assert len(set(inquiry_subjects)) >= 20
    assert all(not subject.startswith("Customer question:") for subject in inquiry_subjects)
    for inquiry in inquiries:
        lead = leads[inquiry.lead_id]
        assert inquiry.company_id == lead.company_id

    interaction_bodies = [item.body for item in interactions]
    assert len(set(interaction_bodies)) >= 12
    assert all("Logged the first enquiry" not in body for body in interaction_bodies)

    outbound = [item.body for item in messages if item.direction == "outbound"]
    inbound = [item.body for item in messages if item.direction == "inbound"]
    assert len(set(outbound)) >= 16
    assert len(set(inbound)) >= 16
    assert all(
        "A teammate will prepare a reviewed response shortly." not in body for body in outbound
    )

    contact_by_id = {contact.id: contact for contact in contacts}
    for conversation in conversations:
        lead = leads[conversation.lead_id]
        contact = contact_by_id[conversation.contact_id]
        company = companies[lead.company_id]
        assert contact.company_id == company.id
        assert conversation.contact_id == lead.contact_id
        assert company.name.split()[0] in conversation.subject
        assert not conversation.subject.startswith(f"{company.name}:")

    stored_copy = [
        *[item.subject for item in conversations],
        *[item.body for item in messages],
        *[item.subject for item in inquiries],
        *[item.body for item in inquiries],
        *interaction_bodies,
        *[item.title for item in leads.values()],
        *[item.notes or "" for item in leads.values()],
        *[item.title for item in opportunities],
    ]
    assert all("Co.." not in text for text in stored_copy)


def test_replacing_rows_needs_reset_and_repeats_the_same_shape(
    db: Session, workspaces: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    flagship = workspaces["atlas-demo"]
    seeded = _company_ids(db, flagship)
    assert seeded, "the identity seed leaves sample CRM rows behind"

    assert populate.main(APPLY) == populate.REFUSED
    assert "--reset" in capsys.readouterr().out
    assert _company_ids(db, flagship) == seeded

    assert populate.main(RESET) == 0
    first = _company_ids(db, flagship)
    assert populate.main(APPLY) == populate.REFUSED
    assert _company_ids(db, flagship) == first

    assert populate.main(RESET) == 0
    second = _company_ids(db, flagship)
    assert len(second) == len(first) and not second & first


def test_a_failed_rebuild_leaves_the_previous_data(
    db: Session, workspaces: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert populate.main(RESET) == 0
    before = _company_ids(db, workspaces["atlas-demo"])

    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("ingestion failed")

    monkeypatch.setattr(populate, "ingest_demo_documents", fail)
    with pytest.raises(RuntimeError, match="ingestion failed"):
        populate.main(RESET)

    assert _company_ids(db, workspaces["atlas-demo"]) == before


def test_a_failed_detection_keeps_the_rebuilt_data_and_says_so(
    db: Session,
    workspaces: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(populate.intelligence, "run_detection", fail)

    assert populate.main(RESET) == populate.DETECTION_FAILED
    assert len(_company_ids(db, workspaces["atlas-demo"])) == populate.COMPANY_COUNT
    assert "detection" in capsys.readouterr().out.lower()
