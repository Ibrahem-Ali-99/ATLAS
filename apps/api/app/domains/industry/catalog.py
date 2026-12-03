from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import AppError

PackId = Literal["general-business", "professional-services"]
EntityType = Literal["lead", "opportunity", "company"]
FieldType = Literal["text", "long_text", "number", "date", "boolean", "select", "multi_select"]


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
    window: str = Field(min_length=2, max_length=80)
    missing_data: str = Field(min_length=4, max_length=200)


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
            window="All recorded inquiries",
            missing_data="Zero when no inquiries exist.",
        ),
        MetricSpec(
            key="qualified_leads",
            label="Qualified leads",
            calculation="Count of non-archived leads with status qualified.",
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
            window="All recorded inquiries",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="qualified_leads",
            label="Qualified leads",
            calculation="Non-archived leads with status qualified.",
            window="Current status",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="consultations_scheduled",
            label="Consultations scheduled",
            calculation="Open opportunities in discovery_consultation.",
            window="Current opportunity stage",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="proposals_awaiting_response",
            label="Proposals awaiting response",
            calculation="Open opportunities in proposal_sent.",
            window="Current opportunity stage",
            missing_data="Zero when none exist. Not treated as revenue.",
        ),
        MetricSpec(
            key="open_pipeline_value",
            label="Open pipeline value",
            calculation=(
                "Sum of opportunity.value grouped by currency for stages other than won or lost."
            ),
            window="Open opportunities",
            missing_data="Omitted currency groups when no values exist. Not labeled as revenue.",
        ),
        MetricSpec(
            key="won_opportunities",
            label="Won opportunities",
            calculation="Count of opportunities in stage won.",
            window="All recorded opportunities",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="overdue_follow_up_tasks",
            label="Overdue follow-up tasks",
            calculation="Incomplete workflow tasks with due_at in the past.",
            window="Current incomplete tasks",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="active_onboarding_tasks",
            label="Active onboarding tasks",
            calculation="Incomplete tasks whose title contains 'onboarding'.",
            window="Current incomplete tasks",
            missing_data="Zero when none exist.",
        ),
        MetricSpec(
            key="lead_to_opportunity_conversion",
            label="Lead to opportunity conversion",
            calculation="Leads with a linked opportunity divided by non-archived leads.",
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

PACKS: dict[str, IndustryPack] = {
    GENERAL_BUSINESS.id: GENERAL_BUSINESS,
    PROFESSIONAL_SERVICES.id: PROFESSIONAL_SERVICES,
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
