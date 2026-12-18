"""Populate the review flagship workspace with interconnected fictional business data.

The graph is built from the company outward so every relationship is consistent by
construction: a lead's contact belongs to the lead's company, an opportunity links to a
lead of the same company and reuses its contact, and conversations, inquiries and tasks
reuse the lead's company and contact. Lead status follows the stage of its opportunity.

Timestamps are assigned while rows are created so the history is chronological: a child
record never predates its parent, nothing is dated in the future, and won or lost
opportunities close in the past. Generation is deterministic apart from the reference
time (``now``), which anchors every relative offset.

Usage, from ``apps/api``::

    python -m app.scripts.populate_review_flagship                      # dry run
    python -m app.scripts.populate_review_flagship --apply \
        --target 127.0.0.1:5499/atlas_demo --workspace atlas-demo [--reset]

Writing needs the target and workspace spelled out, and is refused for production, public
demo and non-loopback databases. ``--reset`` deletes and rebuilds the CRM, inbox, task and
document rows of the ``atlas-demo`` organization only, in one transaction: a failure leaves
the previous rows. Insight detection commits on its own, so it runs after that transaction;
if it fails the rebuilt data stays and detection can be rerun from the application.
Uploaded files of replaced documents are not removed from storage.
"""

from __future__ import annotations

import argparse
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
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
from app.scripts import flagship_scenarios as scenarios
from app.scripts.schema import describe

FLAGSHIP_SLUG = "atlas-demo"
DISPLAY_NAME = "Summit Lane Group"
REFUSED, DETECTION_FAILED = 2, 5
_LOOPBACK = ("127.0.0.1", "localhost", "::1")

COMPANY_COUNT = 34
LEADS_PER_COMPANY = 2
OPPORTUNITY_COUNT = 32
INQUIRY_COUNT = 48
TASK_COUNT = 52
CONVERSATION_COUNT = 38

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
_TERMINAL = (LeadStatus.won, LeadStatus.lost)

# Company roots avoid the names of other workspaces (for example "Northwind").
_COMPANY_ROOTS = (
    "Harborline",
    "Northfield",
    "Cedar",
    "Brookview",
    "Lumen",
    "Summit",
    "Atwood",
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
_FIRST_NAMES = (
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
_LAST_NAMES = (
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
_CONTACT_TITLES = ("Operations Lead", "Procurement", "Commercial", "Finance")
_LEAD_KINDS = ("expansion", "renewal", "pilot", "onboarding", "audit")

_LEAD_NOTES = {
    LeadStatus.new: "Inbound interest recorded; no discovery call has been held yet.",
    LeadStatus.contacted: "Introductory call held; waiting for the customer's volume forecast.",
    LeadStatus.qualified: "Needs and budget confirmed; proposal timing agreed with the team.",
    LeadStatus.won: "Contract signed after the pricing review; onboarding handed to operations.",
    LeadStatus.lost: "Customer chose to pause the project; revisit at the next planning cycle.",
}
_INTERACTION_BODIES = {
    LeadStatus.new: "Logged the first enquiry for {title} and scheduled an intro call.",
    LeadStatus.contacted: "Call summary for {title}: requirements clarified, rate card requested.",
    LeadStatus.qualified: "Shared the draft scope for {title}; customer to review with finance.",
    LeadStatus.won: "Confirmed the signed agreement for {title} and booked the site survey.",
    LeadStatus.lost: "Recorded the customer's decision on {title} and the reason given.",
}
_INQUIRY_BODIES = (
    "The customer asked for a written rate card covering ambient and chilled storage.",
    "They want to know how quickly onboarding can start once the contract is signed.",
    "The team is comparing providers and asked about temperature logging evidence.",
    "A request for bonded storage availability across the next two quarters.",
    "They asked which documents are needed for import clearance on the first shipment.",
    "The customer wants a site visit before committing to a regional fulfillment pilot.",
)
_TASK_DESCRIPTIONS = (
    "Confirm the next step with the customer and record the outcome on the lead.",
    "Send the updated scope and ask for sign-off from the finance contact.",
    "Check the open inquiry for this account and reply with confirmed availability.",
    "Review pricing assumptions with the account owner before the follow-up call.",
)
_INBOUND_MESSAGES = {
    "email": (
        "Could you confirm bonded storage availability for next quarter?",
        "Please send the updated rate card for chilled pallets.",
    ),
    "webchat": (
        "We need a site visit for the bonded yard.",
        "How long does onboarding take once we sign?",
    ),
    "whatsapp": (
        "Can you share the cold-chain rate card?",
        "Is a Saturday delivery slot possible for this week?",
    ),
}

_POLICIES: tuple[tuple[str, str, str], ...] = (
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
    (
        "Service level agreement terms",
        "sla-terms.txt",
        "Standard accounts receive inbound goods confirmation within four business hours. "
        "Pick and dispatch requests received before 14:00 ship the same day. "
        "A missed dispatch window is reviewed by the account owner within one business day. "
        "Service credits are agreed in the contract and never applied automatically.",
    ),
    (
        "Pricing and quotation guidance",
        "pricing-guidance.txt",
        "Quotes are built from storage class, pallet count, handling frequency, and term. "
        "Chilled storage carries a surcharge over ambient storage. "
        "Quotes are valid for 30 days and must be confirmed in writing. "
        "Discounts above a set threshold need approval from the commercial lead.",
    ),
    (
        "Cold-chain handling procedure",
        "cold-chain-handling.txt",
        "Chilled goods are received into the temperature-controlled bays within 30 minutes. "
        "Temperature is logged at receipt, every four hours, and at dispatch. "
        "Any excursion outside the agreed range is reported to the customer the same day. "
        "A signed handling sheet is required before the first cold-chain transfer.",
    ),
    (
        "Customs and import documentation",
        "customs-documentation.txt",
        "Import shipments need a commercial invoice, packing list, and bill of lading. "
        "Bonded goods stay under customs control until the release document is received. "
        "The customer is responsible for duties unless the contract states otherwise. "
        "The operations team checks documents before the goods are put away.",
    ),
    (
        "Customer onboarding checklist",
        "onboarding-checklist.txt",
        "Onboarding starts with contract review, followed by a site survey and access setup. "
        "Each account gets a named coordinator and a shared inbound goods schedule. "
        "The first receipt is supervised by the account owner. "
        "A review call is held thirty days after the first shipment.",
    ),
    (
        "Escalation and complaint handling",
        "escalation-handling.txt",
        "Complaints are logged on the customer record and acknowledged within one business day. "
        "Issues unresolved after three business days escalate to the account owner. "
        "Serious service failures are reviewed by operations management within two days. "
        "Every resolution is summarized back to the customer in writing.",
    ),
    (
        "Returns and damaged goods process",
        "returns-process.txt",
        "Damage found at receipt is photographed and recorded before the goods are accepted. "
        "Returns require a reference from the account team and are scheduled in the next window. "
        "Damaged items are held in quarantine until the customer decides on disposal. "
        "Claims are reviewed against the handling record for that shipment.",
    ),
    (
        "Security and site access rules",
        "site-access-rules.txt",
        "Visitors must be registered in advance and escorted inside the warehouse. "
        "Customer staff collecting goods need photo identification at the gate. "
        "Access credentials are issued per person and reviewed every quarter. "
        "Cameras cover all loading bays and the bonded cage.",
    ),
    (
        "Billing and invoicing FAQ",
        "billing-faq.txt",
        "Storage is invoiced monthly in arrears, with handling charges listed separately. "
        "Standard payment terms are 30 days from the invoice date. "
        "Billing questions are answered by the account owner within two business days. "
        "Disputed items are reviewed without holding the undisputed balance.",
    ),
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


class UnsafeTarget(RuntimeError):
    """The database, workspace or current contents do not allow this write."""


# Deletion order: children first.
_REBUILT = (
    InboxMessage,
    InboxConversation,
    Interaction,
    Inquiry,
    WorkflowTask,
    Opportunity,
    Lead,
    Contact,
    Company,
    Chunk,
    Document,
)


def check_target(settings: Settings, url: str) -> None:
    if settings.environment == "production" or settings.public_demo:
        raise UnsafeTarget("refused for production and public demo configurations")
    if make_url(url).host not in _LOOPBACK:
        raise UnsafeTarget("refused: the database is not on the loopback interface")


def existing_counts(db: Session, organization_id: uuid.UUID) -> dict[str, int]:
    counts = {
        model.__tablename__: db.scalar(
            select(func.count()).select_from(model).where(model.organization_id == organization_id)
        )
        or 0
        for model in _REBUILT
    }
    return {name: count for name, count in counts.items() if count}


def _clear_flagship(db: Session, organization_id: uuid.UUID) -> None:
    """Delete inside the caller's transaction; nothing is committed here."""

    for model in _REBUILT:
        db.execute(delete(model).where(model.organization_id == organization_id))


def _company_name(index: int) -> str:
    return scenarios.company_name(index)


def _lead_status_for_stage(stage: str, position: int) -> LeadStatus:
    """A lead's status follows the stage of its opportunity."""
    if stage == "new":
        return LeadStatus.new if position % 2 == 0 else LeadStatus.contacted
    if stage in ("qualified", "proposal", "negotiation"):
        return LeadStatus.qualified
    return LeadStatus.won if stage == "won" else LeadStatus.lost


def _days(count: int | float, hours: int = 0) -> timedelta:
    return timedelta(days=count, hours=hours)


class DetectionFailed(RuntimeError):
    """The workspace was rebuilt and committed, but insight detection did not finish."""


def populate_flagship(
    db: Session, *, reset: bool = False, mark_setup_complete: bool = True
) -> dict[str, int]:
    organization = db.scalar(select(Organization).where(Organization.slug == FLAGSHIP_SLUG))
    if organization is None:
        raise RuntimeError(f"organization {FLAGSHIP_SLUG} is missing")
    present = existing_counts(db, organization.id)
    if present and not reset:
        raise UnsafeTarget(f"the workspace already holds {present}; pass --reset to replace it")
    organization.name = DISPLAY_NAME
    owner = _owner(db, organization.id)
    staff = _staff(db, organization.id, owner)
    _clear_flagship(db, organization.id)

    now = datetime.now(UTC)
    used_names: set[str] = set()

    companies: list[Company] = []
    company_contacts: list[list[Contact]] = []
    contacts: list[Contact] = []
    for index in range(COMPANY_COUNT):
        name = _company_name(index)
        slug = scenarios.company_slug(name)
        industry = scenarios.industry_for(index)
        brief = scenarios.brief_for(industry)
        created = now - _days(118 - index * 3, (index * 7) % 24)
        company = Company(
            organization_id=organization.id,
            name=name,
            industry=industry,
            website=f"https://{slug}.example",
            notes=(
                f"{name} is a {industry.lower()} account using Summit Lane for {brief['offer']}. "
                f"Operating constraint: {brief['constraint']}."
            ),
            origin=Origin.operational,
            created_at=created,
            updated_at=created + _days(1),
        )
        db.add(company)
        db.flush()
        companies.append(company)
        members: list[Contact] = []
        for contact_index in range(2):
            # Offset first/last independently, then step past any pair already used so that
            # every contact in the workspace has a distinct full name.
            first_i = (index * 3 + contact_index * 5) % len(scenarios.FIRST_NAMES)
            last_i = (index * 7 + contact_index * 11 + 3) % len(scenarios.LAST_NAMES)
            while f"{scenarios.FIRST_NAMES[first_i]} {scenarios.LAST_NAMES[last_i]}" in used_names:
                last_i = (last_i + 1) % len(scenarios.LAST_NAMES)
                if f"{scenarios.FIRST_NAMES[first_i]} {scenarios.LAST_NAMES[last_i]}" in used_names:
                    first_i = (first_i + 1) % len(scenarios.FIRST_NAMES)
            first, last = scenarios.FIRST_NAMES[first_i], scenarios.LAST_NAMES[last_i]
            used_names.add(f"{first} {last}")
            contact_created = created + _days(contact_index + 1, (contact_index + 1) * 5)
            contact = Contact(
                organization_id=organization.id,
                company_id=company.id,
                full_name=f"{first} {last}",
                email=f"{first.lower()}.{last.lower()}@{slug}.example",
                phone=scenarios.contact_phone(len(contacts)),
                title=scenarios.CONTACT_TITLES[
                    (index + contact_index) % len(scenarios.CONTACT_TITLES)
                ],
                origin=Origin.operational,
                created_at=contact_created,
                updated_at=contact_created,
            )
            db.add(contact)
            db.flush()
            members.append(contact)
            contacts.append(contact)
        company_contacts.append(members)

    # Leads: two per company. The first lead of each of the first OPPORTUNITY_COUNT
    # companies carries the opportunity, and its status follows the opportunity stage.
    leads: list[Lead] = []
    lead_company: list[Company] = []
    lead_contact: list[Contact] = []
    interactions = 0
    for index in range(COMPANY_COUNT * LEADS_PER_COMPANY):
        company_index = index // LEADS_PER_COMPANY
        company = companies[company_index]
        contact = company_contacts[company_index][
            (index % LEADS_PER_COMPANY) % len(company_contacts[company_index])
        ]
        has_opportunity = index % LEADS_PER_COMPANY == 0 and company_index < OPPORTUNITY_COUNT
        if has_opportunity:
            status = _lead_status_for_stage(_STAGES[company_index % len(_STAGES)], company_index)
        else:
            status = _LEAD_STATUSES[index % len(_LEAD_STATUSES)]
        stale = index % 11 == 0 and status not in _TERMINAL
        parent = max(company.created_at, contact.created_at)
        base = parent + _days(2 + index % 7)
        created = max(parent, min(now - _days(20), base)) if stale else min(now - _days(3), base)
        if stale:
            updated = now - _days(14)
        elif status in _TERMINAL:
            updated = max(
                created, min(now - _days(2 + index % 9), created + _days(10 + index % 30))
            )
        else:
            updated = max(created, now - _days((index % 9) + 1, 2))
        scenario = scenarios.scenario_for(index)
        values = scenarios.scenario_values(
            company=company.name, contact=contact.full_name, industry=company.industry or ""
        )
        title = scenarios.fill(scenario["lead"], **values)
        lead = Lead(
            organization_id=organization.id,
            company_id=company.id,
            contact_id=contact.id,
            owner_user_id=owner.id if index % 5 else None,
            title=title,
            status=status,
            source=_SOURCES[index % len(_SOURCES)],
            notes=scenarios.fill(scenario["lead_note"], **values),
            origin=Origin.operational,
            created_at=created,
            updated_at=updated,
        )
        db.add(lead)
        db.flush()
        leads.append(lead)
        lead_company.append(company)
        lead_contact.append(contact)
        if index % 3 == 0:
            db.add(
                Interaction(
                    organization_id=organization.id,
                    lead_id=lead.id,
                    author_user_id=owner.id if index % 2 == 0 else staff.id,
                    kind=(InteractionKind.call, InteractionKind.email, InteractionKind.note)[
                        (index // 3) % 3
                    ],
                    body=scenarios.fill(scenario["interaction"], **values),
                    origin=Origin.operational,
                    created_at=min(updated, created + _days(1 + (index // 3) % 9)),
                )
            )
            interactions += 1

    opportunities: list[Opportunity] = []
    for index in range(OPPORTUNITY_COUNT):
        company = companies[index]
        lead = leads[index * LEADS_PER_COMPANY]
        stage = _STAGES[index % len(_STAGES)]
        created = min(now - _days(1), lead.created_at + _days(1 + index % 10))
        updated = max(created, min(now - timedelta(hours=1), created + _days(2 + index % 15)))
        closed = stage in ("won", "lost")
        lead_scenario = scenarios.scenario_for(index * LEADS_PER_COMPANY)
        lead_values = scenarios.scenario_values(
            company=company.name,
            contact=lead_contact[index * LEADS_PER_COMPANY].full_name,
            industry=company.industry or "",
        )
        opportunity = Opportunity(
            organization_id=organization.id,
            title=scenarios.fill(lead_scenario["opportunity"], **lead_values),
            company_id=company.id,
            contact_id=lead.contact_id,
            lead_id=lead.id,
            owner_user_id=owner.id,
            stage=stage,
            value=round(12000 + (index * 1739) % 280000, 2),
            currency="USD" if index % 5 else "EUR",
            # Closed deals carry their close date in the past; open deals are expected ahead.
            expected_close_date=updated if closed else now + _days(12 + index * 3),
            probability=1.0
            if stage == "won"
            else 0.0
            if stage == "lost"
            else min(95, 20 + index * 2) / 100,
            loss_reason="Customer paused procurement" if stage == "lost" else None,
            created_at=created,
            updated_at=updated,
        )
        db.add(opportunity)
        db.flush()
        opportunities.append(opportunity)

    inquiries = 0
    for index in range(INQUIRY_COUNT):
        lead = leads[index]
        company = lead_company[index]
        contact = lead_contact[index]
        scenario = scenarios.scenario_for(index)
        values = scenarios.scenario_values(
            company=company.name, contact=contact.full_name, industry=company.industry or ""
        )
        db.add(
            Inquiry(
                organization_id=organization.id,
                company_id=lead.company_id,
                lead_id=lead.id,
                subject=scenarios.fill(scenario["inquiry_subject"], **values),
                body=scenarios.fill(scenario["inquiry_body"], **values),
                origin=Origin.operational,
                created_at=min(now - timedelta(hours=2), lead.created_at + _days(1 + index % 14)),
            )
        )
        inquiries += 1

    opportunity_by_lead = {item.lead_id: item for item in opportunities}
    for index in range(TASK_COUNT):
        lead = leads[index]
        company = lead_company[index]
        contact = lead_contact[index]
        scenario = scenarios.scenario_for(index)
        values = scenarios.scenario_values(
            company=company.name, contact=contact.full_name, industry=company.industry or ""
        )
        due = now + _days(-5 if index % 9 == 0 else 3 + index)
        created = min(
            due - _days(1),
            now - timedelta(hours=2),
            max(lead.created_at + _days(1), due - _days(7 + index % 14)),
        )
        linked = opportunity_by_lead.get(lead.id)
        db.add(
            WorkflowTask(
                organization_id=organization.id,
                lead_id=lead.id,
                contact_id=lead.contact_id,
                opportunity_id=linked.id if linked is not None else None,
                title=scenarios.fill(scenario["task"], **values),
                description=scenarios.fill(scenario["task_detail"], **values),
                due_at=due,
                status="open" if due >= now else "overdue",
                priority="high" if index % 7 == 0 else "normal",
                source="manual",
                assignee_user_id=owner.id if index % 3 else staff.id,
                created_at=created,
                updated_at=created + timedelta(hours=1),
            )
        )

    channels = ("email", "webchat", "whatsapp")
    conversations: list[InboxConversation] = []
    for index in range(CONVERSATION_COUNT):
        lead = leads[index]
        company = lead_company[index]
        contact = lead_contact[index]
        channel = channels[index % len(channels)]
        created = min(now - _days(1), lead.created_at + _days(2 + index % 20))
        inbound_at = created + timedelta(minutes=5)
        outbound_at = created + timedelta(hours=3)
        conversation = InboxConversation(
            organization_id=organization.id,
            contact_id=contact.id,
            lead_id=lead.id,
            subject=scenarios.fill(
                scenarios.scenario_for(index)["conversation_subject"],
                **scenarios.scenario_values(
                    company=company.name,
                    contact=contact.full_name,
                    industry=company.industry or "",
                ),
            ),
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
            created_at=created,
            updated_at=outbound_at,
        )
        db.add(conversation)
        db.flush()
        conversations.append(conversation)
        provider = f"review-inbox-{index}"
        scenario = scenarios.scenario_for(index)
        values = scenarios.scenario_values(
            company=company.name, contact=contact.full_name, industry=company.industry or ""
        )
        db.add(
            InboxMessage(
                organization_id=organization.id,
                conversation_id=conversation.id,
                sender=contact.email,
                recipient="inbox@summitlane.example",
                body=scenarios.fill(scenario["inbound"], **values),
                direction="inbound",
                channel=channel,
                delivery_status="received",
                provider_message_id=f"{provider}-in",
                created_at=inbound_at,
            )
        )
        db.add(
            InboxMessage(
                organization_id=organization.id,
                conversation_id=conversation.id,
                sender=staff.email if conversation.assigned_to == staff.id else owner.email,
                recipient=contact.email,
                body=scenarios.fill(scenario["reply"], **values),
                direction="outbound",
                channel=channel,
                delivery_status="accepted",
                provider_message_id=f"{provider}-out",
                created_at=outbound_at,
            )
        )
        if index % 3 == 0:
            follow_at = outbound_at + timedelta(hours=5)
            conversation.updated_at = follow_at
            db.add(
                InboxMessage(
                    organization_id=organization.id,
                    conversation_id=conversation.id,
                    sender=contact.email,
                    recipient="inbox@summitlane.example",
                    body=scenarios.fill(scenario["follow_up"], **values),
                    direction="inbound",
                    channel=channel,
                    delivery_status="received",
                    provider_message_id=f"{provider}-follow",
                    created_at=follow_at,
                )
            )

    # Backdated when inserted: a later update would be restamped by the table trigger.
    stamps = {
        title: now - _days(95 - position * 4)
        for position, title in enumerate(sorted(title for title, _, _ in _POLICIES))
    }
    ingest_demo_documents(
        db,
        organization.id,
        owner.id,
        list(_POLICIES),
        origin=Origin.operational,
        created_at=stamps,
    )
    documents = list(
        db.scalars(select(Document).where(Document.organization_id == organization.id))
    )

    if mark_setup_complete:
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
    db.commit()
    try:
        intelligence.run_detection(db, organization.id, trigger="manual")
        db.commit()
    except Exception as exc:
        db.rollback()
        raise DetectionFailed(type(exc).__name__) from exc
    return {
        "companies": len(companies),
        "contacts": len(contacts),
        "leads": len(leads),
        "opportunities": len(opportunities),
        "inquiries": inquiries,
        "interactions": interactions,
        "tasks": TASK_COUNT,
        "inbox_conversations": len(conversations),
        "documents": len(documents),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild the fictional flagship workspace.")
    parser.add_argument("--apply", action="store_true", help="Write; without it, only report")
    parser.add_argument("--target", help="host:port/database, exactly as the dry run prints it")
    parser.add_argument("--workspace", help=f"Organization slug; only {FLAGSHIP_SLUG}")
    parser.add_argument("--reset", action="store_true", help="Replace the existing rows")
    args = parser.parse_args(argv)

    settings = get_settings()
    target = describe(settings.database_url)
    db = SessionLocal()
    try:
        check_target(settings, settings.database_url)
        organization = db.scalar(select(Organization).where(Organization.slug == FLAGSHIP_SLUG))
        if organization is None:
            raise UnsafeTarget(f"organization {FLAGSHIP_SLUG} is missing; run the seed first")
        present = existing_counts(db, organization.id)
        print(f"Target {target}, workspace {FLAGSHIP_SLUG}, rows to be replaced: {present or 0}")
        if not args.apply:
            print(
                f"Dry run, nothing written. To write: --apply --target {target} "
                f"--workspace {FLAGSHIP_SLUG}" + (" --reset" if present else "")
            )
            return 0
        if args.target != target or args.workspace != FLAGSHIP_SLUG:
            raise UnsafeTarget(f"--target and --workspace must name {target} and {FLAGSHIP_SLUG}")
        counts = populate_flagship(db, reset=args.reset)
        print({**counts, "organization": DISPLAY_NAME, "slug": FLAGSHIP_SLUG})
    except UnsafeTarget as exc:
        print(f"Nothing written: {exc}")
        return REFUSED
    except DetectionFailed as exc:
        print(f"Workspace rebuilt, but insight detection failed ({exc}). Run detection again.")
        return DETECTION_FAILED
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
