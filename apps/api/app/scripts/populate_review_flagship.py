"""Populate the review flagship workspace with interconnected fictional business data."""

from __future__ import annotations

import random
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.domains.automation.models import WorkflowTask
from app.domains.crm.models import (
    Company,
    Contact,
    Inquiry,
    Interaction,
    InteractionKind,
    Lead,
    LeadStatus,
    Opportunity,
)
from app.domains.demo.knowledge_seed import ingest_demo_documents
from app.domains.identity.models import Membership, MembershipRole, Organization, User
from app.domains.inbox.models import InboxConversation, InboxMessage, InboxStatus
from app.domains.intelligence import service as intelligence
from app.domains.knowledge.models import Chunk, Document
from app.domains.onboarding.models import OrganizationSetup
from app.domains.provenance.origin import Origin

FLAGSHIP_SLUG = "atlas-demo"
DISPLAY_NAME = "Summit Lane Group"

_INDUSTRIES = (
    "Logistics",
    "Food manufacturing",
    "Retail",
    "Professional services",
    "Industrial supply",
    "Healthcare distribution",
    "Cold chain",
    "Import/export",
)
_SOURCES = ("Website", "Referral", "Trade show", "Returning customer", "Partner", "Outbound")
_STAGES = ("new", "qualified", "proposal", "negotiation", "won", "lost")
_LEAD_STATUSES = (
    LeadStatus.new,
    LeadStatus.contacted,
    LeadStatus.qualified,
    LeadStatus.won,
    LeadStatus.lost,
)

_COMPANY_ROOTS = (
    "Harborline",
    "Northwind",
    "Cedar",
    "Brookview",
    "Lumen",
    "Summit",
    "Atlas",
    "Pier",
    "Beacon",
    "Ridgeway",
    "Oakline",
    "Clearwater",
    "Redwood",
    "Ironbridge",
    "Stonegate",
    "Falcon",
    "Keystone",
    "Meridian",
    "Seaboard",
    "Granite",
    "Silverline",
    "Westport",
    "Eastfield",
    "Highland",
    "Copper",
    "Tidewater",
    "Suncrest",
    "Bluefield",
    "Sterling",
    "Crestview",
    "Waypoint",
    "Northgate",
    "Southbank",
    "Valbridge",
    "Millstone",
)
_SUFFIXES = (
    "Holdings",
    "Group",
    "Partners",
    "Logistics",
    "Supply",
    "Services",
    "Co.",
    "Industries",
)


def _owner(db: Session, organization_id: uuid.UUID) -> User:
    owner = db.scalar(
        select(User)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.organization_id == organization_id,
            Membership.role == MembershipRole.admin,
        )
        .order_by(User.created_at)
    )
    if owner is None:
        raise RuntimeError("flagship organization has no admin")
    return owner


def _staff(db: Session, organization_id: uuid.UUID, owner: User) -> User:
    staff = db.scalar(
        select(User)
        .join(Membership, Membership.user_id == User.id)
        .where(
            Membership.organization_id == organization_id,
            Membership.role == MembershipRole.staff,
        )
        .order_by(User.created_at)
    )
    return staff or owner


def _clear_flagship(db: Session, organization_id: uuid.UUID) -> None:
    db.execute(delete(InboxMessage).where(InboxMessage.organization_id == organization_id))
    db.execute(
        delete(InboxConversation).where(InboxConversation.organization_id == organization_id)
    )
    db.execute(delete(Interaction).where(Interaction.organization_id == organization_id))
    db.execute(delete(Inquiry).where(Inquiry.organization_id == organization_id))
    db.execute(delete(WorkflowTask).where(WorkflowTask.organization_id == organization_id))
    db.execute(delete(Opportunity).where(Opportunity.organization_id == organization_id))
    db.execute(delete(Lead).where(Lead.organization_id == organization_id))
    db.execute(delete(Contact).where(Contact.organization_id == organization_id))
    db.execute(delete(Company).where(Company.organization_id == organization_id))
    db.execute(delete(Chunk).where(Chunk.organization_id == organization_id))
    db.execute(delete(Document).where(Document.organization_id == organization_id))
    db.commit()


def _company_name(index: int) -> str:
    root = _COMPANY_ROOTS[index % len(_COMPANY_ROOTS)]
    suffix = _SUFFIXES[index % len(_SUFFIXES)]
    return f"{root} {suffix}"


def populate_flagship(db: Session) -> dict[str, int]:
    organization = db.scalar(select(Organization).where(Organization.slug == FLAGSHIP_SLUG))
    if organization is None:
        raise RuntimeError(f"organization {FLAGSHIP_SLUG} is missing")
    organization.name = DISPLAY_NAME
    owner = _owner(db, organization.id)
    staff = _staff(db, organization.id, owner)
    _clear_flagship(db, organization.id)

    random.seed(41)
    companies: list[Company] = []
    contacts: list[Contact] = []
    for index in range(34):
        name = _company_name(index)
        slug = name.lower().replace(" ", "-").replace(".", "")
        company = Company(
            organization_id=organization.id,
            name=name,
            industry=_INDUSTRIES[index % len(_INDUSTRIES)],
            website=f"https://{slug}.example",
            notes="Fictional customer account for workspace review.",
            origin=Origin.operational,
        )
        db.add(company)
        db.flush()
        companies.append(company)
        first_names = (
            "Mina",
            "Daniel",
            "Sofia",
            "Elena",
            "Marcus",
            "Priya",
            "Jonah",
            "Clara",
            "Noah",
            "Aisha",
            "Leon",
            "Hana",
        )
        last_names = (
            "Patel",
            "Okafor",
            "Marin",
            "Cho",
            "Hughes",
            "Santos",
            "Ibrahim",
            "Frost",
            "Nguyen",
            "Berg",
            "Rossi",
            "Okada",
        )
        for contact_index in range(2 if index % 3 else 1):
            # Offset first/last independently so unrelated companies do not
            # reuse the same full-name pair across the seed.
            first = first_names[(index * 3 + contact_index * 5) % len(first_names)]
            last = last_names[(index * 7 + contact_index * 11 + 3) % len(last_names)]
            email = f"{first.lower()}.{last.lower()}{index}{contact_index}@{slug}.example"
            contact = Contact(
                organization_id=organization.id,
                company_id=company.id,
                full_name=f"{first} {last}",
                email=email,
                title=("Operations Lead", "Procurement", "Commercial", "Finance")[
                    contact_index % 4
                ],
                origin=Origin.operational,
            )
            db.add(contact)
            db.flush()
            contacts.append(contact)

    leads: list[Lead] = []
    for index in range(68):
        company = companies[index % len(companies)]
        contact = contacts[index % len(contacts)]
        status = _LEAD_STATUSES[index % len(_LEAD_STATUSES)]
        kinds = ("expansion", "renewal", "pilot", "onboarding", "audit")
        title = f"{company.name.split()[0]} {kinds[index % len(kinds)]}"
        lead = Lead(
            organization_id=organization.id,
            company_id=company.id,
            contact_id=contact.id,
            owner_user_id=owner.id if index % 5 else None,
            title=title,
            status=status,
            source=_SOURCES[index % len(_SOURCES)],
            notes="Qualified account with active follow-up where applicable.",
            origin=Origin.operational,
        )
        if index % 11 == 0:
            lead.updated_at = datetime.now(UTC) - timedelta(days=14)
        db.add(lead)
        db.flush()
        leads.append(lead)
        if index % 4 == 0:
            db.add(
                Interaction(
                    organization_id=organization.id,
                    lead_id=lead.id,
                    author_user_id=owner.id,
                    kind=InteractionKind.note,
                    body=f"Follow-up logged for {title}.",
                    origin=Origin.operational,
                )
            )

    opportunities: list[Opportunity] = []
    for index in range(32):
        company = companies[index % len(companies)]
        contact = contacts[index % len(contacts)]
        lead = leads[index % len(leads)]
        stage = _STAGES[index % len(_STAGES)]
        value = round(12000 + (index * 1739) % 280000, 2)
        opportunity = Opportunity(
            organization_id=organization.id,
            title=f"{company.name} {stage} opportunity",
            company_id=company.id,
            contact_id=contact.id,
            lead_id=lead.id,
            owner_user_id=owner.id,
            stage=stage,
            value=value,
            currency="USD" if index % 5 else "EUR",
            expected_close_date=datetime.now(UTC) + timedelta(days=12 + index * 3),
            probability=min(95, 20 + index * 2),
            loss_reason="Customer paused procurement" if stage == "lost" else None,
        )
        db.add(opportunity)
        db.flush()
        opportunities.append(opportunity)

    for index in range(48):
        lead = leads[index % len(leads)]
        company = companies[index % len(companies)]
        subject = f"Customer question: {lead.title}"
        inquiry = Inquiry(
            organization_id=organization.id,
            company_id=company.id,
            lead_id=lead.id,
            subject=subject,
            body="Customer asked for pricing, timelines, or implementation detail.",
            origin=Origin.operational,
        )
        db.add(inquiry)

    for index in range(52):
        lead = leads[index % len(leads)]
        due = datetime.now(UTC) + timedelta(days=-5 if index % 9 == 0 else 3 + index)
        db.add(
            WorkflowTask(
                organization_id=organization.id,
                lead_id=lead.id,
                title=f"Follow up: {lead.title}",
                description="Customer follow-up task for the account team.",
                due_at=due,
                status="open" if due >= datetime.now(UTC) else "overdue",
                priority="high" if index % 7 == 0 else "normal",
                source="manual",
                assignee_user_id=owner.id if index % 3 else staff.id,
            )
        )

    channels = ("email", "webchat", "whatsapp")
    conversations: list[InboxConversation] = []
    for index in range(38):
        company = companies[index % len(companies)]
        contact = contacts[index % len(contacts)]
        lead = leads[index % len(leads)]
        channel = channels[index % len(channels)]
        subject = f"{company.name}: {lead.title}"
        conversation = InboxConversation(
            organization_id=organization.id,
            contact_id=contact.id,
            lead_id=lead.id,
            subject=subject,
            channel=channel,
            status=(
                InboxStatus.open
                if index % 5
                else InboxStatus.pending
                if index % 3
                else InboxStatus.resolved
            ),
            assigned_to=owner.id if index % 2 else staff.id if index % 3 else None,
            unread_count=1 if index % 4 else 0,
        )
        db.add(conversation)
        db.flush()
        conversations.append(conversation)
        provider = f"review-inbox-{index}"
        inbound = (
            "Could you confirm bonded storage availability for next quarter?"
            if channel == "email"
            else "We need a site visit for the bonded yard."
            if channel == "webchat"
            else "Can you share the cold-chain rate card?"
        )
        db.add(
            InboxMessage(
                organization_id=organization.id,
                conversation_id=conversation.id,
                sender=contact.email,
                recipient="inbox@summitlane.example",
                body=inbound,
                direction="inbound",
                channel=channel,
                delivery_status="received",
                provider_message_id=f"{provider}-in",
            )
        )
        db.add(
            InboxMessage(
                organization_id=organization.id,
                conversation_id=conversation.id,
                sender=staff.email,
                recipient=contact.email,
                body="Thank you. A teammate will prepare a reviewed response shortly.",
                direction="outbound",
                channel=channel,
                delivery_status="accepted",
                provider_message_id=f"{provider}-out",
            )
        )

    policies = [
        (
            "Consultation response policy",
            "consultation-policy.txt",
            "This consultation policy governs customer inquiries and service commitments. "
            "Consultations are acknowledged within one business day. "
            "Pricing is confirmed in writing before any service commitment. "
            "Cold-chain transfers require a signed handling sheet.",
        ),
        (
            "Warehouse service overview",
            "warehouse-overview.txt",
            "Summit Lane Group provides ambient, chilled, and bonded storage. "
            "Cold-chain cargo uses the chilled bays with temperature logging. "
            "The onboarding checklist covers contract review, site survey, and access credentials. "
            "Standard onboarding takes 10–15 business days after contract review.",
        ),
        (
            "Follow-up standards",
            "follow-up-standards.txt",
            "Qualified leads receive a follow-up within 48 hours. "
            "Overdue tasks above seven days escalate to the account owner.",
        ),
    ]
    for extra in range(12):
        policies.append(
            (
                f"Customer playbook {extra + 1}",
                f"playbook-{extra + 1}.txt",
                f"Playbook {extra + 1} describes onboarding, escalation, and renewal rules "
                "for fictional review accounts.",
            )
        )
    ingest_demo_documents(db, organization.id, owner.id, policies)
    for document in db.scalars(select(Document).where(Document.organization_id == organization.id)):
        document.origin = Origin.operational

    setup = db.scalar(
        select(OrganizationSetup).where(OrganizationSetup.organization_id == organization.id)
    )
    if setup is None:
        setup = OrganizationSetup(organization_id=organization.id)
        db.add(setup)
    setup.timezone = "America/New_York"
    setup.industry = "General business"
    setup.business_description = "Regional logistics and customer operations."
    setup.locale = "en-US"
    setup.default_currency = "USD"
    setup.completed = True
    db.flush()
    intelligence.run_detection(db, organization.id, trigger="manual")
    db.commit()
    return {
        "companies": len(companies),
        "contacts": len(contacts),
        "leads": len(leads),
        "opportunities": len(opportunities),
        "inquiries": 48,
        "inbox_conversations": len(conversations),
        "documents": len(policies),
    }


def main() -> int:
    db = SessionLocal()
    try:
        counts = populate_flagship(db)
        print({**counts, "organization": DISPLAY_NAME, "slug": FLAGSHIP_SLUG})
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
