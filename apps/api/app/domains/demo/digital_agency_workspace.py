"""Explicit fictional digital-agency qualification workspace.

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

SLUG = "pixelwright-studio"
OWNER_EMAIL = "owner@pixelwright.example"

DOCUMENTS: list[tuple[str, str, str]] = [
    (
        "Service packages",
        "service-packages.txt",
        "Pixelwright Studio offers website rebuilds, brand identity, campaign delivery, "
        "and ongoing retainers. Packages are planning labels, not invoices.",
    ),
    (
        "Discovery process",
        "discovery-process.txt",
        "Qualified project inquiries move to discovery. Capture requested service, "
        "estimated budget, and desired launch date before drafting a proposal.",
    ),
    (
        "Project intake requirements",
        "intake-requirements.txt",
        "Do not collect website credentials, hosting passwords, or API keys in CRM fields. "
        "Existing website is a public URL or product name only.",
    ),
    (
        "Proposal procedures",
        "proposal-procedures.txt",
        "Proposal sent is an opportunity stage. Follow-up is an internal task. "
        "This workspace does not send proposals or contracts.",
    ),
    (
        "Client onboarding checklists",
        "onboarding-checklist.txt",
        "Winning an opportunity starts internal onboarding after human approval. "
        "Won does not mean the project was delivered.",
    ),
    (
        "Account management policies",
        "account-policies.txt",
        "Retainer and project engagements are distinguished by engagement_type. "
        "This is not an accounting or time-tracking system.",
    ),
    (
        "Internal delivery guidance",
        "delivery-guidance.txt",
        "Delivery work happens outside ATLAS. Keep kickoff notes and owners in tasks. "
        "External communications remain disabled.",
    ),
]


def seed_digital_agency_workspace(db: Session, *, password: str) -> OrganizationSetup:
    settings = get_settings()
    if settings.environment == "production" or settings.public_demo:
        raise RuntimeError("The digital agency fixture is refused for production and public demo.")
    organization = upsert_organization(db, name="Pixelwright Studio", slug=SLUG)
    owner = upsert_user(db, email=OWNER_EMAIL, full_name="Leo Hart", password=password)
    upsert_membership(db, user=owner, organization=organization, role=MembershipRole.admin)
    setup = db.scalar(
        select(OrganizationSetup).where(OrganizationSetup.organization_id == organization.id)
    )
    if setup is None:
        setup = OrganizationSetup(
            organization_id=organization.id,
            business_description=(
                "Fictional web and campaign studio used for industry-pack qualification."
            ),
            industry="Digital agency",
            timezone="Africa/Cairo",
            language="en",
            team_size_range="6-20",
            locale="en-US",
            default_currency="USD",
            goals=["customers_sales", "business_knowledge", "repetitive_operations"],
            completed=True,
        )
        db.add(setup)
    ensure_plans(db)
    get_subscription(db, organization.id)
    apply_pack(db, organization.id, "digital-agency", owner.id, commit=False)
    meadow = db.scalar(
        select(Company).where(
            Company.organization_id == organization.id, Company.name == "Meadow & Co"
        )
    ) or crm.create_company(
        db,
        organization.id,
        {
            "name": "Meadow & Co",
            "industry": "Consumer brand",
            "website": "https://meadow.example",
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
            "full_name": "Priya Menon",
            "email": "priya.menon@meadow.example",
            "title": "Marketing lead",
            "company_id": meadow.id,
            "origin": Origin.demo,
        },
    )
    inquiry = crm.create_inquiry(
        db,
        organization.id,
        {
            "subject": "Brand site rebuild",
            "body": "Request a website rebuild and launch campaign for Meadow & Co.",
            "company_id": meadow.id,
            "origin": Origin.demo,
        },
    )
    lead = crm.create_lead(
        db,
        organization.id,
        owner.id,
        {
            "title": "Meadow website rebuild",
            "status": LeadStatus.qualified,
            "source": "Referral",
            "company_id": meadow.id,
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
            "requested_service": "Website rebuild",
            "project_type": "Rebuild",
            "estimated_budget": 42000,
            "desired_launch_date": "2026-07-01",
            "existing_website": "https://meadow.example",
            "urgency": "Planned",
            "qualification_status": "Fit",
        },
    )
    save_field_values(
        db,
        organization.id,
        "company",
        meadow.id,
        {
            "company_size": "21-100",
            "client_category": "Prospect",
            "account_type": "Project",
        },
    )
    proposal = Opportunity(
        organization_id=organization.id,
        title="Meadow website rebuild proposal",
        value=42000,
        currency="USD",
        owner_user_id=owner.id,
        company_id=meadow.id,
        contact_id=contact.id,
        lead_id=lead.id,
        stage="proposal_sent",
    )
    retainer = Opportunity(
        organization_id=organization.id,
        title="Meadow campaign retainer",
        value=6000,
        currency="USD",
        owner_user_id=owner.id,
        company_id=meadow.id,
        stage="won",
    )
    db.add_all([proposal, retainer])
    db.flush()
    save_field_values(
        db,
        organization.id,
        "opportunity",
        proposal.id,
        {
            "engagement_type": "Project",
            "service_package": "Website rebuild",
            "scope_status": "Ready",
            "proposal_status": "Sent",
            "expected_kickoff_date": "2026-05-04",
            "client_onboarding_status": "Not started",
        },
    )
    save_field_values(
        db,
        organization.id,
        "opportunity",
        retainer.id,
        {
            "engagement_type": "Retainer",
            "service_package": "Campaign delivery",
            "proposal_status": "Sent",
            "client_onboarding_status": "In progress",
        },
    )
    due = datetime.now(UTC) - timedelta(days=4)
    db.add(
        WorkflowTask(
            organization_id=organization.id,
            opportunity_id=proposal.id,
            lead_id=lead.id,
            assignee_user_id=owner.id,
            title="Proposal follow-up: Meadow website rebuild",
            due_at=due,
            status="open",
            priority="high",
        )
    )
    db.add(
        WorkflowTask(
            organization_id=organization.id,
            opportunity_id=retainer.id,
            assignee_user_id=owner.id,
            title="Client onboarding: Meadow campaign retainer",
            due_at=datetime.now(UTC) + timedelta(days=3),
            status="open",
            priority="normal",
        )
    )
    ingest_demo_documents(db, organization.id, owner.id, DOCUMENTS)
    db.flush()
    intelligence.run_detection(db, organization.id, trigger="manual")
    db.commit()
    return setup
