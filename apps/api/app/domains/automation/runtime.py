"""Bounded, durable execution for published Automation Studio graphs.

This module deliberately owns only the new graph runtime. Legacy workflow
definitions, n8n callbacks, and the Assistant graph continue to use their
existing services. Execution is sequential over a compiled DAG, with explicit
branch selection and persistent step state; no user supplied code is parsed or
executed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.ownership import claim_abandoned, owned
from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.approvals.service import payload_hash
from app.domains.automation.models import (
    STUDIO_TASK_MARKER,
    AutomationStudioRun,
    AutomationStudioStep,
    AutomationStudioVersion,
    AutomationStudioWorkflow,
    StudioRunStatus,
    StudioStepStatus,
    WorkflowTask,
)
from app.domains.automation.studio import (
    REGISTRY_BY_TYPE,
    GraphDefinition,
    GraphIssue,
    GraphNode,
    validate_graph,
)
from app.domains.crm import service as crm
from app.domains.crm.models import Inquiry, Lead, LeadStatus
from app.domains.identity.lifecycle import active_organizations, workspace_is_active
from app.domains.identity.models import Membership, MembershipRole, User
from app.domains.provenance.origin import Origin

logger = logging.getLogger(__name__)

MAX_CAUSAL_DEPTH = 5
MAX_RUN_STEPS = 100
MAX_RETRIES = 2
MAX_CONFIG_BYTES = 16_384
REFERENCE = re.compile(
    r"^\$(?:trigger|input|lead|inquiry|node\.[a-zA-Z0-9_-]+\.output)"
    r"(?:\.[a-zA-Z0-9_-]+)*$"
)
OPERATORS = {"equals", "not_equals", "greater_than", "less_than", "contains", "exists"}
LEAD_FIELDS = {"status", "title", "source", "owner_user_id", "notes"}
CONDITION_FIELDS = {
    "lead.id",
    *(f"lead.{field}" for field in LEAD_FIELDS),
    "inquiry.id",
    "inquiry.subject",
    "inquiry.body",
    "inquiry.lead_id",
}


@dataclass(frozen=True)
class CompiledGraph:
    graph: GraphDefinition
    entry_node_id: str
    order: tuple[str, ...]
    successors: dict[str, tuple[tuple[str, str], ...]]
    predecessors: dict[str, tuple[str, ...]]


def _issue(code: str, message: str, *, node_id: str | None = None) -> GraphIssue:
    return GraphIssue(severity="error", code=code, message=message, node_id=node_id)


def _json_size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def _nesting(value: Any, depth: int = 0) -> int:
    if isinstance(value, dict):
        return max([depth, *(_nesting(child, depth + 1) for child in value.values())])
    if isinstance(value, list):
        return max([depth, *(_nesting(child, depth + 1) for child in value)])
    return depth


def _config_issues(node: GraphNode) -> list[GraphIssue]:
    allowed: dict[str, set[str]] = {
        "manual_trigger": set(),
        "new_inquiry": set(),
        "new_lead": set(),
        "lead_state_change": {"from_state", "to_state"},
        "scheduled": {"interval_seconds"},
        "intelligence_insight": {"category", "detector_id"},
        "condition": {"field", "operator", "value"},
        "branch": {"field", "operator", "value"},
        "failure_handler": {"policy"},
        "create_task": {
            "title",
            "description",
            "priority",
            "lead_id",
            "assignee_user_id",
            "due_in_seconds",
        },
        "update_lead": {"field", "value", "lead_id"},
        "assign_owner": {"owner_id", "lead_id"},
        "classify_inquiry": {"taxonomy"},
        "draft_follow_up": {"tone"},
        "score_lead": {"model"},
        "draft_email": {"subject", "body", "to"},
        "draft_notification": {"message"},
        "human_approval": {"note"},
        "end": set(),
        "stop": set(),
    }
    issues: list[GraphIssue] = []
    config = node.config
    if _json_size(config) > MAX_CONFIG_BYTES or _nesting(config) > 4:
        issues.append(
            _issue(
                "config_bounds",
                "Node configuration exceeds bounded runtime limits.",
                node_id=node.id,
            )
        )
    unknown = set(config) - allowed.get(node.type, set())
    if unknown:
        issues.append(
            _issue(
                "unexpected_config",
                f"Unsupported configuration fields: {', '.join(sorted(unknown))}.",
                node_id=node.id,
            )
        )
    for key, value in config.items():
        if isinstance(value, str) and value.startswith("$") and not REFERENCE.fullmatch(value):
            issues.append(
                _issue(
                    "invalid_reference",
                    f"'{key}' is not a supported data reference.",
                    node_id=node.id,
                )
            )
    required: dict[str, tuple[str, ...]] = {
        "condition": ("field", "operator", "value"),
        "branch": ("field", "operator", "value"),
        "create_task": ("title",),
        "update_lead": ("field", "value"),
        "assign_owner": ("owner_id",),
        "human_approval": ("note",),
        "draft_email": ("subject", "body"),
        "draft_notification": ("message",),
    }
    for key in required.get(node.type, ()):
        if (
            key not in config
            or config[key] is None
            or (isinstance(config[key], str) and not config[key].strip())
        ):
            issues.append(
                _issue("missing_config", f"'{key}' is required for {node.type}.", node_id=node.id)
            )
    for key in ("title", "description", "note", "subject", "body", "message", "taxonomy", "tone"):
        if key in config and not isinstance(config[key], str):
            issues.append(
                _issue("invalid_config_type", f"'{key}' must be a string.", node_id=node.id)
            )
        if isinstance(config.get(key), str) and len(config[key]) > 4000:
            issues.append(_issue("config_value_bounds", f"'{key}' is too long.", node_id=node.id))
    if node.type in {"condition", "branch"}:
        if config.get("operator") not in OPERATORS:
            issues.append(
                _issue(
                    "invalid_operator",
                    "Only the bounded comparison operators are supported.",
                    node_id=node.id,
                )
            )
        field = config.get("field")
        if not isinstance(field, str) or not field:
            issues.append(
                _issue("invalid_condition_field", "A condition field is required.", node_id=node.id)
            )
        elif not (
            field in CONDITION_FIELDS
            or field.startswith("input.")
            or field.startswith("node.")
            or field.startswith("$")
        ):
            issues.append(
                _issue(
                    "invalid_condition_field",
                    "The condition field is not supported.",
                    node_id=node.id,
                )
            )
    if node.type == "lead_state_change":
        for key in ("from_state", "to_state"):
            if key in config and not isinstance(config[key], str):
                issues.append(
                    _issue("invalid_config_type", f"'{key}' must be a string.", node_id=node.id)
                )
    if node.type == "scheduled":
        interval = config.get("interval_seconds")
        if type(interval) is not int or not 60 <= interval <= 31_536_000:
            issues.append(
                _issue(
                    "invalid_schedule",
                    "Scheduled intervals must be between one minute and one year.",
                    node_id=node.id,
                )
            )
    if node.type == "create_task":
        if config.get("priority", "normal") not in {"low", "normal", "high", "urgent"}:
            issues.append(
                _issue("invalid_priority", "Task priority is not supported.", node_id=node.id)
            )
        due = config.get("due_in_seconds")
        if due is not None and (type(due) is not int or not 0 <= due <= 31_536_000):
            issues.append(
                _issue(
                    "invalid_due_interval",
                    "Task due interval is outside the safe range.",
                    node_id=node.id,
                )
            )
    if node.type == "update_lead" and config.get("field") not in LEAD_FIELDS:
        issues.append(
            _issue(
                "invalid_lead_field", "Only bounded lead fields may be updated.", node_id=node.id
            )
        )
    return issues


def record_reference_issues(
    db: Session, organization_id: uuid.UUID, graph: GraphDefinition
) -> list[GraphIssue]:
    """Check literal record ids in a graph belong to this workspace."""

    issues: list[GraphIssue] = []
    for node in graph.nodes:
        for key in ("lead_id", "owner_id", "assignee_user_id"):
            value = node.config.get(key)
            if value is None or value == "" or (isinstance(value, str) and value.startswith("$")):
                continue
            try:
                record_id = uuid.UUID(str(value))
                if key == "lead_id":
                    crm.get_lead(db, organization_id, record_id)
                else:
                    _ensure_member(db, organization_id, record_id)
            except (ValueError, AppError):
                issues.append(
                    _issue(
                        "record_reference_unavailable",
                        f"'{key}' does not name an available record in this workspace.",
                        node_id=node.id,
                    )
                )
    return issues


def validate_executable_graph(graph: GraphDefinition) -> list[GraphIssue]:
    """Return errors for graphs that may be activated and executed."""

    issues = [issue for issue in validate_graph(graph) if issue.severity == "error"]
    nodes = {node.id: node for node in graph.nodes}
    if len(nodes) != len(graph.nodes):
        return issues + [_issue("duplicate_node_id", "Node ids must be unique.")]
    triggers = [
        node
        for node in graph.nodes
        if node.type
        in {
            "new_inquiry",
            "new_lead",
            "lead_state_change",
            "scheduled",
            "manual_trigger",
            "intelligence_insight",
        }
    ]
    if len(triggers) != 1:
        return issues + [
            _issue("one_trigger_required", "An executable graph must contain exactly one trigger.")
        ]
    incoming: dict[str, list[Any]] = defaultdict(list)
    outgoing: dict[str, list[Any]] = defaultdict(list)
    for node in graph.nodes:
        for value in node.config.values():
            if not isinstance(value, str):
                continue
            match = re.fullmatch(r"\$node\.([a-zA-Z0-9_-]+)\.output(?:\.[a-zA-Z0-9_-]+)*", value)
            if match and match.group(1) not in nodes:
                issues.append(
                    _issue(
                        "invalid_reference",
                        "The referenced node does not exist in this graph.",
                        node_id=node.id,
                    )
                )
    for edge in graph.edges:
        incoming[edge.target].append(edge)
        outgoing[edge.source].append(edge)
        if edge.source in nodes and edge.target in nodes:
            source = REGISTRY_BY_TYPE.get(nodes[edge.source].type)
            if (
                source is not None
                and (edge.source_handle or "default") not in source.source_handles
            ):
                issues.append(
                    _issue(
                        "invalid_source_handle",
                        "The edge source handle is not executable.",
                        node_id=edge.source,
                    )
                )
    for node in graph.nodes:
        definition = REGISTRY_BY_TYPE.get(node.type)
        if definition is None:
            continue
        if definition.execution_support != "supported":
            issues.append(
                _issue(
                    "unsupported_node",
                    f"{definition.label} is design-only or unavailable.",
                    node_id=node.id,
                )
            )
        issues.extend(_config_issues(node))
        if node.id != triggers[0].id and not incoming[node.id]:
            issues.append(
                _issue(
                    "unreachable_node",
                    "Every executable node needs an incoming path.",
                    node_id=node.id,
                )
            )
        if node.id in {item.id for item in triggers} and incoming[node.id]:
            issues.append(
                _issue(
                    "incoming_trigger", "Trigger nodes cannot have incoming edges.", node_id=node.id
                )
            )
        if len(incoming[node.id]) > 1:
            issues.append(
                _issue(
                    "ambiguous_merge", "Fan-in is not supported by this runtime.", node_id=node.id
                )
            )
        if node.type in {"end", "stop"} and outgoing[node.id]:
            issues.append(
                _issue(
                    "terminal_outgoing",
                    "Terminal nodes cannot have outgoing edges.",
                    node_id=node.id,
                )
            )
        if node.type in {"condition", "branch"}:
            expected = {"true", "false"} if node.type == "condition" else {"yes", "no"}
            handles = {(edge.source_handle or "default") for edge in outgoing[node.id]}
            if handles != expected or len(outgoing[node.id]) != 2:
                issues.append(
                    _issue(
                        "branch_paths_required",
                        "Each conditional node needs exactly one edge for each path.",
                        node_id=node.id,
                    )
                )
        elif node.type not in {"end", "stop"} and len(outgoing[node.id]) > 1:
            issues.append(
                _issue(
                    "ambiguous_outgoing",
                    "Only conditional nodes may have multiple outgoing paths.",
                    node_id=node.id,
                )
            )
    for node in graph.nodes:
        definition = REGISTRY_BY_TYPE.get(node.type)
        if node.type == "human_approval":
            targets = [nodes.get(edge.target) for edge in outgoing[node.id]]
            if (
                len(targets) != 1
                or targets[0] is None
                or targets[0].type not in {"create_task", "update_lead", "assign_owner"}
            ):
                issues.append(
                    _issue(
                        "approval_binding_invalid",
                        "Approval must bind directly to one supported operation.",
                        node_id=node.id,
                    )
                )
        if (
            definition is not None
            and definition.approval_required
            and not (
                len(incoming[node.id]) == 1
                and (predecessor := nodes.get(incoming[node.id][0].source)) is not None
                and predecessor.type == "human_approval"
            )
        ):
            issues.append(
                _issue(
                    "approval_bypass",
                    "The operation must be reached directly through its approval boundary.",
                    node_id=node.id,
                )
            )
    return _dedupe_issues(issues)


def _dedupe_issues(issues: list[GraphIssue]) -> list[GraphIssue]:
    seen: set[tuple[str, str | None, str | None]] = set()
    result: list[GraphIssue] = []
    for issue in issues:
        key = (issue.code, issue.node_id, issue.edge_id)
        if key not in seen:
            seen.add(key)
            result.append(issue)
    return result


def compile_graph(graph: GraphDefinition) -> CompiledGraph:
    issues = validate_executable_graph(graph)
    if issues:
        raise AppError(422, "invalid_executable_graph", "The workflow is not executable")
    outgoing: dict[str, list[tuple[str, str]]] = defaultdict(list)
    predecessors: dict[str, list[str]] = defaultdict(list)
    indegree = {node.id: 0 for node in graph.nodes}
    for edge in graph.edges:
        handle = edge.source_handle or "default"
        outgoing[edge.source].append((handle, edge.target))
        predecessors[edge.target].append(edge.source)
        indegree[edge.target] += 1
    queue = deque(node_id for node_id, degree in indegree.items() if degree == 0)
    order: list[str] = []
    while queue:
        current = queue.popleft()
        order.append(current)
        for _, target in outgoing[current]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    entry = next(
        node.id
        for node in graph.nodes
        if node.type
        in {
            "new_inquiry",
            "new_lead",
            "lead_state_change",
            "scheduled",
            "manual_trigger",
            "intelligence_insight",
        }
    )
    return CompiledGraph(
        graph=graph,
        entry_node_id=entry,
        order=tuple(order),
        successors={key: tuple(value) for key, value in outgoing.items()},
        predecessors={key: tuple(value) for key, value in predecessors.items()},
    )


def create_run(
    db: Session,
    organization_id: uuid.UUID,
    workflow_id: uuid.UUID,
    *,
    actor_user_id: uuid.UUID | None,
    trigger_type: str,
    trigger_input: dict[str, Any],
    idempotency_key: str,
    authorization_principal: str,
    execute: bool = False,
) -> AutomationStudioRun:
    if _json_size(trigger_input) > MAX_CONFIG_BYTES or _contains_forbidden_key(trigger_input):
        raise AppError(
            422, "invalid_trigger_input", "Trigger input exceeds safe runtime boundaries"
        )
    workflow = db.scalar(
        select(AutomationStudioWorkflow).where(
            AutomationStudioWorkflow.id == workflow_id,
            AutomationStudioWorkflow.organization_id == organization_id,
            AutomationStudioWorkflow.archived_at.is_(None),
        )
    )
    if workflow is None or workflow.status != "active" or workflow.published_version is None:
        raise AppError(
            409, "workflow_not_active", "Activate an executable workflow before running it"
        )
    version = db.scalar(
        select(AutomationStudioVersion).where(
            AutomationStudioVersion.workflow_id == workflow.id,
            AutomationStudioVersion.organization_id == organization_id,
            AutomationStudioVersion.version == workflow.published_version,
        )
    )
    if version is None or version.state != "executable":
        raise AppError(
            409, "version_not_executable", "The selected published version is not executable"
        )
    graph = GraphDefinition.model_validate(version.definition)
    compiled = compile_graph(graph)
    existing = db.scalar(
        select(AutomationStudioRun).where(
            AutomationStudioRun.organization_id == organization_id,
            AutomationStudioRun.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        _require_same_workflow(existing, workflow.id)
        if execute and existing.state in {StudioRunStatus.queued, StudioRunStatus.retry_scheduled}:
            execute_run(db, existing.id, worker_id="manual")
        return existing
    depth = trigger_input.get("causal_depth", 0)
    if type(depth) is not int or depth < 0:
        raise AppError(422, "invalid_trigger_input", "causal_depth must be a non-negative integer")
    if depth > MAX_CAUSAL_DEPTH:
        raise AppError(
            429, "causal_depth_exceeded", "The automation chain exceeded its safety depth"
        )
    run = AutomationStudioRun(
        organization_id=organization_id,
        workflow_id=workflow.id,
        version_id=version.id,
        trigger_type=trigger_type,
        trigger_input=_bounded(trigger_input),
        initiated_by=actor_user_id,
        authorization_principal=authorization_principal,
        state=StudioRunStatus.queued,
        idempotency_key=idempotency_key,
        causal_chain_id=str(trigger_input.get("causal_chain_id", uuid.uuid4()))
        if isinstance(trigger_input, dict)
        else str(uuid.uuid4()),
        causal_depth=depth,
        max_steps=min(MAX_RUN_STEPS, max(len(compiled.order) * 2, len(compiled.order))),
    )
    try:
        db.add(run)
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        return _existing_run(db, organization_id, workflow_id, idempotency_key, exc, execute)
    for ordinal, node_id in enumerate(compiled.order):
        node = next(item for item in graph.nodes if item.id == node_id)
        db.add(
            AutomationStudioStep(
                organization_id=organization_id,
                run_id=run.id,
                node_id=node.id,
                node_type=node.type,
                ordinal=ordinal,
                state=StudioStepStatus.pending,
                input={},
                idempotency_key=hashlib.sha256(f"{run.id}:{node.id}".encode()).hexdigest(),
            )
        )
    db.commit()
    db.refresh(run)
    if execute:
        execute_run(db, run.id, worker_id="manual")
        db.refresh(run)
    return run


def _existing_run(
    db: Session,
    organization_id: uuid.UUID,
    workflow_id: uuid.UUID,
    idempotency_key: str,
    cause: IntegrityError,
    execute: bool,
) -> AutomationStudioRun:
    """Resolve a concurrent insert of the same key.

    The key is unique across the database, so the lookup stays inside the workspace.
    """
    existing = db.scalar(
        select(AutomationStudioRun).where(
            AutomationStudioRun.organization_id == organization_id,
            AutomationStudioRun.idempotency_key == idempotency_key,
        )
    )
    if existing is None:
        raise AppError(409, "duplicate_run", "That idempotency key is already in use") from cause
    _require_same_workflow(existing, workflow_id)
    if execute:
        execute_run(db, existing.id, worker_id="manual")
        db.refresh(existing)
    return existing


def _require_same_workflow(run: AutomationStudioRun, workflow_id: uuid.UUID) -> None:
    if run.workflow_id != workflow_id:
        raise AppError(409, "duplicate_run", "That idempotency key is already in use")


def dispatch_event(
    db: Session,
    organization_id: uuid.UUID,
    trigger_type: str,
    trigger_input: dict[str, Any],
    *,
    actor_user_id: uuid.UUID | None = None,
    execute: bool = False,
) -> list[AutomationStudioRun]:
    rows = db.scalars(
        select(AutomationStudioWorkflow).where(
            AutomationStudioWorkflow.organization_id == organization_id,
            AutomationStudioWorkflow.status == "active",
            AutomationStudioWorkflow.archived_at.is_(None),
        )
    ).all()
    created: list[AutomationStudioRun] = []
    event_identity = str(trigger_input.get("event_id") or trigger_input.get("id") or uuid.uuid4())
    for workflow in rows:
        if workflow.published_version is None:
            continue
        version = db.scalar(
            select(AutomationStudioVersion).where(
                AutomationStudioVersion.workflow_id == workflow.id,
                AutomationStudioVersion.version == workflow.published_version,
            )
        )
        if version is None:
            continue
        graph = GraphDefinition.model_validate(version.definition)
        trigger = next((node for node in graph.nodes if node.type == trigger_type), None)
        if trigger is None or not _trigger_matches(trigger, trigger_input):
            continue
        key = hashlib.sha256(
            f"studio:{workflow.id}:{version.id}:{trigger_type}:{event_identity}".encode()
        ).hexdigest()
        try:
            created.append(
                create_run(
                    db,
                    organization_id,
                    workflow.id,
                    actor_user_id=actor_user_id,
                    trigger_type=trigger_type,
                    trigger_input=trigger_input,
                    idempotency_key=key,
                    authorization_principal="event_automation",
                    execute=execute,
                )
            )
        except AppError as exc:
            logger.warning("studio workflow %s did not start: %s", workflow.id, exc.code)
    return created


def dispatch_scheduled(db: Session, *, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    rows = db.scalars(
        select(AutomationStudioWorkflow).where(
            AutomationStudioWorkflow.status == "active",
            AutomationStudioWorkflow.archived_at.is_(None),
        )
    ).all()
    count = 0
    for workflow in rows:
        if not workspace_is_active(db, workflow.organization_id):
            continue
        if workflow.published_version is None:
            continue
        version = db.scalar(
            select(AutomationStudioVersion).where(
                AutomationStudioVersion.workflow_id == workflow.id,
                AutomationStudioVersion.version == workflow.published_version,
            )
        )
        if version is None:
            continue
        graph = GraphDefinition.model_validate(version.definition)
        trigger = next((node for node in graph.nodes if node.type == "scheduled"), None)
        if trigger is None:
            continue
        interval = trigger.config.get("interval_seconds")
        if type(interval) is not int:
            continue
        bucket = int(now.timestamp()) // interval
        key = hashlib.sha256(
            f"studio-schedule:{workflow.id}:{version.id}:{bucket}".encode()
        ).hexdigest()
        if db.scalar(
            select(AutomationStudioRun.id).where(AutomationStudioRun.idempotency_key == key)
        ):
            continue
        create_run(
            db,
            workflow.organization_id,
            workflow.id,
            actor_user_id=None,
            trigger_type="scheduled",
            trigger_input={"scheduled_at": now.isoformat()},
            idempotency_key=key,
            authorization_principal="scheduled_automation",
        )
        count += 1
    return count


def execute_run(db: Session, run_id: uuid.UUID, *, worker_id: str) -> AutomationStudioRun:
    with owned("studio_run", run_id) as mine:
        if not mine:
            return db.get_one(AutomationStudioRun, run_id, populate_existing=True)
        return _execute_owned(db, run_id, worker_id=worker_id)


def _execute_owned(db: Session, run_id: uuid.UUID, *, worker_id: str) -> AutomationStudioRun:
    run = db.scalar(
        select(AutomationStudioRun)
        .where(AutomationStudioRun.id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if run is None:
        raise AppError(404, "not_found", "Automation run not found")
    if run.state not in {StudioRunStatus.queued, StudioRunStatus.retry_scheduled}:
        # Finished, waiting for a decision, or already claimed by another executor.
        db.commit()
        return run
    version = db.get(AutomationStudioVersion, run.version_id)
    if version is None or version.organization_id != run.organization_id:
        return _fail_run(db, run, "version_missing", "The pinned workflow version is unavailable")
    compiled = compile_graph(GraphDefinition.model_validate(version.definition))
    run.state = StudioRunStatus.running
    run.lease_owner = worker_id
    run.lease_until = datetime.now(UTC) + timedelta(minutes=5)
    run.started_at = run.started_at or datetime.now(UTC)
    db.commit()
    outputs: dict[str, dict[str, Any]] = {}
    for _ in range(run.max_steps):
        db.refresh(run)
        if run.cancellation_requested_at is not None:
            return _cancel_run(db, run)
        steps = list(
            db.scalars(
                select(AutomationStudioStep)
                .where(
                    AutomationStudioStep.run_id == run.id,
                )
                .order_by(AutomationStudioStep.ordinal.asc())
            )
        )
        for step in steps:
            if step.state == StudioStepStatus.succeeded and step.output is not None:
                outputs[step.node_id] = step.output
        ready = _ready_step(compiled, steps)
        if ready is None:
            if all(
                step.state in {StudioStepStatus.succeeded, StudioStepStatus.skipped}
                for step in steps
            ):
                return _succeed_run(db, run)
            if any(step.state == StudioStepStatus.awaiting_approval for step in steps):
                run.state = StudioRunStatus.awaiting_approval
                db.commit()
                return run
            return _fail_run(db, run, "blocked_graph", "The graph did not produce a terminal state")
        node = next(item for item in compiled.graph.nodes if item.id == ready.node_id)
        run.current_node_id = node.id
        ready.state = StudioStepStatus.running
        ready.attempts += 1
        ready.started_at = datetime.now(UTC)
        ready.lease_owner = worker_id
        ready.lease_until = datetime.now(UTC) + timedelta(minutes=5)
        ready.input = _bounded({"config": node.config, "trigger": run.trigger_input})
        db.commit()
        try:
            output = _execute_node(db, run, ready, node, compiled, outputs)
        except AppError as exc:
            if (
                exc.code in {"temporary_database", "provider_unavailable", "worker_interrupted"}
                and ready.attempts < MAX_RETRIES
            ):
                ready.state = StudioStepStatus.retry_scheduled
                ready.error_code = exc.code
                ready.error_message = exc.message[:500]
                run.state = StudioRunStatus.retry_scheduled
                run.next_attempt_at = datetime.now(UTC) + timedelta(seconds=2**ready.attempts)
                db.commit()
                return run
            ready.state = StudioStepStatus.failed
            ready.error_code = exc.code
            ready.error_message = exc.message[:500]
            ready.finished_at = datetime.now(UTC)
            return _fail_run(db, run, exc.code, exc.message)
        if output is _AWAITING:
            db.commit()
            return run
        bounded_output = _bounded(output)
        if not isinstance(bounded_output, dict):
            return _fail_run(
                db, run, "invalid_step_output", "A workflow step returned invalid output"
            )
        ready.output = bounded_output
        ready.state = StudioStepStatus.succeeded
        ready.finished_at = datetime.now(UTC)
        ready.lease_owner = None
        ready.lease_until = None
        db.commit()
        outputs[node.id] = ready.output or {}
        if "selected_handle" in bounded_output:
            _skip_unselected_branch(
                db, run.id, compiled, node.id, str(bounded_output["selected_handle"])
            )
        if node.type == "stop":
            return _succeed_run(db, run, stopped=True)
    return _fail_run(
        db, run, "step_limit_exceeded", "The workflow exceeded its execution step limit"
    )


_AWAITING = object()


def _ready_step(
    compiled: CompiledGraph, steps: list[AutomationStudioStep]
) -> AutomationStudioStep | None:
    by_id = {step.node_id: step for step in steps}
    for node_id in compiled.order:
        step = by_id[node_id]
        if step.state not in {StudioStepStatus.pending, StudioStepStatus.retry_scheduled}:
            continue
        predecessors = compiled.predecessors.get(node_id, ())
        if all(
            by_id[parent].state in {StudioStepStatus.succeeded, StudioStepStatus.skipped}
            for parent in predecessors
        ):
            if any(by_id[parent].state == StudioStepStatus.skipped for parent in predecessors):
                step.state = StudioStepStatus.skipped
                step.finished_at = datetime.now(UTC)
                continue
            return step
    return None


def _skip_unselected_branch(
    db: Session, run_id: uuid.UUID, compiled: CompiledGraph, node_id: str, selected: str
) -> None:
    chosen = {
        target for handle, target in compiled.successors.get(node_id, ()) if handle == selected
    }
    skipped = {
        target for handle, target in compiled.successors.get(node_id, ()) if handle != selected
    }
    queue = deque(skipped)
    while queue:
        current = queue.popleft()
        if current in chosen:
            continue
        step = db.scalar(
            select(AutomationStudioStep).where(
                AutomationStudioStep.run_id == run_id, AutomationStudioStep.node_id == current
            )
        )
        if step is not None and step.state == StudioStepStatus.pending:
            step.state = StudioStepStatus.skipped
            step.finished_at = datetime.now(UTC)
        queue.extend(target for _, target in compiled.successors.get(current, ()))
    db.flush()


def _execute_node(
    db: Session,
    run: AutomationStudioRun,
    step: AutomationStudioStep,
    node: GraphNode,
    compiled: CompiledGraph,
    outputs: dict[str, dict[str, Any]],
) -> dict[str, Any] | object:
    config = node.config
    if node.type in {
        "manual_trigger",
        "new_inquiry",
        "new_lead",
        "lead_state_change",
        "scheduled",
        "intelligence_insight",
    }:
        bounded_input = _bounded(run.trigger_input)
        return bounded_input if isinstance(bounded_input, dict) else {}
    if node.type in {"condition", "branch"}:
        value = _resolve_field(db, run, str(config.get("field")), outputs)
        expected = _resolve_value(db, run, config.get("value"), outputs)
        result = _compare(value, str(config.get("operator")), expected)
        return {
            "result": result,
            "selected_handle": ("true" if node.type == "condition" else "yes")
            if result
            else ("false" if node.type == "condition" else "no"),
        }
    if node.type == "human_approval":
        next_nodes = compiled.successors.get(node.id, ())
        if len(next_nodes) != 1:
            raise AppError(422, "approval_binding_invalid", "Approval has no unique operation")
        target_id = next_nodes[0][1]
        target = next(item for item in compiled.graph.nodes if item.id == target_id)
        payload = _approval_payload(db, run, step, target, outputs)
        actor = _approval_actor(db, run)
        approval = Approval(
            organization_id=run.organization_id,
            run_id=None,
            automation_run_id=run.id,
            requested_by=actor,
            action_type=ActionType.create_task
            if target.type == "create_task"
            else ActionType.update_lead,
            position=_approval_position(db, run.id, step.ordinal),
            payload=payload,
            payload_hash=payload_hash(payload),
            origin=_run_origin(db, run),
            status=ApprovalStatus.pending,
            expires_at=datetime.now(UTC) + timedelta(hours=get_settings().approval_ttl_hours),
        )
        db.add(approval)
        db.flush()
        run.approval_id = approval.id
        run.state = StudioRunStatus.awaiting_approval
        step.state = StudioStepStatus.awaiting_approval
        step.approval_id = approval.id
        step.output = {"approval_id": str(approval.id), "operation": payload["operation"]}
        return _AWAITING
    if node.type in {"end", "stop", "failure_handler"}:
        return {"status": "stopped" if node.type == "stop" else "completed"}
    if node.type == "create_task":
        predecessors = compiled.predecessors.get(node.id, ())
        if any(
            item.id in predecessors and item.type == "human_approval"
            for item in compiled.graph.nodes
        ):
            raise AppError(409, "approval_required", "This task must execute through its approval")
        return _create_studio_task(db, run, step, _task_arguments(db, run, config, outputs))
    if node.type in {"update_lead", "assign_owner"}:
        raise AppError(409, "approval_required", "This operation must execute through its approval")
    if node.type == "classify_inquiry":
        inquiry = _resolve_inquiry(db, run)
        text = f"{inquiry.subject} {inquiry.body}".lower()
        category = (
            "support" if any(word in text for word in ("help", "issue", "problem")) else "sales"
        )
        return {
            "category": category,
            "taxonomy": config.get("taxonomy", "default"),
            "inquiry_id": str(inquiry.id),
        }
    if node.type == "score_lead":
        lead = _resolve_lead(db, run)
        score = 30
        score += 25 if lead.contact_id else 0
        score += 20 if lead.company_id else 0
        score += min(20, len(lead.notes or "") // 100)
        return {
            "score": min(score, 100),
            "lead_id": str(lead.id),
            "method": "deterministic_record_rules",
        }
    if node.type == "draft_follow_up":
        lead = _resolve_lead(db, run)
        return {
            "lead_id": str(lead.id),
            "draft": f"Follow up with {lead.title}.",
            "tone": config.get("tone", "professional"),
        }
    if node.type == "draft_email":
        return {
            "subject": str(config["subject"])[:200],
            "body": str(config["body"])[:4000],
            "delivery": "disabled",
        }
    if node.type == "draft_notification":
        return {"message": str(config["message"])[:4000], "delivery": "internal_draft"}
    raise AppError(422, "unsupported_node", f"Node type '{node.type}' is not executable")


def _approval_position(db: Session, run_id: uuid.UUID, ordinal: int) -> int:
    latest = db.scalar(
        select(func.max(Approval.position)).where(Approval.automation_run_id == run_id)
    )
    return ordinal if latest is None else max(ordinal, latest + 1)


def _approval_payload(
    db: Session,
    run: AutomationStudioRun,
    step: AutomationStudioStep,
    node: GraphNode,
    outputs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    binding = {
        "automation_run_id": str(run.id),
        "step_id": str(step.id),
        "node_id": node.id,
        "operation": node.type,
    }
    if node.type == "create_task":
        return {**binding, "arguments": _task_arguments(db, run, node.config, outputs)}
    if node.type not in {"update_lead", "assign_owner"}:
        raise AppError(
            422,
            "approval_binding_invalid",
            "This approval boundary is not bound to a supported operation",
        )
    lead_reference = node.config.get("lead_id") or run.trigger_input.get("lead_id")
    if lead_reference is None and run.trigger_input.get("inquiry_id"):
        lead_reference = str(_resolve_inquiry(db, run).lead_id or "")
    lead_id = _resolve_record_id(db, run, lead_reference, outputs, required=True, verify_lead=True)
    if node.type == "assign_owner":
        owner_id = _resolve_record_id(db, run, node.config.get("owner_id"), outputs, required=True)
        _ensure_member(db, run.organization_id, owner_id)
        arguments = {"lead_id": str(lead_id), "owner_user_id": str(owner_id)}
    else:
        field = str(node.config.get("field"))
        value = _resolve_value(db, run, node.config.get("value"), outputs)
        if field == "owner_user_id":
            if not isinstance(value, str):
                raise AppError(
                    422, "invalid_operation", "Owner assignment must name an organization member"
                )
            value = str(uuid.UUID(value))
            _ensure_member(db, run.organization_id, uuid.UUID(value))
        arguments = {"lead_id": str(lead_id), "field": field, "value": _bounded(value)}
    return {**binding, "arguments": arguments}


def _task_arguments(
    db: Session,
    run: AutomationStudioRun,
    config: dict[str, Any],
    outputs: dict[str, dict[str, Any]],
) -> dict[str, str | None]:
    lead_id = _resolve_record_id(
        db, run, config.get("lead_id"), outputs, required=False, verify_lead=True
    )
    assignee = _resolve_record_id(db, run, config.get("assignee_user_id"), outputs, required=False)
    if assignee is not None:
        _ensure_member(db, run.organization_id, assignee)
    described = str(config.get("description") or "").strip()[:4000]
    return {
        # Left out when empty, so approvals raised before descriptions were applied still match.
        **({"description": described} if described else {}),
        "lead_id": str(lead_id) if lead_id else None,
        "assignee_user_id": str(assignee) if assignee else None,
        "title": str(config["title"])[:200],
        "priority": str(config.get("priority", "normal")),
        "due_in_seconds": config.get("due_in_seconds"),
    }


def _create_studio_task(
    db: Session, run: AutomationStudioRun, step: AutomationStudioStep, arguments: dict[str, Any]
) -> dict[str, Any]:
    marker = f"{STUDIO_TASK_MARKER}{step.idempotency_key}"
    existing = db.scalar(
        select(WorkflowTask).where(
            WorkflowTask.organization_id == run.organization_id,
            WorkflowTask.source == "automation_studio",
            WorkflowTask.description.endswith(marker, autoescape=True),
        )
    )
    if existing is not None:
        return {"task_id": str(existing.id), "idempotent": True}
    lead_id = _resolve_record_id(
        db, run, arguments["lead_id"], {}, required=False, verify_lead=True
    )
    assignee = _resolve_record_id(db, run, arguments["assignee_user_id"], {}, required=False)
    if assignee is not None:
        _ensure_member(db, run.organization_id, assignee)
    task = WorkflowTask(
        organization_id=run.organization_id,
        lead_id=lead_id,
        title=arguments["title"],
        description="\n\n".join(filter(None, [arguments.get("description"), marker])),
        assignee_user_id=assignee,
        priority=arguments["priority"],
        source="automation_studio",
    )
    due = arguments.get("due_in_seconds")
    if isinstance(due, int):
        task.due_at = datetime.now(UTC) + timedelta(seconds=due)
    db.add(task)
    db.flush()
    return {"task_id": str(task.id), "lead_id": str(lead_id) if lead_id else None}


def lock_approval_run(db: Session, approval: Approval) -> AutomationStudioRun:
    run = db.scalar(
        select(AutomationStudioRun)
        .where(
            AutomationStudioRun.id == approval.automation_run_id,
            AutomationStudioRun.organization_id == approval.organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if run is None:
        raise AppError(404, "not_found", "Automation run not found")
    return run


def close_run_for_unusable_approval(
    db: Session, approval: Approval, code: str, message: str
) -> None:
    """End a run whose current approval can no longer authorize its operation.

    The caller commits. The bound operation stays unexecuted, and the run leaves
    ``awaiting_approval`` so it does not wait on a decision that cannot be made.
    """
    run = lock_approval_run(db, approval)
    if run.state != StudioRunStatus.awaiting_approval or run.approval_id != approval.id:
        return
    now = datetime.now(UTC)
    run.state = StudioRunStatus.failed
    run.error_code = code
    run.error_message = message[:500]
    run.finished_at = now
    step = _approval_step(db, run.id, approval.id)
    if step is not None:
        step.state = StudioStepStatus.failed
        step.finished_at = now


def resume_approval(
    db: Session, organization_id: uuid.UUID, approval_id: uuid.UUID
) -> AutomationStudioRun:
    approval = db.scalar(
        select(Approval)
        .where(
            Approval.id == approval_id,
            Approval.organization_id == organization_id,
            Approval.automation_run_id.is_not(None),
        )
        .with_for_update()
    )
    if approval is None or approval.automation_run_id is None:
        raise AppError(404, "not_found", "Automation approval not found")
    run = lock_approval_run(db, approval)
    if run.cancellation_requested_at is not None or run.state == StudioRunStatus.cancelled:
        raise AppError(409, "automation_cancelled", "This automation run was cancelled")
    if approval.status == ApprovalStatus.executed:
        return run
    if run.state != StudioRunStatus.awaiting_approval or run.approval_id != approval.id:
        raise AppError(409, "approval_not_current", "This approval is not the current run boundary")
    if payload_hash(approval.payload) != approval.payload_hash:
        approval.status = ApprovalStatus.failed
        run.state = StudioRunStatus.failed
        run.error_code = "approval_invalid"
        run.error_message = "The approved operation changed before execution."
        run.finished_at = datetime.now(UTC)
        db.commit()
        raise AppError(409, "approval_invalid", "The approved operation changed before execution")
    if approval.status == ApprovalStatus.rejected:
        run.state = StudioRunStatus.rejected
        run.error_code = "approval_rejected"
        run.finished_at = datetime.now(UTC)
        step = _approval_step(db, run.id, approval.id)
        if step is not None:
            step.state = StudioStepStatus.skipped
            step.finished_at = datetime.now(UTC)
        db.commit()
        return run
    if approval.status not in {ApprovalStatus.approved, ApprovalStatus.executed}:
        return run
    target_step = db.scalar(
        select(AutomationStudioStep).where(
            AutomationStudioStep.run_id == run.id,
            AutomationStudioStep.organization_id == run.organization_id,
            AutomationStudioStep.node_id == str(approval.payload.get("node_id", "")),
        )
    )
    try:
        if target_step is None or target_step.state != StudioStepStatus.pending:
            raise AppError(409, "approval_binding_invalid", "The approved operation is not pending")
        with db.begin_nested():
            result = _execute_approved_operation(db, run, approval, target_step)
    except AppError as exc:
        boundary = _approval_step(db, run.id, approval.id)
        if boundary is not None:
            boundary.state = StudioStepStatus.failed
            boundary.error_code = exc.code
            boundary.error_message = exc.message[:500]
            boundary.finished_at = datetime.now(UTC)
        approval.status = ApprovalStatus.failed
        approval.execution_error = exc.message[:500]
        run.state = StudioRunStatus.failed
        run.error_code = exc.code
        run.error_message = exc.message[:500]
        run.finished_at = datetime.now(UTC)
        db.commit()
        raise
    approval.status = ApprovalStatus.executed
    approval.executed_at = datetime.now(UTC)
    approval.execution_result = result
    step = _approval_step(db, run.id, approval.id)
    if step is not None:
        step.state = StudioStepStatus.succeeded
        step.finished_at = datetime.now(UTC)
        step.output = {
            "approval_id": str(approval.id),
            "status": "approved",
            "operation": approval.payload.get("operation"),
            **result,
        }
    target_step.state = StudioStepStatus.succeeded
    target_step.output = result
    target_step.started_at = target_step.started_at or datetime.now(UTC)
    target_step.finished_at = datetime.now(UTC)
    run.approval_id = None
    # Queued, so the claim in execute_run (or the worker, after a crash) picks it up.
    run.state = StudioRunStatus.queued
    run.next_attempt_at = None
    db.commit()
    return execute_run(db, run.id, worker_id="approval-resume")


def _execute_approved_operation(
    db: Session, run: AutomationStudioRun, approval: Approval, target: AutomationStudioStep
) -> dict[str, Any]:
    args = approval.payload.get("arguments")
    operation = approval.payload.get("operation")
    if (
        not isinstance(args, dict)
        or operation != target.node_type
        or operation not in {"create_task", "update_lead", "assign_owner"}
    ):
        raise AppError(
            422, "approval_binding_invalid", "The approval is not bound to a supported operation"
        )
    if operation == "create_task":
        return _create_studio_task(db, run, target, args)
    lead_id = uuid.UUID(str(args["lead_id"]))
    lead = crm.get_lead(db, run.organization_id, lead_id, lock=True)
    if operation == "assign_owner":
        owner_id = uuid.UUID(str(args["owner_user_id"]))
        _ensure_member(db, run.organization_id, owner_id)
        crm.update_lead(db, run.organization_id, lead.id, {"owner_user_id": owner_id}, commit=False)
        return {"lead_id": str(lead.id), "owner_user_id": str(owner_id)}
    else:
        field = str(args["field"])
        value = args.get("value")
        if field == "status":
            value = LeadStatus(str(value))
        elif field == "owner_user_id":
            value = uuid.UUID(str(value))
            _ensure_member(db, run.organization_id, value)
        crm.update_lead(db, run.organization_id, lead.id, {field: value}, commit=False)
        result = {
            "lead_id": str(lead.id),
            field: str(value.value if isinstance(value, LeadStatus) else value),
        }
    db.flush()
    return result


def _approval_step(
    db: Session, run_id: uuid.UUID, approval_id: uuid.UUID
) -> AutomationStudioStep | None:
    return db.scalar(
        select(AutomationStudioStep).where(
            AutomationStudioStep.run_id == run_id,
            AutomationStudioStep.approval_id == approval_id,
        )
    )


def cancel_run(
    db: Session, organization_id: uuid.UUID, run_id: uuid.UUID, actor_user_id: uuid.UUID
) -> AutomationStudioRun:
    snapshot = _owned_run(db, organization_id, run_id)
    approval = None
    if snapshot.approval_id is not None:
        # Decisions take the approval lock before the run lock.
        approval = db.scalar(
            select(Approval)
            .where(Approval.organization_id == organization_id, Approval.id == snapshot.approval_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    run = _owned_run(db, organization_id, run_id, lock=True)
    if run.state in {
        StudioRunStatus.succeeded,
        StudioRunStatus.failed,
        StudioRunStatus.rejected,
        StudioRunStatus.cancelled,
    }:
        return run
    run.cancellation_requested_at = datetime.now(UTC)
    run.error_code = "cancelled_by_user"
    run.error_message = f"Cancelled by {actor_user_id}."
    if run.state in {
        StudioRunStatus.queued,
        StudioRunStatus.retry_scheduled,
        StudioRunStatus.awaiting_approval,
    }:
        if (
            approval is not None
            and approval.id == run.approval_id
            and approval.status in {ApprovalStatus.pending, ApprovalStatus.approved}
        ):
            approval.status = ApprovalStatus.expired
            approval.execution_error = "The automation run was cancelled."
        _cancel_run(db, run)
    else:
        db.commit()
    return run


def retry_run(db: Session, organization_id: uuid.UUID, run_id: uuid.UUID) -> AutomationStudioRun:
    run = _owned_run(db, organization_id, run_id, lock=True)
    if run.state != StudioRunStatus.failed:
        raise AppError(409, "invalid_transition", "Only failed runs can be retried")
    failed = db.scalar(
        select(AutomationStudioStep).where(
            AutomationStudioStep.run_id == run.id,
            AutomationStudioStep.state == StudioStepStatus.failed,
        )
    )
    if failed is None or failed.attempts >= MAX_RETRIES:
        raise AppError(409, "retry_exhausted", "This run has no remaining safe retries")
    failed.state = StudioStepStatus.retry_scheduled
    failed.error_code = None
    failed.error_message = None
    run.state = StudioRunStatus.retry_scheduled
    run.next_attempt_at = datetime.now(UTC)
    run.error_code = None
    run.error_message = None
    run.finished_at = None
    db.commit()
    return execute_run(db, run.id, worker_id="retry")


def run_pending(db: Session, *, limit: int = 50, worker_id: str = "automation-process") -> int:
    dispatch_scheduled(db)
    now = datetime.now(UTC)
    ids = list(
        db.scalars(
            select(AutomationStudioRun.id)
            .where(
                AutomationStudioRun.state.in_(
                    [StudioRunStatus.queued, StudioRunStatus.retry_scheduled]
                ),
                (
                    AutomationStudioRun.next_attempt_at.is_(None)
                    | (AutomationStudioRun.next_attempt_at <= now)
                ),
                # Queued work of a suspended workspace waits and must not fill the batch.
                AutomationStudioRun.organization_id.in_(active_organizations()),
            )
            .order_by(AutomationStudioRun.created_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    count = 0
    for run_id in ids:
        count += 1
        try:
            execute_run(db, run_id, worker_id=worker_id)
        except Exception:
            # One broken run must not starve the rest; its lease expires and it is recovered.
            db.rollback()
            logger.exception("studio run %s failed to execute", run_id)
    return count


def recover_runs(db: Session) -> int:
    """Release leases left by a stopped worker without replaying completed steps."""

    now = datetime.now(UTC)
    rows = list(
        db.scalars(
            select(AutomationStudioRun).where(
                AutomationStudioRun.state == StudioRunStatus.running,
                AutomationStudioRun.lease_until.is_not(None),
                AutomationStudioRun.lease_until < now,
            )
        )
    )
    recovered = 0
    for run in rows:
        # An expired lease alone does not show that the worker stopped.
        if not claim_abandoned(db, "studio_run", run.id):
            continue
        db.refresh(run)
        if run.state != StudioRunStatus.running:
            continue
        recovered += 1
        run.lease_owner = None
        run.lease_until = None
        run.error_code = "worker_interrupted"
        run.error_message = "The worker lease expired; completed steps were preserved."
        run.state = StudioRunStatus.retry_scheduled
        run.next_attempt_at = now
        for step in db.scalars(
            select(AutomationStudioStep).where(
                AutomationStudioStep.run_id == run.id,
                AutomationStudioStep.state == StudioStepStatus.running,
            )
        ):
            step.lease_owner = None
            step.lease_until = None
            step.error_code = "worker_interrupted"
            step.error_message = run.error_message
            if step.attempts < MAX_RETRIES:
                step.state = StudioStepStatus.retry_scheduled
            else:
                step.state = StudioStepStatus.failed
                step.finished_at = now
                run.state = StudioRunStatus.failed
                run.finished_at = now
                run.next_attempt_at = None
    db.commit()  # also releases the recovery locks
    return recovered


def list_runs(
    db: Session,
    organization_id: uuid.UUID,
    workflow_id: uuid.UUID,
    *,
    page: int,
    page_size: int,
    state: str | None = None,
    trigger_type: str | None = None,
) -> tuple[list[AutomationStudioRun], int]:
    query = select(AutomationStudioRun).where(
        AutomationStudioRun.organization_id == organization_id,
        AutomationStudioRun.workflow_id == workflow_id,
    )
    if state is not None:
        try:
            query = query.where(AutomationStudioRun.state == StudioRunStatus(state))
        except ValueError as exc:
            raise AppError(
                422, "invalid_run_state", "The run state filter is not supported"
            ) from exc
    if trigger_type is not None:
        query = query.where(AutomationStudioRun.trigger_type == trigger_type)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        db.scalars(
            query.order_by(AutomationStudioRun.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return rows, int(total)


def get_run(db: Session, organization_id: uuid.UUID, run_id: uuid.UUID) -> AutomationStudioRun:
    return _owned_run(db, organization_id, run_id)


def step_rows(
    db: Session, organization_id: uuid.UUID, run_id: uuid.UUID
) -> list[AutomationStudioStep]:
    _owned_run(db, organization_id, run_id)
    return list(
        db.scalars(
            select(AutomationStudioStep)
            .where(
                AutomationStudioStep.organization_id == organization_id,
                AutomationStudioStep.run_id == run_id,
            )
            .order_by(AutomationStudioStep.ordinal.asc())
        )
    )


def _owned_run(
    db: Session, organization_id: uuid.UUID, run_id: uuid.UUID, *, lock: bool = False
) -> AutomationStudioRun:
    query = select(AutomationStudioRun).where(
        AutomationStudioRun.id == run_id,
        AutomationStudioRun.organization_id == organization_id,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    run = db.scalar(query)
    if run is None:
        raise AppError(404, "not_found", "Automation run not found")
    return run


def _succeed_run(
    db: Session, run: AutomationStudioRun, *, stopped: bool = False
) -> AutomationStudioRun:
    run.state = StudioRunStatus.succeeded
    run.error_code = "stopped" if stopped else None
    run.error_message = "Workflow stopped safely." if stopped else None
    run.finished_at = datetime.now(UTC)
    run.lease_owner = None
    run.lease_until = None
    db.commit()
    return run


def _fail_run(
    db: Session, run: AutomationStudioRun, code: str, message: str
) -> AutomationStudioRun:
    run.state = StudioRunStatus.failed
    run.error_code = code
    run.error_message = message[:500]
    run.finished_at = datetime.now(UTC)
    run.lease_owner = None
    run.lease_until = None
    db.commit()
    return run


def _cancel_run(db: Session, run: AutomationStudioRun) -> AutomationStudioRun:
    run.state = StudioRunStatus.cancelled
    run.finished_at = datetime.now(UTC)
    run.lease_owner = None
    run.lease_until = None
    for step in db.scalars(
        select(AutomationStudioStep).where(
            AutomationStudioStep.run_id == run.id,
            AutomationStudioStep.state.in_(
                [
                    StudioStepStatus.pending,
                    StudioStepStatus.retry_scheduled,
                    StudioStepStatus.awaiting_approval,
                ]
            ),
        )
    ):
        step.state = StudioStepStatus.cancelled
        step.finished_at = datetime.now(UTC)
    db.commit()
    return run


def _trigger_matches(node: GraphNode, payload: dict[str, Any]) -> bool:
    if node.type == "lead_state_change":
        # Templates may constrain only the destination state. Unset filters do not match.
        if "from_state" in node.config and payload.get("previous_status") != node.config.get(
            "from_state"
        ):
            return False
        if "to_state" in node.config and payload.get("new_status") != node.config.get("to_state"):
            return False
        return True
    if node.type == "intelligence_insight":
        if node.config.get("detector_id"):
            return payload.get("detector_id") == node.config.get("detector_id")
        if node.config.get("category"):
            return payload.get("category") == node.config.get("category")
        return True
    return True


def _resolve_lead(db: Session, run: AutomationStudioRun) -> Lead:
    raw = run.trigger_input.get("lead_id")
    if not raw and run.trigger_input.get("inquiry_id"):
        inquiry = _resolve_inquiry(db, run)
        raw = inquiry.lead_id
    if not raw:
        raise AppError(422, "lead_required", "This workflow requires an authorized lead reference")
    try:
        return crm.get_lead(db, run.organization_id, uuid.UUID(str(raw)))
    except ValueError as exc:
        raise AppError(422, "invalid_lead_reference", "The lead reference is invalid") from exc


def _resolve_inquiry(db: Session, run: AutomationStudioRun) -> Inquiry:
    raw = run.trigger_input.get("inquiry_id")
    if not raw:
        raise AppError(
            422, "inquiry_required", "This workflow requires an authorized inquiry reference"
        )
    try:
        inquiry = crm.get_inquiry(db, run.organization_id, uuid.UUID(str(raw)))
    except ValueError as exc:
        raise AppError(
            422, "invalid_inquiry_reference", "The inquiry reference is invalid"
        ) from exc
    return inquiry


def _resolve_record_id(
    db: Session,
    run: AutomationStudioRun,
    value: Any,
    outputs: dict[str, dict[str, Any]],
    *,
    required: bool,
    verify_lead: bool = False,
) -> uuid.UUID | None:
    resolved = _resolve_value(db, run, value, outputs)
    if resolved is None and not required:
        return None
    try:
        parsed = uuid.UUID(str(resolved))
    except (ValueError, TypeError) as exc:
        raise AppError(
            422, "invalid_record_reference", "The business record reference is invalid"
        ) from exc
    if (
        verify_lead
        and db.scalar(
            select(Lead.id).where(Lead.id == parsed, Lead.organization_id == run.organization_id)
        )
        is None
    ):
        raise AppError(
            404, "record_not_found", "The referenced business record is not in this organization"
        )
    return parsed


def _resolve_value(
    db: Session, run: AutomationStudioRun, value: Any, outputs: dict[str, dict[str, Any]]
) -> Any:
    if not isinstance(value, str) or not value.startswith("$"):
        return value
    parts = value[1:].split(".")
    if parts[0] == "trigger":
        current: Any = run.trigger_input
        parts = parts[1:]
    elif parts[0] == "input":
        current = run.trigger_input
        parts = parts[1:]
    elif parts[0] == "node" and len(parts) >= 3 and parts[2] == "output":
        current = outputs.get(parts[1], {})
        parts = parts[3:]
    elif parts[0] == "lead":
        current = _lead_context(db, run)
        parts = parts[1:]
    elif parts[0] == "inquiry":
        current = _inquiry_context(db, run)
        parts = parts[1:]
    else:
        raise AppError(422, "invalid_reference", "The data reference is not supported")
    for part in parts:
        if not isinstance(current, dict) or part not in current:
            raise AppError(422, "missing_reference", "The data reference is not available")
        current = current[part]
    return current


def _resolve_field(
    db: Session, run: AutomationStudioRun, field: str, outputs: dict[str, dict[str, Any]]
) -> Any:
    if field.startswith("$"):
        return _resolve_value(db, run, field, outputs)
    if field.startswith("input."):
        return _resolve_value(db, run, "$" + field, outputs)
    if field.startswith("lead."):
        return _lead_context(db, run).get(field.removeprefix("lead."))
    if field.startswith("inquiry."):
        return _inquiry_context(db, run).get(field.removeprefix("inquiry."))
    if field.startswith("node."):
        return _resolve_value(db, run, "$" + field, outputs)
    raise AppError(422, "invalid_condition_field", "The condition field is not supported")


def _compare(left: Any, operator: str, right: Any) -> bool:
    if operator == "exists":
        return left is not None
    if left is None:
        return operator == "not_equals" and right is not None
    if operator == "equals":
        return bool(left == right)
    if operator == "not_equals":
        return bool(left != right)
    if operator == "contains":
        return isinstance(left, str) and isinstance(right, str) and right in left
    if type(left) is not type(right) and not (
        isinstance(left, (int, float)) and isinstance(right, (int, float))
    ):
        return False
    if operator == "greater_than":
        return bool(left > right)
    if operator == "less_than":
        return bool(left < right)
    return False


def _lead_context(db: Session, run: AutomationStudioRun) -> dict[str, Any]:
    lead = _resolve_lead(db, run)
    return {
        "id": str(lead.id),
        "status": lead.status.value,
        "title": lead.title,
        "source": lead.source,
        "owner_user_id": str(lead.owner_user_id) if lead.owner_user_id else None,
        "notes": lead.notes,
    }


def _inquiry_context(db: Session, run: AutomationStudioRun) -> dict[str, Any]:
    inquiry = _resolve_inquiry(db, run)
    return {
        "id": str(inquiry.id),
        "subject": inquiry.subject,
        "body": inquiry.body,
        "lead_id": str(inquiry.lead_id) if inquiry.lead_id else None,
    }


def _ensure_member(db: Session, organization_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    if (
        user_id is None
        or db.scalar(
            select(Membership.id)
            .where(
                Membership.organization_id == organization_id,
                Membership.user_id == user_id,
                Membership.role.in_([MembershipRole.admin, MembershipRole.staff]),
                User.is_active.is_(True),
            )
            .join(User, User.id == Membership.user_id)
        )
        is None
    ):
        raise AppError(
            403,
            "unauthorized_reference",
            "The referenced user is not an active organization member",
        )


def _approval_actor(db: Session, run: AutomationStudioRun) -> uuid.UUID:
    if run.initiated_by is not None:
        _ensure_member(db, run.organization_id, run.initiated_by)
        return run.initiated_by
    actor = db.scalar(
        select(Membership.user_id)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.organization_id == run.organization_id,
            Membership.role == MembershipRole.admin,
            User.is_active.is_(True),
        )
        .limit(1)
    )
    if actor is None:
        raise AppError(
            403,
            "automation_principal_unavailable",
            "No active organization administrator can approve this operation",
        )
    return actor


def _run_origin(db: Session, run: AutomationStudioRun) -> Origin:
    raw = run.trigger_input.get("origin")
    try:
        return Origin(str(raw)) if raw else Origin.evaluation
    except ValueError:
        return Origin.evaluation


def _bounded(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _bounded(child) for key, child in list(value.items())[:32]}
    if isinstance(value, list):
        return [_bounded(child) for child in value[:32]]
    if isinstance(value, str):
        return value[:4000]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)[:4000]


def _contains_forbidden_key(value: Any, key: str = "") -> bool:
    lowered = key.lower()
    if any(part in lowered for part in ("secret", "password", "token", "api_key", "private_key")):
        return True
    if isinstance(value, dict):
        return any(_contains_forbidden_key(child, child_key) for child_key, child in value.items())
    if isinstance(value, list):
        return any(_contains_forbidden_key(child, key) for child in value)
    return False
