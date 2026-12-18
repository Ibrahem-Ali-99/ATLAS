"""Fictional Summit Lane CRM and Inbox copy, keyed to company industry.

Every generated title, inquiry, conversation and staff reply is interpolated from
the same company, contact and commercial request so the records stay related.
"""

# ruff: noqa: E501

from __future__ import annotations

from typing import TypedDict


class IndustryBrief(TypedDict):
    offer: str
    facility: str
    constraint: str


class ScenarioKind(TypedDict):
    lead: str
    opportunity: str
    inquiry_subject: str
    inquiry_body: str
    conversation_subject: str
    inbound: str
    reply: str
    follow_up: str
    interaction: str
    task: str
    task_detail: str
    lead_note: str


INDUSTRIES: tuple[str, ...] = (
    "Logistics",
    "Food manufacturing",
    "Retail",
    "Professional services",
    "Industrial supply",
    "Healthcare distribution",
    "Cold chain",
    "Import/export",
)

INDUSTRY_BRIEFS: dict[str, IndustryBrief] = {
    "Logistics": {
        "offer": "regional pallet distribution",
        "facility": "ambient outbound bays",
        "constraint": "same-day dispatch before 14:00",
    },
    "Food manufacturing": {
        "offer": "chilled ingredient storage",
        "facility": "temperature-logged chilled bays",
        "constraint": "a signed cold-chain handling sheet",
    },
    "Retail": {
        "offer": "peak-season overflow storage",
        "facility": "high-bay ambient storage",
        "constraint": "weekend inbound windows",
    },
    "Professional services": {
        "offer": "secure document archive storage",
        "facility": "caged archive rooms",
        "constraint": "named-person access credentials",
    },
    "Industrial supply": {
        "offer": "bonded spare-parts storage",
        "facility": "the bonded cage",
        "constraint": "customs release before put-away",
    },
    "Healthcare distribution": {
        "offer": "temperature-logged medical supply storage",
        "facility": "the monitored chilled rooms",
        "constraint": "excursion reporting on the same day",
    },
    "Cold chain": {
        "offer": "chilled and frozen lane handling",
        "facility": "the cold-chain transfer dock",
        "constraint": "temperature logs at receipt and dispatch",
    },
    "Import/export": {
        "offer": "bonded import holding",
        "facility": "the bonded inbound cage",
        "constraint": "commercial invoice, packing list and bill of lading",
    },
}

COMPANY_ROOTS: tuple[str, ...] = (
    "Harborline",
    "Northfield",
    "Cedar",
    "Brookview",
    "Lumen",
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

COMPANY_SUFFIXES: tuple[str, ...] = (
    "Holdings",
    "Group",
    "Partners",
    "Logistics",
    "Supply",
    "Services",
    "Co.",
    "Industries",
)

FIRST_NAMES: tuple[str, ...] = (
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
    "Owen",
    "Leila",
    "Felix",
    "Amara",
    "Julian",
    "Noor",
    "Mateo",
    "Sienna",
    "Ravi",
    "Helena",
    "Callum",
    "Yara",
    "Adrian",
    "Farah",
    "Nico",
    "Tara",
    "Simon",
    "Anika",
    "Hugo",
    "Lina",
    "Peter",
    "Dina",
    "Victor",
    "Maya",
    "Ian",
    "Rosa",
    "Kenji",
    "Eva",
)

LAST_NAMES: tuple[str, ...] = (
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
    "Walsh",
    "Khan",
    "Bennett",
    "Silva",
    "Novak",
    "Rahman",
    "Costa",
    "Meyer",
    "Singh",
    "Larsen",
    "Dubois",
    "Nasser",
    "Holm",
    "Ferreira",
    "Grant",
    "Ito",
    "Keller",
    "Moreau",
    "Shah",
    "Dalton",
    "Vega",
    "Brennan",
    "Kaur",
    "Owens",
    "Lind",
    "Baptiste",
    "Crowe",
    "Haddad",
)

CONTACT_TITLES: tuple[str, ...] = (
    "Operations Lead",
    "Procurement Manager",
    "Commercial Director",
    "Finance Controller",
    "Warehouse Manager",
    "Supply Chain Lead",
)

SCENARIOS: tuple[ScenarioKind, ...] = (
    {
        "lead": "{root} {offer} quotation",
        "opportunity": "{root} written quotation for {offer}",
        "inquiry_subject": "{root}: quotation request for {offer}",
        "inquiry_body": "{contact} asked {company} to receive a written quotation for {offer}, including handling rates for {facility}.",
        "conversation_subject": "{root} quotation for {offer}",
        "inbound": "Please send a written quotation for {offer} at {company}. We need pallet counts, handling rates and the conditions for {facility} in one sheet.",
        "reply": "I can prepare that quotation for {company}. It will cover {offer}, handling on {facility}, and the 30-day validity period.",
        "follow_up": "Thank you. Please also confirm whether overflow capacity is available if {facility} fills during the quarter.",
        "interaction": "Call with {contact} at {company}: confirmed the volume range for {offer} and agreed to issue a written quotation.",
        "task": "Issue the {company} quotation for {offer}",
        "task_detail": "Prepare the written quotation, including {constraint}, and send it to {contact}.",
        "lead_note": "{contact} requested pricing for {offer}. Budget is not confirmed until the written quotation is reviewed.",
    },
    {
        "lead": "{root} rate negotiation",
        "opportunity": "{root} handling-rate negotiation",
        "inquiry_subject": "{root}: Negotiation on handling rates for {offer}",
        "inquiry_body": "{company} asked to reopen handling rates for {offer} before they commit to a quarterly volume.",
        "conversation_subject": "{root} handling-rate negotiation",
        "inbound": "The proposed handling rate for {offer} is above our current contract. Can {company} review a lower rate if we guarantee weekly volume?",
        "reply": "I can take a revised handling rate for {company} to the commercial lead. Please confirm the weekly volume you can guarantee for {offer}.",
        "follow_up": "We can commit to the weekly volume if the revised rate still includes {constraint}.",
        "interaction": "Negotiation call with {contact}: {company} asked for a lower handling rate in exchange for a weekly volume commitment.",
        "task": "Review revised handling rates for {company}",
        "task_detail": "Compare the requested rate against the current card for {offer} and record the commercial decision.",
        "lead_note": "{company} is negotiating handling rates. Volume depends on a written counter-offer.",
    },
    {
        "lead": "{root} onboarding plan",
        "opportunity": "{root} first-receipt onboarding",
        "inquiry_subject": "{root}: Onboarding timeline for {offer}",
        "inquiry_body": "{contact} asked how quickly {company} can start {offer} after contract review, including the site survey.",
        "conversation_subject": "{root} onboarding for {offer}",
        "inbound": "If we sign this week, how long does onboarding take for {offer}? We need the first receipt on {facility} supervised.",
        "reply": "Standard onboarding for {company} is 10 to 15 business days after contract review. That includes the site survey, access setup and a supervised first receipt.",
        "follow_up": "Please send the onboarding checklist and the documents required for {constraint}.",
        "interaction": "Onboarding call with {contact}: walked through contract review, site survey and the first supervised receipt for {company}.",
        "task": "Send the {company} onboarding checklist",
        "task_detail": "Share the checklist covering contract review, site survey, access credentials and the first receipt.",
        "lead_note": "{contact} wants a dated onboarding plan before {company} signs.",
    },
    {
        "lead": "{root} site-visit request",
        "opportunity": "{root} facility visit",
        "inquiry_subject": "{root}: Site visit before {offer} commitment",
        "inquiry_body": "{company} asked to inspect {facility} before committing to {offer}.",
        "conversation_subject": "{root} site visit for {offer}",
        "inbound": "We would like a site visit for {facility} before we commit to {offer}. Two people from {company} would attend.",
        "reply": "A site visit can be booked for {company}. Visitors must be registered in advance and escorted inside the warehouse.",
        "follow_up": "Thursday morning works for us. Please confirm the gate process and who will host the visit.",
        "interaction": "Site-visit request from {contact}: {company} wants to inspect {facility} before deciding on {offer}.",
        "task": "Book the {company} site visit",
        "task_detail": "Register both visitors, confirm the escort, and send the gate instructions to {contact}.",
        "lead_note": "{company} will not commit to {offer} until the site visit is complete.",
    },
    {
        "lead": "{root} capacity hold",
        "opportunity": "{root} quarterly capacity hold",
        "inquiry_subject": "{root}: Capacity hold for {offer}",
        "inquiry_body": "{contact} asked whether {company} can hold capacity for {offer} across the next two quarters.",
        "conversation_subject": "{root} capacity hold for {offer}",
        "inbound": "Can you hold capacity for {offer} through the next two quarters? {company} needs a written hold, not a verbal indication.",
        "reply": "I can check a written capacity hold for {company}. Availability on {facility} depends on the pallet count and the start date.",
        "follow_up": "Please hold space for the higher pallet count. We can confirm the start date after finance reviews the quotation.",
        "interaction": "Capacity discussion with {contact}: {company} asked for a written hold covering {offer} for two quarters.",
        "task": "Confirm capacity hold options for {company}",
        "task_detail": "Check {facility} availability and reply with the pallet counts that can be held.",
        "lead_note": "{contact} needs a written capacity hold before {company} will reserve budget.",
    },
    {
        "lead": "{root} documentation check",
        "opportunity": "{root} inbound documentation pack",
        "inquiry_subject": "{root}: Documents required for {offer}",
        "inquiry_body": "{company} asked which documents are required before the first inbound for {offer}.",
        "conversation_subject": "{root} inbound documents for {offer}",
        "inbound": "Which documents does {company} need to send before the first inbound for {offer}? We want to avoid a delay at put-away.",
        "reply": "For {company}, the first inbound needs {constraint}. Operations checks the pack before goods are put away on {facility}.",
        "follow_up": "We can send the pack on Monday. Please confirm the mailbox that should receive the copies.",
        "interaction": "Document review with {contact}: listed the inbound pack required before {company} can start {offer}.",
        "task": "Confirm the inbound document pack for {company}",
        "task_detail": "Send {contact} the required documents and the mailbox for the first inbound.",
        "lead_note": "{company} is waiting on the document list before scheduling the first inbound.",
    },
    {
        "lead": "{root} service follow-up",
        "opportunity": "{root} service recovery plan",
        "inquiry_subject": "{root}: Follow-up on a delayed dispatch for {offer}",
        "inquiry_body": "{contact} asked {company} to explain a missed dispatch window and confirm the recovery step.",
        "conversation_subject": "{root} dispatch follow-up",
        "inbound": "Yesterday's dispatch for {offer} missed the agreed window. Please confirm what happened and when the remaining pallets will leave {facility}.",
        "reply": "I am checking the dispatch record for {company} now. I will confirm the cause and the revised collection time for the remaining pallets.",
        "follow_up": "Please send the revised collection time in writing so our warehouse team can staff the dock.",
        "interaction": "Service follow-up with {contact}: reviewed the missed dispatch window for {company} and agreed a written recovery time.",
        "task": "Confirm the recovery dispatch for {company}",
        "task_detail": "Check the dispatch record, agree a revised collection time, and write back to {contact}.",
        "lead_note": "{company} asked for a written recovery after a missed dispatch window.",
    },
    {
        "lead": "{root} temperature-log request",
        "opportunity": "{root} monitoring evidence pack",
        "inquiry_subject": "{root}: Temperature logging evidence for {offer}",
        "inquiry_body": "{company} asked for temperature logging evidence covering {offer} on {facility}.",
        "conversation_subject": "{root} temperature logs for {offer}",
        "inbound": "Please share the temperature logging method used for {offer}. {company} needs evidence that {facility} is checked at receipt and dispatch.",
        "reply": "For {company}, temperature is logged at receipt, every four hours, and at dispatch. I can send a sample log layout for {facility}.",
        "follow_up": "A sample layout is enough for now. If we proceed, we will need the logs with each shipment.",
        "interaction": "Requirements call with {contact}: explained the temperature logging points used for {offer} at {company}.",
        "task": "Send the sample temperature log to {company}",
        "task_detail": "Share the sample log layout and the excursion reporting step with {contact}.",
        "lead_note": "{contact} needs logging evidence before {company} can approve {offer}.",
    },
    {
        "lead": "{root} renewal discussion",
        "opportunity": "{root} annual renewal",
        "inquiry_subject": "{root}: Renewal terms for {offer}",
        "inquiry_body": "{company} asked to review renewal terms for {offer} before the current period ends.",
        "conversation_subject": "{root} renewal for {offer}",
        "inbound": "Our current arrangement for {offer} ends next quarter. Please outline the renewal terms for {company}, including any change to {constraint}.",
        "reply": "I will prepare the renewal outline for {company}. It will restate {offer}, the current handling assumptions, and any change to {constraint}.",
        "follow_up": "Please include the notice period. Finance at {company} needs that before they can approve the renewal.",
        "interaction": "Renewal call with {contact}: {company} asked for written terms covering {offer} and the notice period.",
        "task": "Draft the {company} renewal outline",
        "task_detail": "Prepare renewal terms for {offer}, including notice period and {constraint}.",
        "lead_note": "{contact} opened a renewal discussion for {company}. Pricing will be confirmed in writing.",
    },
    {
        "lead": "{root} access setup",
        "opportunity": "{root} warehouse access credentials",
        "inquiry_subject": "{root}: Access credentials for {facility}",
        "inquiry_body": "{contact} asked how named staff from {company} will receive access for collections on {facility}.",
        "conversation_subject": "{root} access credentials",
        "inbound": "Which of our staff can collect from {facility}? {company} needs named credentials rather than a shared gate code.",
        "reply": "Access credentials are issued per person for {company}. Each collector needs photo identification at the gate, and the list is reviewed every quarter.",
        "follow_up": "I will send three names and photos. Please confirm the lead time for issuing the credentials.",
        "interaction": "Access briefing with {contact}: explained named credentials and gate identification for {company} collections.",
        "task": "Issue access instructions for {company}",
        "task_detail": "Collect the named staff list from {contact} and confirm the credential lead time.",
        "lead_note": "{company} requires named access credentials before collections from {facility} can start.",
    },
    {
        "lead": "{root} billing clarification",
        "opportunity": "{root} invoice structure review",
        "inquiry_subject": "{root}: Invoice structure for {offer}",
        "inquiry_body": "{company} asked how storage and handling for {offer} will appear on the monthly invoice.",
        "conversation_subject": "{root} invoice structure for {offer}",
        "inbound": "Please explain how {offer} will be invoiced. {company} needs storage and handling listed separately, with 30-day payment terms.",
        "reply": "Storage for {company} is invoiced monthly in arrears, with handling listed separately. Standard payment terms are 30 days from the invoice date.",
        "follow_up": "That matches our process. Please confirm the invoice contact for {company} once the account is opened.",
        "interaction": "Billing call with {contact}: confirmed separate storage and handling lines and 30-day terms for {company}.",
        "task": "Confirm the invoice contact for {company}",
        "task_detail": "Ask {contact} for the finance recipient and record it on the account.",
        "lead_note": "{contact} needs the invoice structure confirmed before {company} opens the account.",
    },
    {
        "lead": "{root} damaged-goods claim",
        "opportunity": "{root} claims review",
        "inquiry_subject": "{root}: Damage recorded at receipt for {offer}",
        "inquiry_body": "{contact} reported damage found at receipt and asked {company}'s account team how the claim will be reviewed.",
        "conversation_subject": "{root} damage claim at receipt",
        "inbound": "Two cartons for {offer} arrived damaged. Please confirm how {company} should record the claim and whether the goods stay in quarantine.",
        "reply": "Damage found at receipt is photographed and recorded before the goods are accepted. The cartons stay in quarantine until {company} decides on disposal.",
        "follow_up": "Please send the claim reference. We will hold disposal until that reference is on the record.",
        "interaction": "Claims call with {contact}: recorded the damaged cartons for {company} and confirmed quarantine until disposal is decided.",
        "task": "Open the damage claim for {company}",
        "task_detail": "Record the photographs, issue the claim reference, and confirm quarantine with {contact}.",
        "lead_note": "{company} reported damage at receipt. The claim stays open until disposal is decided.",
    },
    {
        "lead": "{root} Saturday collection",
        "opportunity": "{root} weekend collection window",
        "inquiry_subject": "{root}: Saturday collection for {offer}",
        "inquiry_body": "{company} asked whether a Saturday collection is possible for {offer} this week.",
        "conversation_subject": "{root} Saturday collection request",
        "inbound": "Is a Saturday collection possible for {offer} this week? {company} cannot staff a weekday slot on {facility}.",
        "reply": "I can check a Saturday collection for {company}. Weekend slots depend on dock staffing and must be confirmed in writing.",
        "follow_up": "Saturday morning is preferred. Please confirm by Thursday so our driver can be booked.",
        "interaction": "Scheduling call with {contact}: {company} requested a Saturday collection and was asked to wait for written confirmation.",
        "task": "Check Saturday dock staffing for {company}",
        "task_detail": "Confirm whether a Saturday collection can be offered and reply to {contact} in writing.",
        "lead_note": "{contact} asked for a Saturday collection. No slot is confirmed yet.",
    },
    {
        "lead": "{root} requirements workshop",
        "opportunity": "{root} operating requirements",
        "inquiry_subject": "{root}: Operating requirements for {offer}",
        "inquiry_body": "{company} asked to walk through operating requirements for {offer}, including {constraint}.",
        "conversation_subject": "{root} operating requirements",
        "inbound": "Before we request a quotation, {company} needs to confirm operating requirements for {offer}. Can we review {constraint} on a short call?",
        "reply": "Yes. I can walk {contact} through {constraint} and the handling steps on {facility} before any quotation is issued.",
        "follow_up": "Please propose two times next week. Our operations lead will join from {company}.",
        "interaction": "Requirements note from {contact}: {company} asked to review {constraint} before requesting a quotation.",
        "task": "Schedule the {company} requirements call",
        "task_detail": "Offer two times next week and send the agenda covering {constraint}.",
        "lead_note": "{company} wants operating requirements confirmed before a quotation is requested.",
    },
    {
        "lead": "{root} contract review",
        "opportunity": "{root} contract markup",
        "inquiry_subject": "{root}: Contract review for {offer}",
        "inquiry_body": "{contact} sent contract comments for {offer} and asked when {company} can return a marked copy.",
        "conversation_subject": "{root} contract review for {offer}",
        "inbound": "We marked the draft agreement for {offer}. Please confirm when {company} can return comments on liability and {constraint}.",
        "reply": "I will route the marked agreement for {company} to the commercial lead. Comments on liability and {constraint} will come back in one reply.",
        "follow_up": "Please keep the commercial comments and the operating comments in the same marked copy.",
        "interaction": "Contract review with {contact}: received markup from {company} covering liability and {constraint}.",
        "task": "Return contract comments to {company}",
        "task_detail": "Collect commercial comments on the marked agreement and send one reply to {contact}.",
        "lead_note": "{company} is waiting on contract comments before the commercial review can close.",
    },
    {
        "lead": "{root} forecast update",
        "opportunity": "{root} quarterly volume forecast",
        "inquiry_subject": "{root}: Updated volume forecast for {offer}",
        "inquiry_body": "{company} asked to replace the earlier volume forecast for {offer} with a higher quarterly figure.",
        "conversation_subject": "{root} volume forecast update",
        "inbound": "Our forecast for {offer} has increased. Please update the planning figures for {company} and tell us whether {facility} can take the extra volume.",
        "reply": "I can update the planning figures for {company}. Extra volume on {facility} depends on the revised weekly pallet count.",
        "follow_up": "The revised count is 40 pallets a week. Please confirm whether that still fits the current plan.",
        "interaction": "Forecast call with {contact}: {company} raised the weekly volume for {offer} and asked operations to recheck capacity.",
        "task": "Recheck capacity for the {company} forecast",
        "task_detail": "Compare the revised weekly pallet count with {facility} and reply to {contact}.",
        "lead_note": "{contact} submitted a higher forecast. Capacity for {company} has not been reconfirmed.",
    },
)


def company_name(index: int) -> str:
    return f"{COMPANY_ROOTS[index % len(COMPANY_ROOTS)]} {COMPANY_SUFFIXES[index % len(COMPANY_SUFFIXES)]}"


def company_slug(name: str) -> str:
    return name.lower().replace(" ", "-").replace(".", "")


def industry_for(index: int) -> str:
    return INDUSTRIES[index % len(INDUSTRIES)]


def brief_for(industry: str) -> IndustryBrief:
    return INDUSTRY_BRIEFS[industry]


def scenario_for(index: int) -> ScenarioKind:
    return SCENARIOS[index % len(SCENARIOS)]


def fill(template: str, **values: str) -> str:
    # Company names such as "Falcon Co." already end with a period; do not add a second one.
    return template.format(**values).replace("Co..", "Co.")


def scenario_values(
    *,
    company: str,
    contact: str,
    industry: str,
) -> dict[str, str]:
    brief = brief_for(industry)
    return {
        "company": company,
        "root": company.split()[0],
        "contact": contact,
        "industry": industry,
        "offer": brief["offer"],
        "facility": brief["facility"],
        "constraint": brief["constraint"],
    }


def contact_phone(index: int) -> str:
    return f"+1 202-555-{100 + index:04d}"
