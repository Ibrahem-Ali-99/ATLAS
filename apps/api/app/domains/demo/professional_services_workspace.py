"""Explicit fictional professional-services qualification workspace.

Ordinary self-service onboarding does not receive these records.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.automation.models import WorkflowTask
from app.domains.billing.service import ensure_plans, get_subscription
from app.domains.crm import service as crm
from app.domains.crm.models import Company, Lead, LeadStatus, Opportunity
from app.domains.identity.models import MembershipRole
from app.domains.identity.service import upsert_membership, upsert_organization, upsert_user
from app.domains.industry.service import apply_pack, save_field_values
from app.domains.intelligence import service as intelligence
from app.domains.knowledge.models import Chunk, Document, DocumentStatus
from app.domains.knowledge.vectors import store_chunk_embedding
from app.domains.onboarding.models import OrganizationSetup
from app.domains.provenance.origin import Origin
from app.integrations.doubles import hash_embedding

SLUG = "meridian-advisory"
OWNER_EMAIL = "owner@meridian.example"

DOCUMENTS: list[tuple[str, str, str]] = [
    (
        "Service descriptions",
        "service-descriptions.txt",
        "Meridian Advisory provides strategy advisory, operating-model design, "
        "implementation support, and interim operational reviews. Engagements start "
        "with a discovery consultation and a written proposal. Delivery project "
        "management is outside this workspace.",
    ),
    (
        "Pricing policy",
        "pricing-policy.txt",
        "Fixed-fee, time-and-materials, and retainer engagements are offered. "
        "Proposals quote one currency and never mix totals. Estimated budgets on "
        "leads are planning figures, not invoices or revenue.",
    ),
    (
        "Consultation procedure",
        "consultation-procedure.txt",
        "A discovery consultation is scheduled after a lead is marked qualified. "
        "The consultant confirms requested service, urgency, and desired start date "
        "before a proposal is drafted.",
    ),
    (
        "Proposal requirements",
        "proposal-requirements.txt",
        "A proposal includes scope, engagement type, expected start date, and "
        "internal review notes. Sending a proposal moves the opportunity to "
        "proposal_sent. Follow-up is an internal task, not an outbound message.",
    ),
    (
        "Client onboarding checklist",
        "client-onboarding.txt",
        "After an opportunity is won, create an internal onboarding task covering "
        "kickoff notes, knowledge access, and the named client owner. Do not start "
        "external communications from this checklist.",
    ),
    (
        "Frequently asked questions",
        "faq.txt",
        "Q: How soon can work start? A: Desired start date is captured on the lead. "
        "Q: What happens after a proposal? A: The opportunity stays in proposal_sent "
        "until negotiation or a won/lost close.",
    ),
    (
        "Internal operating policy",
        "internal-policy.txt",
        "Industry pack configuration cannot send email or WhatsApp. Approvals remain "
        "required for onboarding task creation. Suspended workspaces cannot apply packs.",
    ),
]


def seed_professional_services_workspace(db: Session, *, password: str) -> OrganizationSetup:
    settings = get_settings()
    if settings.environment == "production" or settings.public_demo:
        raise RuntimeError(
            "The professional services fixture is refused for production and public demo."
        )
    organization = upsert_organization(db, name="Meridian Advisory", slug=SLUG)
    owner = upsert_user(
        db,
        email=OWNER_EMAIL,
        full_name="Amina El-Sayed",
        password=password,
    )
    upsert_membership(db, user=owner, organization=organization, role=MembershipRole.admin)
    setup = db.scalar(
        select(OrganizationSetup).where(OrganizationSetup.organization_id == organization.id)
    )
    if setup is None:
        setup = OrganizationSetup(
            organization_id=organization.id,
            business_description="Fictional advisory firm used for industry-pack qualification.",
            industry="Professional services",
            timezone="Africa/Cairo",
            language="en",
            team_size_range="6-20",
            locale="en-US",
            default_currency="USD",
            goals=["customers_sales", "business_knowledge", "operational_issues"],
            completed=True,
        )
        db.add(setup)
    ensure_plans(db)
    get_subscription(db, organization.id)
    apply_pack(db, organization.id, "professional-services", owner.id, commit=False)
    northbridge = db.scalar(
        select(Company).where(
            Company.organization_id == organization.id, Company.name == "Northbridge Logistics"
        )
    ) or crm.create_company(
        db,
        organization.id,
        {
            "name": "Northbridge Logistics",
            "industry": "Logistics",
            "website": "https://northbridge.example",
            "origin": Origin.demo,
        },
    )
    cedar = db.scalar(
        select(Company).where(
            Company.organization_id == organization.id, Company.name == "Cedar Health Group"
        )
    ) or crm.create_company(
        db,
        organization.id,
        {
            "name": "Cedar Health Group",
            "industry": "Healthcare operations",
            "website": "https://cedar-health.example",
            "origin": Origin.demo,
        },
    )
    if db.scalar(select(Lead.id).where(Lead.organization_id == organization.id)) is not None:
        _knowledge(db, organization.id, owner.id)
        db.commit()
        return setup
    contact = crm.create_contact(
        db,
        organization.id,
        {
            "full_name": "Jordan Hale",
            "email": "jordan.hale@northbridge.example",
            "title": "Operations director",
            "company_id": northbridge.id,
            "origin": Origin.demo,
        },
    )
    inquiry = crm.create_inquiry(
        db,
        organization.id,
        {
            "subject": "Operating model consultation",
            "body": "Request a discovery consultation for warehouse operating-model redesign.",
            "company_id": northbridge.id,
            "origin": Origin.demo,
        },
    )
    lead = crm.create_lead(
        db,
        organization.id,
        owner.id,
        {
            "title": "Northbridge operating model",
            "status": LeadStatus.qualified,
            "source": "Website inquiry",
            "company_id": northbridge.id,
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
            "requested_service": "Operating model",
            "estimated_budget": 48000,
            "desired_start_date": "2026-04-01",
            "urgency": "Planned",
            "qualification_status": "Fit",
        },
    )
    save_field_values(
        db,
        organization.id,
        "company",
        northbridge.id,
        {"company_size": "101-500", "client_category": "Prospect"},
    )
    save_field_values(
        db,
        organization.id,
        "company",
        cedar.id,
        {"company_size": "21-100", "client_category": "Active client"},
    )
    proposal = Opportunity(
        organization_id=organization.id,
        title="Northbridge operating-model proposal",
        value=48000,
        currency="USD",
        owner_user_id=owner.id,
        company_id=northbridge.id,
        contact_id=contact.id,
        lead_id=lead.id,
        stage="proposal_sent",
    )
    consultation = Opportunity(
        organization_id=organization.id,
        title="Cedar discovery consultation",
        value=12000,
        currency="USD",
        owner_user_id=owner.id,
        company_id=cedar.id,
        stage="discovery_consultation",
    )
    won = Opportunity(
        organization_id=organization.id,
        title="Cedar interim review",
        value=18000,
        currency="USD",
        owner_user_id=owner.id,
        company_id=cedar.id,
        stage="won",
    )
    db.add_all([proposal, consultation, won])
    db.flush()
    save_field_values(
        db,
        organization.id,
        "opportunity",
        proposal.id,
        {
            "service_category": "Operating model",
            "engagement_type": "Fixed fee",
            "proposal_status": "Sent",
            "expected_start_date": "2026-04-15",
        },
    )
    due = datetime.now(UTC) - timedelta(days=3)
    db.add(
        WorkflowTask(
            organization_id=organization.id,
            opportunity_id=proposal.id,
            lead_id=lead.id,
            assignee_user_id=owner.id,
            title="Proposal follow-up: Northbridge",
            due_at=due,
            status="open",
            priority="high",
        )
    )
    db.add(
        WorkflowTask(
            organization_id=organization.id,
            opportunity_id=won.id,
            assignee_user_id=owner.id,
            title="Client onboarding: Cedar interim review",
            due_at=datetime.now(UTC) + timedelta(days=5),
            status="open",
            priority="normal",
        )
    )
    _knowledge(db, organization.id, owner.id)
    db.flush()
    intelligence.run_detection(db, organization.id, trigger="manual")
    db.commit()
    return setup


def _knowledge(db: Session, organization_id: uuid.UUID, uploaded_by: uuid.UUID) -> None:
    settings = get_settings()
    root = Path(settings.upload_storage_dir).expanduser().resolve()
    existing = {
        row.title
        for row in db.scalars(select(Document).where(Document.organization_id == organization_id))
    }
    for title, filename, body in DOCUMENTS:
        if title in existing:
            continue
        payload = body.encode()
        document = Document(
            organization_id=organization_id,
            uploaded_by=uploaded_by,
            title=title,
            filename=filename,
            media_type="text/plain",
            byte_size=len(payload),
            storage_path="",
            status=DocumentStatus.ready,
            origin=Origin.demo,
            content_sha256=hashlib.sha256(payload).hexdigest(),
        )
        db.add(document)
        db.flush()
        path = (root / str(organization_id) / str(document.id)).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        document.storage_path = str(path)
        chunk = Chunk(
            organization_id=organization_id,
            document_id=document.id,
            chunk_index=0,
            page_number=1,
            content=body,
        )
        store_chunk_embedding(chunk, hash_embedding(body, settings.embedding_dimensions), settings)
        db.add(chunk)
