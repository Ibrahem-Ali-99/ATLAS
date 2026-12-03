from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.errors import AppError

PackId = Literal["general-business", "professional-services", "real-estate", "digital-agency"]
EntityType = Literal["lead", "opportunity", "company"]
FieldType = Literal["text", "long_text", "number", "date", "boolean", "select", "multi_select"]
CalculationType = Literal[
    "inquiry_count",
    "qualified_lead_count",
    "open_stage_count",
    "won_count",
    "open_pipeline_value",
    "overdue_task_count",
    "onboarding_task_count",
    "lead_opportunity_conversion",
]


class PipelineStageSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    label: str = Field(min_length=1, max_length=80)
    position: int = Field(ge=0, le=100)
    probability: float | None = Field(default=None, ge=0, le=1)


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    entity_type: EntityType
    label: str = Field(min_length=1, max_length=80)
    field_type: FieldType
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=32)
    display_order: int = Field(ge=0, le=100)
    native: bool = False
    native_path: str | None = None


class MetricSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    label: str = Field(min_length=1, max_length=80)
    calculation: str = Field(min_length=8, max_length=400)
    calculation_type: CalculationType
    stage_key: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,39}$")
    window: str = Field(min_length=2, max_length=80)
    missing_data: str = Field(min_length=4, max_length=200)

    @model_validator(mode="after")
    def stage_metrics_require_a_stage(self) -> Self:
        if self.calculation_type == "open_stage_count" and not self.stage_key:
            raise ValueError("open_stage_count metrics require stage_key")
        return self


class IndustryPack(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: PackId
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+$")
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=8, max_length=500)
    supported_industry: str = Field(min_length=2, max_length=80)
    recommended_goals: list[str]
    pipeline: list[PipelineStageSpec]
    fields: list[FieldSpec]
    automation_templates: list[str]
    detector_settings: dict[str, int | float]
    dashboard_metrics: list[MetricSpec]
    knowledge_guidance: list[str]
    onboarding_checklist: list[str]
    terminology: dict[str, str]
    required_capabilities: list[str]
    limitations: list[str]
    compatibility: list[str]


GENERAL_BUSINESS = IndustryPack(
    id="general-business",
    version="1.0",
    name="General Business",
    description="Default ATLAS workspace configuration for mixed commercial operations.",
    supported_industry="General business",
    recommended_goals=["customers_sales", "business_knowledge", "business_performance"],
    pipeline=[
        PipelineStageSpec(key="new", label="New", position=0, probability=0.1),
        PipelineStageSpec(key="contacted", label="Contacted", position=1, probability=0.25),
        PipelineStageSpec(key="qualified", label="Qualified", position=2, probability=0.5),
        PipelineStageSpec(key="unqualified", label="Unqualified", position=3, probability=0.0),
        PipelineStageSpec(key="won", label="Won", position=4, probability=1.0),
        PipelineStageSpec(key="lost", label="Lost", position=5, probability=0.0),
    ],
    fields=[],
    automation_templates=["inquiry-review", "lead-approval", "scheduled-pipeline-review"],
    detector_settings={},
    dashboard_metrics=[
        MetricSpec(
            key="open_inquiries",
            label="Open inquiries",
            calculation="Count of inquiry rows for the organization.",
            calculation_type="inquiry_count",
            window="All recorded inquiries",
            missing_data="Zero when no inquiries exist.",
        ),
        MetricSpec(
            key="qualified_leads",
            label="Qualified leads",
            calculation="Count of non-archived leads with status qualified.",
            calculation_type="qualified_lead_count",
            window="Current lead status, not a date window.",
            missing_data="Zero when no qualified leads exist.",
        ),
    ],
    knowledge_guidance=[
        "Company overview and service list",
        "Frequently asked questions",
        "Internal operating notes",
    ],
    onboarding_checklist=[
        "Confirm company profile",
        "Invite the first teammate when seats allow",
        "Upload a short knowledge document",
    ],
    terminology={"lead": "Lead", "opportunity": "Opportunity", "inquiry": "Inquiry"},
    required_capabilities=["crm", "knowledge", "assistant"],
    limitations=["Does not add industry-specific custom fields."],
    compatibility=[
        "Existing ATLAS Stage 3 workspaces remain on this default until an admin "
        "applies another pack."
    ],
)

PROFESSIONAL_SERVICES = IndustryPack(
    id="professional-services",
    version="1.0",
    name="Professional Services",
    description=(
        "Configuration for advisory and consulting firms covering inquiry intake, "
        "qualification, discovery, proposal, engagement, and internal onboarding."
    ),
    supported_industry="Professional services",
    recommended_goals=["customers_sales", "business_knowledge", "operational_issues"],
    pipeline=[
        PipelineStageSpec(key="new_inquiry", label="New inquiry", position=0, probability=0.1),
        PipelineStageSpec(key="qualified", label="Qualified", position=1, probability=0.25),
        PipelineStageSpec(
            key="discovery_consultation",
            label="Discovery consultation",
            position=2,
            probability=0.4,
        ),
        PipelineStageSpec(
            key="proposal_preparation",
            label="Proposal preparation",
            position=3,
            probability=0.55,
        ),
        PipelineStageSpec(key="proposal_sent", label="Proposal sent", position=4, probability=0.7),
        PipelineStageSpec(key="negotiation", label="Negotiation", position=5, probability=0.8),
        PipelineStageSpec(key="won", label="Won", position=6, probability=1.0),
        PipelineStageSpec(key="lost", label="Lost", position=7, probability=0.0),
    ],
    fields=[
        FieldSpec(
            key="source",
            entity_type="lead",
            label="Inquiry source",
            field_type="text",
            display_order=0,
            native=True,
            native_path="leads.source",
        ),
        FieldSpec(
            key="requested_service",
            entity_type="lead",
            label="Requested service",
            field_type="select",
            options=[
                "Strategy advisory",
                "Operating model",
                "Implementation support",
                "Interim review",
            ],
            display_order=1,
        ),
        FieldSpec(
            key="estimated_budget",
            entity_type="lead",
            label="Estimated budget",
            field_type="number",
            display_order=2,
        ),
        FieldSpec(
            key="desired_start_date",
            entity_type="lead",
            label="Desired start date",
            field_type="date",
            display_order=3,
        ),
        FieldSpec(
            key="urgency",
            entity_type="lead",
            label="Urgency",
            field_type="select",
            options=["Exploratory", "Planned", "Time-sensitive"],
            display_order=4,
        ),
        FieldSpec(
            key="qualification_status",
            entity_type="lead",
            label="Qualification status",
            field_type="select",
            options=["Unreviewed", "Fit", "Hold", "Decline"],
            display_order=5,
        ),
        FieldSpec(
            key="expected_close_date",
            entity_type="opportunity",
            label="Expected close date",
            field_type="date",
            display_order=0,
            native=True,
            native_path="opportunities.expected_close_date",
        ),
        FieldSpec(
            key="service_category",
            entity_type="opportunity",
            label="Service category",
            field_type="select",
            options=[
                "Strategy advisory",
                "Operating model",
                "Implementation support",
                "Interim review",
            ],
            display_order=1,
        ),
        FieldSpec(
            key="engagement_type",
            entity_type="opportunity",
            label="Engagement type",
            field_type="select",
            options=["Fixed fee", "Time and materials", "Retainer"],
            display_order=2,
        ),
        FieldSpec(
            key="proposal_status",
            entity_type="opportunity",
            label="Proposal status",
            field_type="select",
            options=["Not started", "In draft", "Sent", "In review"],
            display_order=3,
        ),
        FieldSpec(
            key="expected_start_date",
            entity_type="opportunity",
            label="Expected start date",
            field_type="date",
            display_order=4,
        ),
        FieldSpec(
            key="next_consultation_date",
            entity_type="opportunity",
            label="Next consultation date",
            field_type="date",
            display_order=5,
        ),
        FieldSpec(
            key="industry",
            entity_type="company",
            label="Industry",
            field_type="text",
            display_order=0,
            native=True,
            native_path="companies.industry",
        ),
        FieldSpec(
            key="company_size",
            entity_type="company",
            label="Company size",
            field_type="select",
            options=["1-20", "21-100", "101-500", "500+"],
            display_order=1,
        ),
        FieldSpec(
            key="client_category",
            entity_type="company",
            label="Client category",
            field_type="select",
            options=["Prospect", "Active client", "Former client"],
            display_order=2,
        ),
    ],
    automation_templates=[
        "inquiry-review",
        "qualified-lead-follow-up",
        "overdue-opportunity-follow-up",
        "client-onboarding-checklist",
    ],
    detector_settings={
        "inquiry_response_hours": 8,
        "stalled_opportunity_days": 7,
        "follow_up_inactivity_days": 1,
        "approval_wait_hours": 12,
    },
    dashboard_metrics=[
        MetricSpec(
            key="open_inquiries",
            label="Open inquiries",
            calculation="Count of inquiry rows.",
            calculation_type="inquiry_count",
            window="All recorded inquiries",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="qualified_leads",
            label="Qualified leads",
            calculation="Non-archived leads with status qualified.",
            calculation_type="qualified_lead_count",
            window="Current status",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="consultations_scheduled",
            label="Consultations scheduled",
            calculation="Open opportunities in discovery_consultation.",
            calculation_type="open_stage_count",
            stage_key="discovery_consultation",
            window="Current opportunity stage",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="proposals_awaiting_response",
            label="Proposals awaiting response",
            calculation="Open opportunities in proposal_sent.",
            calculation_type="open_stage_count",
            stage_key="proposal_sent",
            window="Current opportunity stage",
            missing_data="Zero when none exist. Not treated as revenue.",
        ),
        MetricSpec(
            key="open_pipeline_value",
            label="Open pipeline value",
            calculation=(
                "Sum of opportunity.value grouped by currency for stages other than won or lost."
            ),
            calculation_type="open_pipeline_value",
            window="Open opportunities",
            missing_data="Omitted currency groups when no values exist. Not labeled as revenue.",
        ),
        MetricSpec(
            key="won_opportunities",
            label="Won opportunities",
            calculation="Count of opportunities in stage won.",
            calculation_type="won_count",
            window="All recorded opportunities",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="overdue_follow_up_tasks",
            label="Overdue follow-up tasks",
            calculation="Incomplete workflow tasks with due_at in the past.",
            calculation_type="overdue_task_count",
            window="Current incomplete tasks",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="active_onboarding_tasks",
            label="Active onboarding tasks",
            calculation="Incomplete tasks whose title contains 'onboarding'.",
            calculation_type="onboarding_task_count",
            window="Current incomplete tasks",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="lead_to_opportunity_conversion",
            label="Lead to opportunity conversion",
            calculation="Leads with a linked opportunity divided by non-archived leads.",
            calculation_type="lead_opportunity_conversion",
            window="Current records",
            missing_data="Null when there are no leads.",
        ),
    ],
    knowledge_guidance=[
        "Service descriptions",
        "Pricing policies",
        "Consultation procedures",
        "Proposal requirements",
        "Client onboarding checklists",
        "Frequently asked questions",
        "Internal operational policies",
    ],
    onboarding_checklist=[
        "Review the professional services pipeline",
        "Capture requested service and qualification on new leads",
        "Instantiate recommended Automation Studio templates without activating them yet",
        "Upload service-description and onboarding knowledge",
        "Run Intelligence Center after overdue follow-up records exist",
    ],
    terminology={
        "lead": "Consultation inquiry",
        "opportunity": "Engagement",
        "inquiry": "New request",
    },
    required_capabilities=[
        "crm",
        "knowledge",
        "assistant",
        "automation_studio",
        "intelligence_center",
    ],
    limitations=[
        "Does not manage delivery projects, timesheets, or billing collections.",
        "Won and lost remain the closed opportunity semantics.",
        "Recommended automations stay inactive until an administrator instantiates "
        "and activates them.",
    ],
    compatibility=[
        "Applies additively to a new workspace.",
        "Existing customized pipelines are not replaced without an explicit conflict response.",
    ],
)

_AGENCY_SERVICES = [
    "Website rebuild",
    "Brand and identity",
    "Campaign delivery",
    "Ongoing retainer",
]

REAL_ESTATE = IndustryPack(
    id="real-estate",
    version="1.0",
    name="Real Estate",
    description=(
        "Configuration for a property advisory or brokerage covering inquiry intake, "
        "buyer or tenant qualification, viewing coordination, and offer follow-up."
    ),
    supported_industry="Real estate agency",
    recommended_goals=["customers_sales", "repetitive_operations", "operational_issues"],
    pipeline=[
        PipelineStageSpec(key="new_inquiry", label="New inquiry", position=0, probability=0.1),
        PipelineStageSpec(
            key="qualified_buyer", label="Qualified buyer or tenant", position=1, probability=0.25
        ),
        PipelineStageSpec(
            key="property_matching", label="Property matching", position=2, probability=0.4
        ),
        PipelineStageSpec(
            key="viewing_scheduled", label="Viewing scheduled", position=3, probability=0.55
        ),
        PipelineStageSpec(
            key="viewing_completed", label="Viewing completed", position=4, probability=0.65
        ),
        PipelineStageSpec(
            key="offer_negotiation", label="Offer or negotiation", position=5, probability=0.8
        ),
        PipelineStageSpec(key="won", label="Won", position=6, probability=1.0),
        PipelineStageSpec(key="lost", label="Lost", position=7, probability=0.0),
    ],
    fields=[
        FieldSpec(
            key="source",
            entity_type="lead",
            label="Inquiry source",
            field_type="text",
            display_order=0,
            native=True,
            native_path="leads.source",
        ),
        FieldSpec(
            key="inquiry_type",
            entity_type="lead",
            label="Inquiry type",
            field_type="select",
            options=["Buy", "Rent", "Sell", "Other"],
            display_order=1,
        ),
        FieldSpec(
            key="property_type",
            entity_type="lead",
            label="Property type",
            field_type="select",
            options=["Apartment", "House", "Commercial", "Land"],
            display_order=2,
        ),
        FieldSpec(
            key="preferred_location",
            entity_type="lead",
            label="Preferred location",
            field_type="text",
            display_order=3,
        ),
        FieldSpec(
            key="budget_min",
            entity_type="lead",
            label="Budget lower bound",
            field_type="number",
            display_order=4,
        ),
        FieldSpec(
            key="budget_max",
            entity_type="lead",
            label="Budget upper bound",
            field_type="number",
            display_order=5,
        ),
        FieldSpec(
            key="bedrooms",
            entity_type="lead",
            label="Preferred bedrooms",
            field_type="number",
            display_order=6,
        ),
        FieldSpec(
            key="desired_move_in_date",
            entity_type="lead",
            label="Desired move-in or purchase date",
            field_type="date",
            display_order=7,
        ),
        FieldSpec(
            key="qualification_status",
            entity_type="lead",
            label="Qualification status",
            field_type="select",
            options=["Unreviewed", "Fit", "Hold", "Decline"],
            display_order=8,
        ),
        FieldSpec(
            key="viewing_preference",
            entity_type="lead",
            label="Viewing preference",
            field_type="select",
            options=["In person", "Video", "Either"],
            display_order=9,
        ),
        FieldSpec(
            key="expected_close_date",
            entity_type="opportunity",
            label="Expected close date",
            field_type="date",
            display_order=0,
            native=True,
            native_path="opportunities.expected_close_date",
        ),
        FieldSpec(
            key="property_reference",
            entity_type="opportunity",
            label="Property reference",
            field_type="text",
            display_order=1,
        ),
        FieldSpec(
            key="viewing_status",
            entity_type="opportunity",
            label="Viewing status",
            field_type="select",
            options=["Requested", "Coordinating", "Completed", "Not required"],
            display_order=2,
        ),
        FieldSpec(
            key="next_viewing_date",
            entity_type="opportunity",
            label="Next viewing date",
            field_type="date",
            display_order=3,
        ),
        FieldSpec(
            key="offer_status",
            entity_type="opportunity",
            label="Offer status",
            field_type="select",
            options=["None", "Preparing", "Submitted", "Awaiting response"],
            display_order=4,
        ),
        FieldSpec(
            key="transaction_category",
            entity_type="opportunity",
            label="Transaction category",
            field_type="select",
            options=["Sale", "Rental"],
            display_order=5,
        ),
    ],
    automation_templates=[
        "inquiry-review",
        "qualified-lead-follow-up",
        "viewing-coordination-task",
        "overdue-opportunity-follow-up",
    ],
    detector_settings={
        "inquiry_response_hours": 4,
        "stalled_opportunity_days": 5,
        "follow_up_inactivity_days": 1,
        "approval_wait_hours": 12,
    },
    dashboard_metrics=[
        MetricSpec(
            key="open_inquiries",
            label="Open property inquiries",
            calculation="Count of inquiry rows.",
            calculation_type="inquiry_count",
            window="All recorded inquiries",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="qualified_leads",
            label="Qualified leads",
            calculation="Non-archived leads with status qualified.",
            calculation_type="qualified_lead_count",
            window="Current status",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="viewings_awaiting",
            label="Opportunities awaiting viewing",
            calculation="Open opportunities in viewing_scheduled.",
            calculation_type="open_stage_count",
            stage_key="viewing_scheduled",
            window="Current opportunity stage",
            missing_data="Zero when none exist. Not a confirmed calendar booking.",
        ),
        MetricSpec(
            key="offers_awaiting_response",
            label="Offers awaiting response",
            calculation="Open opportunities in offer_negotiation.",
            calculation_type="open_stage_count",
            stage_key="offer_negotiation",
            window="Current opportunity stage",
            missing_data="Zero when none exist. Not transaction revenue.",
        ),
        MetricSpec(
            key="open_pipeline_value",
            label="Open pipeline value",
            calculation="Sum of opportunity.value by currency excluding won and lost.",
            calculation_type="open_pipeline_value",
            window="Open opportunities",
            missing_data="Omitted when no values exist. Not labeled as revenue.",
        ),
        MetricSpec(
            key="won_opportunities",
            label="Won opportunities",
            calculation="Count of opportunities in stage won.",
            calculation_type="won_count",
            window="All recorded opportunities",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="overdue_follow_up_tasks",
            label="Overdue follow-up tasks",
            calculation="Incomplete workflow tasks with due_at in the past.",
            calculation_type="overdue_task_count",
            window="Current incomplete tasks",
            missing_data="Zero when none exist.",
        ),
    ],
    knowledge_guidance=[
        "Property inquiry procedures",
        "Viewing coordination procedures",
        "Agency service policies",
        "Buyer qualification guidance",
        "Frequently asked questions",
        "Internal follow-up procedures",
    ],
    onboarding_checklist=[
        "Review the real estate pipeline",
        "Capture inquiry type, location, and budget bounds on new leads",
        "Use internal viewing-coordination tasks; do not treat them as calendar bookings",
        "Instantiate recommended templates without activating them yet",
        "Upload inquiry and viewing procedure documents",
    ],
    terminology={
        "lead": "Buyer or tenant inquiry",
        "opportunity": "Property opportunity",
        "inquiry": "Property request",
    },
    required_capabilities=[
        "crm",
        "knowledge",
        "assistant",
        "automation_studio",
        "intelligence_center",
    ],
    limitations=[
        "Does not provide a property inventory, listing marketplace, or ownership register.",
        "A property_reference is a free-text label, not availability.",
        "Viewing dates and coordination tasks are not confirmed ATLAS appointments "
        "or live calendar bookings.",
        "Won means the opportunity closed, not that a legal sale completed.",
    ],
    compatibility=[
        "Applies additively to a new workspace.",
        "Existing customized pipelines are not replaced without an explicit conflict response.",
        "Incompatible pack switching is not supported; apply only when the pipeline is "
        "empty or identical.",
    ],
)

DIGITAL_AGENCY = IndustryPack(
    id="digital-agency",
    version="1.0",
    name="Digital Agency",
    description=(
        "Configuration for a digital services agency covering project inquiry, "
        "discovery, proposal, contract follow-up, and client onboarding."
    ),
    supported_industry="Digital agency",
    recommended_goals=["customers_sales", "business_knowledge", "repetitive_operations"],
    pipeline=[
        PipelineStageSpec(
            key="new_inquiry", label="New project inquiry", position=0, probability=0.1
        ),
        PipelineStageSpec(key="qualified", label="Qualified", position=1, probability=0.25),
        PipelineStageSpec(key="discovery", label="Discovery", position=2, probability=0.4),
        PipelineStageSpec(
            key="scope_preparation", label="Scope preparation", position=3, probability=0.55
        ),
        PipelineStageSpec(key="proposal_sent", label="Proposal sent", position=4, probability=0.7),
        PipelineStageSpec(
            key="contract_negotiation", label="Contract negotiation", position=5, probability=0.8
        ),
        PipelineStageSpec(key="won", label="Won", position=6, probability=1.0),
        PipelineStageSpec(key="lost", label="Lost", position=7, probability=0.0),
    ],
    fields=[
        FieldSpec(
            key="source",
            entity_type="lead",
            label="Inquiry source",
            field_type="text",
            display_order=0,
            native=True,
            native_path="leads.source",
        ),
        FieldSpec(
            key="requested_service",
            entity_type="lead",
            label="Requested service",
            field_type="select",
            options=_AGENCY_SERVICES,
            display_order=1,
        ),
        FieldSpec(
            key="project_type",
            entity_type="lead",
            label="Project type",
            field_type="select",
            options=["New build", "Rebuild", "Campaign", "Retainer"],
            display_order=2,
        ),
        FieldSpec(
            key="estimated_budget",
            entity_type="lead",
            label="Estimated project budget",
            field_type="number",
            display_order=3,
        ),
        FieldSpec(
            key="desired_launch_date",
            entity_type="lead",
            label="Desired launch date",
            field_type="date",
            display_order=4,
        ),
        FieldSpec(
            key="existing_website",
            entity_type="lead",
            label="Existing website or platform",
            field_type="text",
            display_order=5,
        ),
        FieldSpec(
            key="urgency",
            entity_type="lead",
            label="Project urgency",
            field_type="select",
            options=["Exploratory", "Planned", "Time-sensitive"],
            display_order=6,
        ),
        FieldSpec(
            key="qualification_status",
            entity_type="lead",
            label="Qualification status",
            field_type="select",
            options=["Unreviewed", "Fit", "Hold", "Decline"],
            display_order=7,
        ),
        FieldSpec(
            key="expected_close_date",
            entity_type="opportunity",
            label="Expected close date",
            field_type="date",
            display_order=0,
            native=True,
            native_path="opportunities.expected_close_date",
        ),
        FieldSpec(
            key="engagement_type",
            entity_type="opportunity",
            label="Engagement type",
            field_type="select",
            options=["Project", "Retainer"],
            display_order=1,
        ),
        FieldSpec(
            key="service_package",
            entity_type="opportunity",
            label="Service package",
            field_type="select",
            options=_AGENCY_SERVICES,
            display_order=2,
        ),
        FieldSpec(
            key="scope_status",
            entity_type="opportunity",
            label="Scope status",
            field_type="select",
            options=["Not started", "In draft", "Ready"],
            display_order=3,
        ),
        FieldSpec(
            key="proposal_status",
            entity_type="opportunity",
            label="Proposal status",
            field_type="select",
            options=["Not started", "In draft", "Sent", "In review"],
            display_order=4,
        ),
        FieldSpec(
            key="expected_kickoff_date",
            entity_type="opportunity",
            label="Expected kickoff date",
            field_type="date",
            display_order=5,
        ),
        FieldSpec(
            key="client_onboarding_status",
            entity_type="opportunity",
            label="Client onboarding status",
            field_type="select",
            options=["Not started", "In progress", "Complete"],
            display_order=6,
        ),
        FieldSpec(
            key="company_size",
            entity_type="company",
            label="Company size",
            field_type="select",
            options=["1-20", "21-100", "101-500", "500+"],
            display_order=0,
        ),
        FieldSpec(
            key="client_category",
            entity_type="company",
            label="Client category",
            field_type="select",
            options=["Prospect", "Active client", "Former client"],
            display_order=1,
        ),
        FieldSpec(
            key="account_type",
            entity_type="company",
            label="Account type",
            field_type="select",
            options=["Project", "Retainer", "Mixed"],
            display_order=2,
        ),
    ],
    automation_templates=[
        "inquiry-review",
        "qualified-lead-follow-up",
        "overdue-opportunity-follow-up",
        "client-onboarding-checklist",
    ],
    detector_settings={
        "inquiry_response_hours": 8,
        "stalled_opportunity_days": 7,
        "follow_up_inactivity_days": 1,
        "approval_wait_hours": 12,
    },
    dashboard_metrics=[
        MetricSpec(
            key="open_inquiries",
            label="Open project inquiries",
            calculation="Count of inquiry rows.",
            calculation_type="inquiry_count",
            window="All recorded inquiries",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="qualified_leads",
            label="Qualified leads",
            calculation="Non-archived leads with status qualified.",
            calculation_type="qualified_lead_count",
            window="Current status",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="proposals_awaiting_response",
            label="Proposals awaiting response",
            calculation="Open opportunities in proposal_sent.",
            calculation_type="open_stage_count",
            stage_key="proposal_sent",
            window="Current opportunity stage",
            missing_data="Zero when none exist. Not treated as revenue.",
        ),
        MetricSpec(
            key="open_pipeline_value",
            label="Open pipeline value",
            calculation="Sum of opportunity.value by currency excluding won and lost.",
            calculation_type="open_pipeline_value",
            window="Open opportunities",
            missing_data="Omitted when no values exist. Not labeled as revenue.",
        ),
        MetricSpec(
            key="won_opportunities",
            label="Won opportunities",
            calculation="Count of opportunities in stage won.",
            calculation_type="won_count",
            window="All recorded opportunities",
            missing_data="Zero when none exist. Not project delivery completion.",
        ),
        MetricSpec(
            key="overdue_follow_up_tasks",
            label="Overdue follow-up tasks",
            calculation="Incomplete workflow tasks with due_at in the past.",
            calculation_type="overdue_task_count",
            window="Current incomplete tasks",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="active_onboarding_tasks",
            label="Pending onboarding tasks",
            calculation="Incomplete tasks whose title contains 'onboarding'.",
            calculation_type="onboarding_task_count",
            window="Current incomplete tasks",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="lead_to_opportunity_conversion",
            label="Lead to opportunity conversion",
            calculation="Leads with a linked opportunity divided by non-archived leads.",
            calculation_type="lead_opportunity_conversion",
            window="Current records",
            missing_data="Null when there are no leads.",
        ),
    ],
    knowledge_guidance=[
        "Service packages",
        "Discovery process",
        "Project intake requirements",
        "Proposal procedures",
        "Client onboarding checklists",
        "Account management policies",
        "Internal delivery guidance",
    ],
    onboarding_checklist=[
        "Review the digital agency pipeline",
        "Capture requested service, budget, and launch date on new leads",
        "Instantiate recommended templates without activating them yet",
        "Treat won as a signed engagement, not completed delivery",
        "Upload service-package and onboarding knowledge",
    ],
    terminology={
        "lead": "Project inquiry",
        "opportunity": "Client engagement",
        "inquiry": "New project request",
    },
    required_capabilities=[
        "crm",
        "knowledge",
        "assistant",
        "automation_studio",
        "intelligence_center",
    ],
    limitations=[
        "Does not manage project delivery, timesheets, billable hours, or accounting.",
        "Won means the opportunity closed, not that a project was delivered.",
        "Custom fields reject credential-shaped values.",
        "Recommended automations stay inactive until an administrator instantiates "
        "and activates them.",
    ],
    compatibility=[
        "Applies additively to a new workspace.",
        "Existing customized pipelines are not replaced without an explicit conflict response.",
        "Incompatible pack switching is not supported.",
    ],
)

PACKS: dict[str, IndustryPack] = {
    GENERAL_BUSINESS.id: GENERAL_BUSINESS,
    PROFESSIONAL_SERVICES.id: PROFESSIONAL_SERVICES,
    REAL_ESTATE.id: REAL_ESTATE,
    DIGITAL_AGENCY.id: DIGITAL_AGENCY,
}


def get_pack(pack_id: str, version: str | None = None) -> IndustryPack:
    pack = PACKS.get(pack_id)
    if pack is None:
        raise AppError(404, "unknown_industry_pack", "That industry configuration is not available")
    if version is not None and version != pack.version:
        raise AppError(422, "invalid_pack_version", "That pack version is not available")
    return pack


def catalog_payload() -> list[dict[str, object]]:
    return [pack.model_dump() for pack in PACKS.values()]
