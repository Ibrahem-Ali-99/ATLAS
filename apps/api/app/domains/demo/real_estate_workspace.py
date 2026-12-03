"""Explicit fictional real-estate qualification workspace.

Ordinary self-service onboarding does not receive these records.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.automation.models import WorkflowTask
from app.domains.billing.service import ensure_plans, get_subscription
from app.domains.crm import service as crm
from app.domains.crm.models import Company, Lead, LeadStatus, Opportunity
from app.domains.demo.knowledge_seed import ingest_demo_documents
from app.domains.identity.models import MembershipRole
from app.domains.identity.service import upsert_membership, upsert_organization, upsert_user
from app.domains.industry.service import apply_pack, save_field_values
from app.domains.intelligence import service as intelligence
from app.domains.onboarding.models import OrganizationSetup
from app.domains.provenance.origin import Origin

SLUG = "oakline-realty"
OWNER_EMAIL = "owner@oakline.example"

DOCUMENTS: list[tuple[str, str, str]] = [
    (
        "Property inquiry procedures",
        "inquiry-procedures.txt",
        "Oakline Property Advisors records buyer, renter, and seller inquiries. "
        "Capture inquiry type, preferred location, and budget bounds before qualifying. "
        "This document is fictional internal guidance, not legal advice.",
    ),
    (
        "Viewing coordination procedures",
        "viewing-procedures.txt",
        "A viewing request creates an internal coordination task. The task is not a "
        "confirmed ATLAS appointment and is not a live calendar booking. Confirm "
        "availability outside this workspace before treating a viewing as scheduled.",
    ),
    (
        "Agency service policies",
        "agency-policies.txt",
        "Oakline advises on residential and commercial search. Property references are "
        "labels, not an inventory. The workspace does not transfer ownership or collect "
        "escrow funds.",
    ),
    (
        "Buyer qualification guidance",
        "qualification-guidance.txt",
        "Mark a lead qualified when budget bounds, preferred location, and inquiry type "
        "are recorded. Qualification is an internal status, not a mortgage approval.",
    ),
    (
        "Frequently asked questions",
        "faq.txt",
        "Q: Does a requested viewing date mean the viewing is booked? A: No. "
        "Q: Is pipeline value revenue? A: No. It is open opportunity value.",
    ),
    (
        "Internal follow-up procedures",
        "follow-up.txt",
        "Overdue offer follow-up is an internal task. Do not send email or WhatsApp from "
        "this checklist. Approvals remain required for consequential mutations.",
    ),
]


def seed_real_estate_workspace(db: Session, *, password: str) -> OrganizationSetup:
    settings = get_settings()
    if settings.environment == "production" or settings.public_demo:
        raise RuntimeError("The real estate fixture is refused for production and public demo.")
    organization = upsert_organization(db, name="Oakline Property Advisors", slug=SLUG)
    owner = upsert_user(db, email=OWNER_EMAIL, full_name="Nadia Farouk", password=password)
    upsert_membership(db, user=owner, organization=organization, role=MembershipRole.admin)
    setup = db.scalar(
        select(OrganizationSetup).where(OrganizationSetup.organization_id == organization.id)
    )
    if setup is None:
        setup = OrganizationSetup(
            organization_id=organization.id,
            business_description=(
                "Fictional property advisory used for industry-pack qualification."
            ),
            industry="Real estate",
            timezone="Africa/Cairo",
            language="en",
            team_size_range="6-20",
            locale="en-US",
            default_currency="EGP",
            goals=["customers_sales", "repetitive_operations", "operational_issues"],
            completed=True,
        )
        db.add(setup)
    ensure_plans(db)
    get_subscription(db, organization.id)
    apply_pack(db, organization.id, "real-estate", owner.id, commit=False)
    river = db.scalar(
        select(Company).where(
            Company.organization_id == organization.id, Company.name == "Riverstone Holdings"
        )
    ) or crm.create_company(
        db,
        organization.id,
        {
            "name": "Riverstone Holdings",
            "industry": "Family office",
            "website": "https://riverstone.example",
            "origin": Origin.demo,
        },
    )
    if db.scalar(select(Lead.id).where(Lead.organization_id == organization.id)) is not None:
        ingest_demo_documents(db, organization.id, owner.id, DOCUMENTS)
        db.commit()
        return setup
    contact = crm.create_contact(
        db,
        organization.id,
        {
            "full_name": "Samira Adel",
            "email": "samira.adel@riverstone.example",
            "title": "Principal",
            "company_id": river.id,
            "origin": Origin.demo,
        },
    )
    inquiry = crm.create_inquiry(
        db,
        organization.id,
        {
            "subject": "Garden City apartment search",
            "body": "Looking to buy a three-bedroom apartment near Garden City.",
            "company_id": river.id,
            "origin": Origin.demo,
        },
    )
    lead = crm.create_lead(
        db,
        organization.id,
        owner.id,
        {
            "title": "Riverstone Garden City search",
            "status": LeadStatus.qualified,
            "source": "Website inquiry",
            "company_id": river.id,
            "contact_id": contact.id,
            "notes": str(inquiry.id),
            "origin": Origin.demo,
        },
    )
    save_field_values(
        db,
        organization.id,
        "lead",
        lead.id,
        {
            "inquiry_type": "Buy",
            "property_type": "Apartment",
            "preferred_location": "Garden City",
            "budget_min": 8_000_000,
            "budget_max": 12_000_000,
            "bedrooms": 3,
            "desired_move_in_date": "2026-06-01",
            "qualification_status": "Fit",
            "viewing_preference": "In person",
        },
    )
    viewing = Opportunity(
        organization_id=organization.id,
        title="Garden City three-bedroom viewing",
        value=10_500_000,
        currency="EGP",
        owner_user_id=owner.id,
        company_id=river.id,
        contact_id=contact.id,
        lead_id=lead.id,
        stage="viewing_scheduled",
    )
    offer = Opportunity(
        organization_id=organization.id,
        title="Garden City offer negotiation",
        value=11_200_000,
        currency="EGP",
        owner_user_id=owner.id,
        company_id=river.id,
        lead_id=lead.id,
        stage="offer_negotiation",
    )
    won = Opportunity(
        organization_id=organization.id,
        title="Zamalek rental placement",
        value=240_000,
        currency="EGP",
        owner_user_id=owner.id,
        company_id=river.id,
        stage="won",
    )
    db.add_all([viewing, offer, won])
    db.flush()
    save_field_values(
        db,
        organization.id,
        "opportunity",
        viewing.id,
        {
            "property_reference": "GC-214 (internal label, not inventory)",
            "viewing_status": "Coordinating",
            "next_viewing_date": "2026-04-12",
            "offer_status": "None",
            "transaction_category": "Sale",
        },
    )
    save_field_values(
        db,
        organization.id,
        "opportunity",
        offer.id,
        {
            "property_reference": "GC-214",
            "viewing_status": "Completed",
            "offer_status": "Awaiting response",
            "transaction_category": "Sale",
        },
    )
    due = datetime.now(UTC) - timedelta(days=2)
    db.add(
        WorkflowTask(
            organization_id=organization.id,
            opportunity_id=offer.id,
            lead_id=lead.id,
            assignee_user_id=owner.id,
            title="Offer follow-up: Garden City",
            due_at=due,
            status="open",
            priority="high",
        )
    )
    db.add(
        WorkflowTask(
            organization_id=organization.id,
            opportunity_id=viewing.id,
            lead_id=lead.id,
            assignee_user_id=owner.id,
            title="Coordinate property viewing (internal task)",
            due_at=datetime.now(UTC) + timedelta(days=2),
            status="open",
            priority="normal",
        )
    )
    ingest_demo_documents(db, organization.id, owner.id, DOCUMENTS)
    db.flush()
    intelligence.run_detection(db, organization.id, trigger="manual")
    db.commit()
    return setup
