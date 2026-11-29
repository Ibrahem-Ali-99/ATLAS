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
        config_fields=["category"],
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
            description="Route a new inquiry to a reviewable task and stop safely.",
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="new_inquiry",
                        label="New inquiry",
                        ui={"x": 80, "y": 140},
                    ),
                    GraphNode(
                        id="task",
                        type="create_task",
                        label="Create review task",
                        config={"title": "Review customer inquiry", "priority": "normal"},
                        ui={"x": 360, "y": 140},
                    ),
                    GraphNode(id="end", type="end", label="End", ui={"x": 650, "y": 140}),
                ],
                edges=[
                    GraphEdge(id="e-trigger-task", source="trigger", target="task"),
                    GraphEdge(id="e-task-end", source="task", target="end"),
                ],
            ),
        ),
        RegistryTemplate(
            id="lead-approval",
            name="Lead update with approval",
            description="Inspect a lead state, request approval, then update it.",
            graph=GraphDefinition(
                nodes=[
                    GraphNode(
                        id="trigger",
                        type="manual_trigger",
                        label="Manual trigger",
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
                        type="update_lead",
                        label="Update lead",
                        config={"field": "status", "value": "qualified"},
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
    ]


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
