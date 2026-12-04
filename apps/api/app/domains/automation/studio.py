"""Typed, server-owned contract for the Stage 2.1 visual automation editor."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

GraphIssueSeverity = Literal["error", "warning"]
ExecutionSupport = Literal["supported", "draft_only", "unavailable"]


class GraphIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    severity: GraphIssueSeverity
    code: str
    message: str
    node_id: str | None = None
    edge_id: str | None = None


class GraphNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=80)
    type: str = Field(min_length=1, max_length=80)
    label: str | None = Field(default=None, max_length=120)
    config: dict[str, Any] = Field(default_factory=dict)
    ui: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=100)
    source: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=80)
    source_handle: str | None = Field(default=None, max_length=40)
    target_handle: str | None = Field(default=None, max_length=40)
    label: str | None = Field(default=None, max_length=80)


class GraphDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: int = Field(default=1, ge=1, le=1)
    nodes: list[GraphNode] = Field(min_length=1, max_length=50)
    edges: list[GraphEdge] = Field(default_factory=list, max_length=75)


class RegistryNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    label: str
    category: str
    description: str
    execution_support: ExecutionSupport
    consequential: bool = False
    approval_required: bool = False
    source_handles: list[str] = Field(default_factory=lambda: ["default"])
    target_handles: list[str] = Field(default_factory=lambda: ["default"])
    config_fields: list[str] = Field(default_factory=list)


class RegistryTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    description: str
    business_category: str
    intended_outcome: str
    required_node_types: list[str] = Field(default_factory=list)
    required_business_data: list[str] = Field(default_factory=list)
    required_user_configuration: list[str] = Field(default_factory=list)
    required_permissions: list[str] = Field(default_factory=list)
    approval_requirements: list[str] = Field(default_factory=list)
    supported_trigger: str
    runtime_compatibility: ExecutionSupport = "supported"
    limitations: list[str] = Field(default_factory=list)
    graph: GraphDefinition


_R = RegistryNode
NODE_REGISTRY: tuple[RegistryNode, ...] = (
    _R(
        type="new_inquiry",
        label="New inquiry",
        category="trigger",
        description="A new customer inquiry arrives.",
        execution_support="supported",
    ),
    _R(
        type="new_lead",
        label="New lead",
        category="trigger",
        description="A new lead is created.",
        execution_support="supported",
    ),
    _R(
        type="lead_state_change",
        label="Lead state change",
        category="trigger",
        description="A lead changes state.",
        execution_support="supported",
        config_fields=["from_state", "to_state"],
    ),
    _R(
        type="scheduled",
        label="Scheduled",
        category="trigger",
        description="Run on a bounded recurring interval.",
        execution_support="supported",
        config_fields=["interval_seconds"],
    ),
    _R(
        type="manual_trigger",
        label="Manual trigger",
        category="trigger",
        description="A user starts a run explicitly.",
        execution_support="supported",
    ),
    _R(
        type="intelligence_insight",
        label="Intelligence insight",
        category="trigger",
        description="A typed insight becomes available.",
        execution_support="supported",
        config_fields=["category", "detector_id"],
    ),
    _R(
        type="condition",
        label="Condition",
        category="logic",
        description="Evaluate a bounded CRM condition.",
        execution_support="supported",
        source_handles=["true", "false"],
        config_fields=["field", "operator", "value"],
    ),
    _R(
        type="branch",
        label="Branch",
        category="logic",
        description="Choose one of named bounded paths.",
        execution_support="supported",
        source_handles=["yes", "no"],
        config_fields=["field", "operator", "value"],
    ),
    _R(
        type="failure_handler",
        label="Failure handler",
        category="logic",
        description="Describe the safe failure path.",
        execution_support="supported",
        config_fields=["policy"],
    ),
    _R(
        type="create_task",
        label="Create task",
        category="crm",
        description="Create an internal CRM task.",
        execution_support="supported",
        consequential=True,
        config_fields=["title", "priority"],
    ),
    _R(
        type="update_lead",
        label="Update lead",
        category="crm",
        description="Update a bounded lead field.",
        execution_support="supported",
        consequential=True,
        approval_required=True,
        config_fields=["field", "value"],
    ),
    _R(
        type="assign_owner",
        label="Assign owner",
        category="crm",
        description="Assign an existing owner.",
        execution_support="supported",
        consequential=True,
        approval_required=True,
        config_fields=["owner_id"],
    ),
    _R(
        type="classify_inquiry",
        label="Classify inquiry",
        category="intelligence",
        description="Use the existing typed classification pathway.",
        execution_support="supported",
        config_fields=["taxonomy"],
    ),
    _R(
        type="draft_follow_up",
        label="Draft follow-up",
        category="intelligence",
        description="Prepare a reviewable follow-up draft.",
        execution_support="supported",
        config_fields=["tone"],
    ),
    _R(
        type="score_lead",
        label="Score lead",
        category="intelligence",
        description="Calculate a typed lead score.",
        execution_support="supported",
        config_fields=["model"],
    ),
    _R(
        type="detect_risk",
        label="Detect risk",
        category="intelligence",
        description="Use the existing insight detector boundary.",
        execution_support="draft_only",
        config_fields=["detector"],
    ),
    _R(
        type="draft_email",
        label="Draft email",
        category="communication",
        description="Create a non-sending email draft.",
        execution_support="supported",
        config_fields=["subject", "body"],
    ),
    _R(
        type="send_email",
        label="Send email",
        category="communication",
        description="Reserved for approved execution integration.",
        execution_support="unavailable",
        consequential=True,
        approval_required=True,
        config_fields=["template_id"],
    ),
    _R(
        type="draft_notification",
        label="Draft notification",
        category="communication",
        description="Create an internal notification draft.",
        execution_support="supported",
        config_fields=["message"],
    ),
    _R(
        type="create_calendar_event",
        label="Create calendar event",
        category="integration",
        description="Reserved for approved calendar execution.",
        execution_support="unavailable",
        consequential=True,
        approval_required=True,
        config_fields=["title", "duration_minutes"],
    ),
    _R(
        type="send_webhook",
        label="Send webhook",
        category="integration",
        description="Reserved for an allowlisted integration.",
        execution_support="unavailable",
        consequential=True,
        approval_required=True,
        config_fields=["integration_id"],
    ),
    _R(
        type="n8n_workflow",
        label="n8n workflow",
        category="integration",
        description="Reference an existing bounded n8n workflow.",
        execution_support="draft_only",
        consequential=True,
        approval_required=True,
        config_fields=["workflow_id"],
    ),
    _R(
        type="human_approval",
        label="Human approval",
        category="approval",
        description="Pause for an explicit human decision.",
        execution_support="supported",
        config_fields=["note"],
    ),
    _R(
        type="end",
        label="End",
        category="control",
        description="End this design path.",
        execution_support="supported",
        source_handles=[],
    ),
    _R(
        type="stop",
        label="Stop safely",
        category="control",
        description="Stop without side effects.",
        execution_support="supported",
        source_handles=[],
    ),
)
REGISTRY_BY_TYPE = {item.type: item for item in NODE_REGISTRY}


def starter_templates() -> list[RegistryTemplate]:
    return [
        RegistryTemplate(
            id="inquiry-review",
            name="Inquiry review",
            description="Qualify a customer inquiry and create the right internal review task.",
            business_category="Customer experience",
            intended_outcome="Every new inquiry is classified before a reviewable task is created.",
            required_node_types=["new_inquiry", "classify_inquiry", "condition", "create_task"],
            required_business_data=["inquiry_id"],
            required_user_configuration=["sales_task_title", "support_task_title", "priority"],
            required_permissions=["inquiry.read", "task.write"],
            approval_requirements=[
                "No external communication or irreversible action is performed."
            ],
            supported_trigger="new_inquiry",
            limitations=[
                "Classification is deterministic and uses the existing typed inquiry pathway."
            ],
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="new_inquiry",
                        label="New inquiry",
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="classify",
                        type="classify_inquiry",
                        label="Classify inquiry",
                        config={"taxonomy": "sales-support"},
                        ui={"x": 360, "y": 140},
                    ),
                    GraphNode(
                        id="route",
                        type="condition",
                        label="Sales inquiry?",
                        config={
                            "field": "node.classify.output.category",
                            "operator": "equals",
                            "value": "sales",
                        },
                        ui={"x": 640, "y": 140},
                    ),
                    GraphNode(
                        id="sales-task",
                        type="create_task",
                        label="Create review task",
                        config={"title": "Review sales inquiry", "priority": "normal"},
                        ui={"x": 920, "y": 70},
                    ),
                    GraphNode(
                        id="support-task",
                        type="create_task",
                        label="Create support review task",
                        config={"title": "Review support inquiry", "priority": "normal"},
                        ui={"x": 920, "y": 220},
                    ),
                    GraphNode(id="end-sales", type="end", label="End", ui={"x": 1200, "y": 70}),
                    GraphNode(id="end-support", type="end", label="End", ui={"x": 1200, "y": 220}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-classify", source="trigger", target="classify"),
                    GraphEdge(id="e-classify-route", source="classify", target="route"),
                    GraphEdge(
                        id="e-route-sales",
                        source="route",
                        target="sales-task",
                        source_handle="true",
                    ),
                    GraphEdge(
                        id="e-route-support",
                        source="route",
                        target="support-task",
                        source_handle="false",
                    ),
                    GraphEdge(id="e-sales-end", source="sales-task", target="end-sales"),
                    GraphEdge(id="e-support-end", source="support-task", target="end-support"),
                ],
            ),
        ),
        RegistryTemplate(
            id="lead-approval",
            name="Lead assignment with approval",
            description="Route a new lead to an approved organization owner.",
            business_category="Sales operations",
            intended_outcome="New leads are assigned only to an active member after approval.",
            required_node_types=["new_lead", "human_approval", "assign_owner"],
            required_business_data=["lead_id", "owner_id"],
            required_user_configuration=["owner_id", "approval_note"],
            required_permissions=["lead.read", "lead.write", "approval.decide"],
            approval_requirements=["Owner assignment is tenant-scoped and approval-bound."],
            supported_trigger="new_lead",
            limitations=["owner_id must identify an active member of the same organization."],
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="new_lead",
                        label="New lead",
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="approval",
                        type="human_approval",
                        label="Approve update",
                        config={"note": "Review the proposed lead update."},
                        ui={"x": 360, "y": 140},
                    ),
                    GraphNode(
                        id="update",
                        type="assign_owner",
                        label="Assign owner",
                        config={"owner_id": "$input.owner_id"},
                        ui={"x": 650, "y": 140},
                    ),
                    GraphNode(id="end", type="end", label="End", ui={"x": 940, "y": 140}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-approval", source="trigger", target="approval"),
                    GraphEdge(id="e-approval-update", source="approval", target="update"),
                    GraphEdge(id="e-update-end", source="update", target="end"),
                ],
            ),
        ),
        RegistryTemplate(
            id="overdue-opportunity-follow-up",
            name="Overdue opportunity follow-up",
            description="Turn an overdue opportunity insight into an internal follow-up task.",
            business_category="Revenue operations",
            intended_outcome=(
                "Overdue opportunities receive a traceable owner task without sending messages."
            ),
            required_node_types=["intelligence_insight", "create_task"],
            required_business_data=["lead_id", "opportunity_id"],
            required_user_configuration=["task_title", "priority"],
            required_permissions=["insight.read", "task.write"],
            approval_requirements=[
                "Only an internal task is created; external delivery remains disabled."
            ],
            supported_trigger="intelligence_insight",
            limitations=[
                "The insight producer must provide the associated lead_id when available."
            ],
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="intelligence_insight",
                        label="Overdue opportunity",
                        config={
                            "detector_id": "overdue_opportunity_follow_up",
                            "category": "sales",
                        },
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="task",
                        type="create_task",
                        label="Create follow-up task",
                        config={
                            "title": "Follow up on overdue opportunity",
                            "priority": "high",
                            "lead_id": "$input.lead_id",
                        },
                        ui={"x": 380, "y": 140},
                    ),
                    GraphNode(id="end", type="end", label="End", ui={"x": 700, "y": 140}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-task", source="trigger", target="task"),
                    GraphEdge(id="e-task-end", source="task", target="end"),
                ],
            ),
        ),
        RegistryTemplate(
            id="workflow-failure-investigation",
            name="Workflow failure investigation",
            description=(
                "Create a high-priority internal task when a typed workflow failure "
                "insight arrives."
            ),
            business_category="Operations",
            intended_outcome=(
                "Failures become visible, assigned work instead of silent operational debt."
            ),
            required_node_types=["intelligence_insight", "create_task"],
            required_business_data=["failure_id"],
            required_user_configuration=["task_title", "priority"],
            required_permissions=["insight.read", "task.write"],
            approval_requirements=[
                "No retry or external side effect is performed by this template."
            ],
            supported_trigger="intelligence_insight",
            limitations=[
                "Investigation is task creation; operators decide any remediation separately."
            ],
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="intelligence_insight",
                        label="Workflow failure",
                        config={"detector_id": "workflow_failure", "category": "operations"},
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="task",
                        type="create_task",
                        label="Create investigation task",
                        config={"title": "Investigate workflow failure", "priority": "high"},
                        ui={"x": 380, "y": 140},
                    ),
                    GraphNode(id="end", type="end", label="End", ui={"x": 700, "y": 140}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-task", source="trigger", target="task"),
                    GraphEdge(id="e-task-end", source="task", target="end"),
                ],
            ),
        ),
        RegistryTemplate(
            id="approval-escalation",
            name="Approval escalation",
            description="Create an internal escalation task for an approval that needs attention.",
            business_category="Governance",
            intended_outcome="Pending approval insights generate visible, bounded escalation work.",
            required_node_types=["intelligence_insight", "create_task"],
            required_business_data=["approval_id"],
            required_user_configuration=["task_title", "priority"],
            required_permissions=["insight.read", "task.write"],
            approval_requirements=[
                "Escalation is internal-only and does not approve the underlying action."
            ],
            supported_trigger="intelligence_insight",
            limitations=["The template never executes or approves the consequential operation."],
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="intelligence_insight",
                        label="Approval pending",
                        config={"detector_id": "approval_bottleneck", "category": "operations"},
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="task",
                        type="create_task",
                        label="Create escalation task",
                        config={"title": "Escalate pending approval", "priority": "high"},
                        ui={"x": 380, "y": 140},
                    ),
                    GraphNode(id="end", type="end", label="End", ui={"x": 700, "y": 140}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-task", source="trigger", target="task"),
                    GraphEdge(id="e-task-end", source="task", target="end"),
                ],
            ),
        ),
        RegistryTemplate(
            id="scheduled-pipeline-review",
            name="Scheduled pipeline review",
            description="Create a recurring internal review task on a bounded schedule.",
            business_category="Revenue operations",
            intended_outcome=(
                "Pipeline review work is created at a bounded interval with no external delivery."
            ),
            required_node_types=["scheduled", "create_task"],
            required_business_data=[],
            required_user_configuration=["interval_seconds", "task_title", "priority"],
            required_permissions=["task.write"],
            approval_requirements=[
                "Only an internal task is created; no customer-facing action occurs."
            ],
            supported_trigger="scheduled",
            limitations=[
                "The scheduler creates review work; it does not iterate or mutate pipeline records."
            ],
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="scheduled",
                        label="Every day",
                        config={"interval_seconds": 86400},
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="task",
                        type="create_task",
                        label="Create pipeline review",
                        config={"title": "Review sales pipeline", "priority": "normal"},
                        ui={"x": 380, "y": 140},
                    ),
                    GraphNode(id="end", type="end", label="End", ui={"x": 700, "y": 140}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-task", source="trigger", target="task"),
                    GraphEdge(id="e-task-end", source="task", target="end"),
                ],
            ),
        ),
        RegistryTemplate(
            id="qualified-lead-follow-up",
            name="Qualified lead follow-up",
            description="Create an internal follow-up task when a lead becomes qualified.",
            business_category="Professional services",
            intended_outcome=(
                "Qualified consultation leads receive a named internal follow-up task."
            ),
            required_node_types=["lead_state_change", "create_task"],
            required_business_data=["lead_id"],
            required_user_configuration=["task_title", "priority"],
            required_permissions=["lead.read", "task.write"],
            approval_requirements=["Only an internal task is created; no message is sent."],
            supported_trigger="lead_state_change",
            limitations=[
                "The trigger requires an actual persisted lead status change to qualified."
            ],
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="lead_state_change",
                        label="Lead qualified",
                        config={"to_state": "qualified"},
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="task",
                        type="create_task",
                        label="Create follow-up task",
                        config={
                            "title": "Follow up with qualified consultation lead",
                            "priority": "normal",
                        },
                        ui={"x": 380, "y": 140},
                    ),
                    GraphNode(id="end", type="end", label="End", ui={"x": 700, "y": 140}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-task", source="trigger", target="task"),
                    GraphEdge(id="e-task-end", source="task", target="end"),
                ],
            ),
        ),
        RegistryTemplate(
            id="client-onboarding-checklist",
            name="Client onboarding checklist",
            description="Start an internal onboarding task sequence after a signed engagement.",
            business_category="Professional services",
            intended_outcome="Won engagements produce an authorized internal onboarding task.",
            required_node_types=["manual_trigger", "human_approval", "create_task"],
            required_business_data=["opportunity_id"],
            required_user_configuration=["task_title", "priority", "approval_note"],
            required_permissions=["opportunity.read", "task.write", "approval.decide"],
            approval_requirements=["Onboarding work is created only after human approval."],
            supported_trigger="manual_trigger",
            limitations=[
                "Won-stage automation is not a project-management system; "
                "this creates internal tasks only."
            ],
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="manual_trigger",
                        label="Start onboarding",
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="approval",
                        type="human_approval",
                        label="Approve onboarding",
                        config={"note": "Confirm the engagement is ready for internal onboarding."},
                        ui={"x": 360, "y": 140},
                    ),
                    GraphNode(
                        id="task",
                        type="create_task",
                        label="Create onboarding task",
                        config={
                            "title": "Complete client onboarding checklist",
                            "priority": "normal",
                        },
                        ui={"x": 650, "y": 140},
                    ),
                    GraphNode(id="end", type="end", label="End", ui={"x": 940, "y": 140}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-approval", source="trigger", target="approval"),
                    GraphEdge(id="e-approval-task", source="approval", target="task"),
                    GraphEdge(id="e-task-end", source="task", target="end"),
                ],
            ),
        ),
        RegistryTemplate(
            id="viewing-coordination-task",
            name="Viewing coordination task",
            description=(
                "Create an internal viewing-coordination task after a lead is qualified. "
                "This is not a calendar booking."
            ),
            business_category="Real estate operations",
            intended_outcome=(
                "Qualified buyer or tenant inquiries receive an internal viewing-coordination task."
            ),
            required_node_types=["lead_state_change", "create_task"],
            required_business_data=["lead_id"],
            required_user_configuration=["task_title", "priority"],
            required_permissions=["lead.read", "task.write"],
            approval_requirements=["Only an internal task is created; no appointment is booked."],
            supported_trigger="lead_state_change",
            limitations=[
                "The resulting task is not a confirmed ATLAS appointment or a live calendar event."
            ],
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="lead_state_change",
                        label="Lead qualified",
                        config={"to_state": "qualified"},
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="task",
                        type="create_task",
                        label="Create viewing coordination task",
                        config={
                            "title": "Coordinate property viewing (internal task)",
                            "priority": "normal",
                        },
                        ui={"x": 380, "y": 140},
                    ),
                    GraphNode(id="end", type="end", label="End", ui={"x": 700, "y": 140}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-task", source="trigger", target="task"),
                    GraphEdge(id="e-task-end", source="task", target="end"),
                ],
            ),
        ),
    ]


_TEMPLATE_CONFIGURATION_FIELDS: dict[str, set[str]] = {
    "inquiry-review": {"sales_task_title", "support_task_title", "priority"},
    "lead-approval": {"owner_id", "approval_note"},
    "overdue-opportunity-follow-up": {"task_title", "priority"},
    "workflow-failure-investigation": {"task_title", "priority"},
    "approval-escalation": {"task_title", "priority"},
    "scheduled-pipeline-review": {"interval_seconds", "task_title", "priority"},
    "qualified-lead-follow-up": {"task_title", "priority"},
    "client-onboarding-checklist": {"task_title", "priority", "approval_note"},
    "viewing-coordination-task": {"task_title", "priority"},
}


def instantiate_template(
    template_id: str, configuration: dict[str, Any] | None = None
) -> GraphDefinition:
    template = next((item for item in starter_templates() if item.id == template_id), None)
    if template is None:
        raise ValueError("Unknown Automation Studio template")
    values = configuration or {}
    allowed = _TEMPLATE_CONFIGURATION_FIELDS[template_id]
    if _contains_secret(values):
        raise ValueError("Credentials cannot be supplied as template configuration")
    if set(values) - allowed:
        raise ValueError("Template configuration contains an unsupported field")
    graph = template.graph.model_copy(deep=True)
    for node in graph.nodes:
        if node.type == "create_task":
            if "task_title" in values:
                node.config["title"] = values["task_title"]
            if "priority" in values:
                node.config["priority"] = values["priority"]
            if template_id == "inquiry-review":
                if "sales_task_title" in values and node.id == "sales-task":
                    node.config["title"] = values["sales_task_title"]
                if "support_task_title" in values and node.id == "support-task":
                    node.config["title"] = values["support_task_title"]
        elif node.type == "human_approval" and "approval_note" in values:
            node.config["note"] = values["approval_note"]
        elif node.type == "assign_owner" and "owner_id" in values:
            node.config["owner_id"] = values["owner_id"]
        elif node.type == "scheduled" and "interval_seconds" in values:
            interval = values["interval_seconds"]
            node.config["interval_seconds"] = (
                int(interval) if not isinstance(interval, bool) else interval
            )
    return graph


def registry_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "node_types": [item.model_dump() for item in NODE_REGISTRY],
        "templates": [item.model_dump() for item in starter_templates()],
    }


def _contains_secret(value: Any, key: str = "") -> bool:
    lowered = key.lower()
    if any(part in lowered for part in ("secret", "password", "token", "api_key", "private_key")):
        return True
    if isinstance(value, dict):
        return any(_contains_secret(child, child_key) for child_key, child in value.items())
    if isinstance(value, list):
        return any(_contains_secret(child, key) for child in value)
    return False


def validate_graph(graph: GraphDefinition) -> list[GraphIssue]:
    issues: list[GraphIssue] = []
    nodes = {node.id: node for node in graph.nodes}
    if len(nodes) != len(graph.nodes):
        issues.append(
            GraphIssue(
                severity="error", code="duplicate_node_id", message="Node ids must be unique."
            )
        )
    seen_edges: set[tuple[str, str, str | None, str | None]] = set()
    seen_edge_ids: set[str] = set()
    adjacency: dict[str, list[str]] = defaultdict(list)
    incoming: dict[str, int] = defaultdict(int)
    trigger_nodes: list[GraphNode] = []
    for node in graph.nodes:
        definition = REGISTRY_BY_TYPE.get(node.type)
        if definition is None:
            issues.append(
                GraphIssue(
                    severity="error",
                    code="unknown_node_type",
                    message=f"Node type '{node.type}' is not registered.",
                    node_id=node.id,
                )
            )
            continue
        if node.type in {
            "new_inquiry",
            "new_lead",
            "lead_state_change",
            "scheduled",
            "manual_trigger",
            "intelligence_insight",
        }:
            trigger_nodes.append(node)
        if _contains_secret(node.config):
            issues.append(
                GraphIssue(
                    severity="error",
                    code="credential_exposure",
                    message="Credentials must use server-side references, never graph config.",
                    node_id=node.id,
                )
            )
        if node.type == "scheduled" and (
            type(node.config.get("interval_seconds")) is not int
            or not 60 <= node.config["interval_seconds"] <= 31_536_000
        ):
            issues.append(
                GraphIssue(
                    severity="error",
                    code="invalid_schedule",
                    message="Scheduled intervals must be between one minute and one year.",
                    node_id=node.id,
                )
            )
        required = {
            "create_task": ["title"],
            "condition": ["field", "operator", "value"],
            "human_approval": ["note"],
            "draft_email": ["subject", "body"],
            "update_lead": ["field", "value"],
            "assign_owner": ["owner_id"],
        }.get(node.type, [])
        for field in required:
            value = node.config.get(field)
            missing = (field == "value" and (field not in node.config or value is None)) or (
                field != "value" and (not isinstance(value, str) or not value.strip())
            )
            if missing:
                issues.append(
                    GraphIssue(
                        severity="error",
                        code="missing_config",
                        message=f"'{field}' is required for {definition.label}.",
                        node_id=node.id,
                    )
                )
        if definition.execution_support == "draft_only":
            issues.append(
                GraphIssue(
                    severity="warning",
                    code="draft_only_node",
                    message=(
                        f"{definition.label} is persisted for design review but is not "
                        "executable by the Stage 2.1 runtime."
                    ),
                    node_id=node.id,
                )
            )
        if definition.execution_support == "unavailable":
            issues.append(
                GraphIssue(
                    severity="error",
                    code="unavailable_node",
                    message=f"{definition.label} is not available in this release.",
                    node_id=node.id,
                )
            )
    if len(trigger_nodes) != 1:
        issues.append(
            GraphIssue(
                severity="error",
                code="one_trigger_required",
                message="A graph must contain exactly one trigger node.",
            )
        )
    for edge in graph.edges:
        if edge.id in seen_edge_ids:
            issues.append(
                GraphIssue(
                    severity="error",
                    code="duplicate_edge_id",
                    message="Edge ids must be unique.",
                    edge_id=edge.id,
                )
            )
        seen_edge_ids.add(edge.id)
        key = (edge.source, edge.target, edge.source_handle, edge.target_handle)
        if key in seen_edges:
            issues.append(
                GraphIssue(
                    severity="error",
                    code="duplicate_edge",
                    message="Duplicate edges are not allowed.",
                    edge_id=edge.id,
                )
            )
        seen_edges.add(key)
        if edge.source not in nodes or edge.target not in nodes:
            issues.append(
                GraphIssue(
                    severity="error",
                    code="edge_reference",
                    message="Edges must reference existing nodes.",
                    edge_id=edge.id,
                )
            )
            continue
        source_definition = REGISTRY_BY_TYPE.get(nodes[edge.source].type)
        target_definition = REGISTRY_BY_TYPE.get(nodes[edge.target].type)
        if (
            source_definition
            and (edge.source_handle or "default") not in source_definition.source_handles
        ):
            issues.append(
                GraphIssue(
                    severity="error",
                    code="source_handle",
                    message="The source handle is not registered for this node.",
                    edge_id=edge.id,
                )
            )
        if (
            target_definition
            and (edge.target_handle or "default") not in target_definition.target_handles
        ):
            issues.append(
                GraphIssue(
                    severity="error",
                    code="target_handle",
                    message="The target handle is not registered for this node.",
                    edge_id=edge.id,
                )
            )
        adjacency[edge.source].append(edge.target)
        incoming[edge.target] += 1
    indegree = {node_id: incoming.get(node_id, 0) for node_id in nodes}
    queue = deque(node_id for node_id, degree in indegree.items() if degree == 0)
    visited: list[str] = []
    while queue:
        node_id = queue.popleft()
        visited.append(node_id)
        for target in adjacency[node_id]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if len(visited) != len(nodes):
        issues.append(
            GraphIssue(
                severity="error",
                code="cycle",
                message="Cycles are not allowed in Stage 2.1 designs.",
            )
        )
    if trigger_nodes:
        reachable = {trigger_nodes[0].id}
        queue = deque([trigger_nodes[0].id])
        while queue:
            for target in adjacency[queue.popleft()]:
                if target not in reachable:
                    reachable.add(target)
                    queue.append(target)
        for node_id in nodes:
            if node_id not in reachable:
                issues.append(
                    GraphIssue(
                        severity="error",
                        code="unreachable_node",
                        message="Every node must be reachable from the trigger.",
                        node_id=node_id,
                    )
                )
    for node in graph.nodes:
        definition = REGISTRY_BY_TYPE.get(node.type)
        if not definition or not definition.approval_required:
            continue
        approval_ids = {
            candidate.id for candidate in graph.nodes if candidate.type == "human_approval"
        }
        upstream = {edge.source for edge in graph.edges if edge.target == node.id}
        if not upstream & approval_ids:
            issues.append(
                GraphIssue(
                    severity="error",
                    code="approval_required",
                    message="This consequential step must follow a human approval node.",
                    node_id=node.id,
                )
            )
    return issues


def validation_summary(issues: list[GraphIssue]) -> dict[str, Any]:
    return {
        "errors": sum(item.severity == "error" for item in issues),
        "warnings": sum(item.severity == "warning" for item in issues),
        "issues": [item.model_dump() for item in issues],
    }
