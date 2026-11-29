import uuid

import pytest
from sqlalchemy import select

from app.domains.approvals import service as approval_service
from app.domains.automation.models import (
    AutomationStudioRun,
    AutomationStudioStep,
    AutomationStudioVersion,
    AutomationStudioWorkflow,
    StudioRunStatus,
    StudioStepStatus,
    WorkflowTask,
)
from app.domains.automation.runtime import (
    create_run,
    dispatch_event,
    validate_executable_graph,
)
from app.domains.automation.studio import GraphDefinition, GraphEdge, GraphNode
from app.domains.crm import service as crm
from app.domains.crm.models import LeadStatus
from app.domains.identity.models import MembershipRole
from tests.factories import make_membership, make_organization, make_user


def g(*nodes: GraphNode, edges: list[GraphEdge]) -> GraphDefinition:
    return GraphDefinition(nodes=list(nodes), edges=edges)


def linear(*, task: bool = False) -> GraphDefinition:
    nodes = [GraphNode(id="trigger", type="manual_trigger")]
    edges = []
    if task:
        nodes.append(GraphNode(id="task", type="create_task", config={"title": "Review lead"}))
        edges.append(GraphEdge(id="a", source="trigger", target="task"))
        previous = "task"
    else:
        previous = "trigger"
    nodes.append(GraphNode(id="end", type="end"))
    edges.append(GraphEdge(id="b", source=previous, target="end"))
    return g(*nodes, edges=edges)


def approval_graph(operation: str = "assign_owner") -> GraphDefinition:
    config = (
        {"owner_id": "$input.owner_id"}
        if operation == "assign_owner"
        else {
            "field": "status",
            "value": "qualified",
        }
    )
    return g(
        GraphNode(id="trigger", type="manual_trigger"),
        GraphNode(id="approval", type="human_approval", config={"note": "Review operation"}),
        GraphNode(id="operation", type=operation, config=config),
        GraphNode(id="end", type="end"),
        edges=[
            GraphEdge(id="a", source="trigger", target="approval"),
            GraphEdge(id="b", source="approval", target="operation"),
            GraphEdge(id="c", source="operation", target="end"),
        ],
    )


@pytest.mark.parametrize(
    ("graph", "code"),
    [
        (
            g(GraphNode(id="x", type="manual_trigger"), GraphNode(id="x", type="end"), edges=[]),
            "duplicate_node_id",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="x", source="t", target="e"),
                    GraphEdge(id="x", source="t", target="e"),
                ],
            ),
            "duplicate_edge_id",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="e"),
                    GraphEdge(id="b", source="t", target="e"),
                ],
            ),
            "duplicate_edge",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="t", target="e", source_handle="bad")],
            ),
            "source_handle",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="t", target="e", target_handle="bad")],
            ),
            "target_handle",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="e", target="t")],
            ),
            "incoming_trigger",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="e", target="t")],
            ),
            "terminal_outgoing",
        ),
        (
            g(
                GraphNode(id="a", type="manual_trigger"),
                GraphNode(id="b", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="x", source="a", target="e")],
            ),
            "one_trigger_required",
        ),
        (g(GraphNode(id="e", type="end"), edges=[]), "one_trigger_required"),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(
                    id="a",
                    type="condition",
                    config={"field": "lead.status", "operator": "equals", "value": "new"},
                ),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="x", source="t", target="a"),
                    GraphEdge(id="y", source="a", target="e", source_handle="true"),
                ],
            ),
            "branch_paths_required",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="a", type="end"),
                GraphNode(id="b", type="end"),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="x", source="t", target="a"),
                    GraphEdge(id="y", source="t", target="b"),
                    GraphEdge(id="z", source="a", target="e"),
                ],
            ),
            "ambiguous_outgoing",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="a", type="end"),
                GraphNode(id="b", type="end"),
                edges=[
                    GraphEdge(id="x", source="t", target="a"),
                    GraphEdge(id="y", source="t", target="b"),
                ],
            ),
            "ambiguous_outgoing",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="a", type="end"),
                GraphNode(id="b", type="end"),
                edges=[
                    GraphEdge(id="x", source="t", target="a"),
                    GraphEdge(id="y", source="t", target="a"),
                    GraphEdge(id="z", source="b", target="a"),
                ],
            ),
            "ambiguous_merge",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="x", type="n8n_workflow", config={"workflow_id": "x"}),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="x"),
                    GraphEdge(id="b", source="x", target="e"),
                ],
            ),
            "unsupported_node",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="x", type="create_task", config={"title": "x", "unexpected": True}),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="x"),
                    GraphEdge(id="b", source="x", target="e"),
                ],
            ),
            "unexpected_config",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="x", type="create_task"),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="x"),
                    GraphEdge(id="b", source="x", target="e"),
                ],
            ),
            "missing_config",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(
                    id="x",
                    type="condition",
                    config={"field": "lead.status", "operator": "nope", "value": "new"},
                ),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="x"),
                    GraphEdge(id="b", source="x", target="e", source_handle="true"),
                ],
            ),
            "invalid_operator",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(
                    id="x",
                    type="condition",
                    config={"field": "lead.password", "operator": "equals", "value": "x"},
                ),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="x"),
                    GraphEdge(id="b", source="x", target="e", source_handle="true"),
                ],
            ),
            "invalid_condition_field",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(
                    id="x",
                    type="condition",
                    config={
                        "field": "$node.missing.output.value",
                        "operator": "equals",
                        "value": "x",
                    },
                ),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="x"),
                    GraphEdge(id="b", source="x", target="e", source_handle="true"),
                ],
            ),
            "invalid_reference",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="x", type="update_lead", config={"field": "password", "value": "x"}),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="x"),
                    GraphEdge(id="b", source="x", target="e"),
                ],
            ),
            "invalid_lead_field",
        ),
        (
            g(
                GraphNode(id="t", type="scheduled", config={"interval_seconds": 1}),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="t", target="e")],
            ),
            "invalid_schedule",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(
                    id="a",
                    type="condition",
                    config={"field": "lead.status", "operator": "equals", "value": "new"},
                ),
                GraphNode(
                    id="b",
                    type="condition",
                    config={"field": "lead.status", "operator": "equals", "value": "new"},
                ),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="a"),
                    GraphEdge(id="b", source="a", target="b", source_handle="true"),
                    GraphEdge(id="c", source="b", target="a", source_handle="true"),
                    GraphEdge(id="d", source="a", target="e", source_handle="false"),
                    GraphEdge(id="e", source="b", target="e", source_handle="false"),
                ],
            ),
            "cycle",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="a", type="end"),
                GraphNode(id="orphan", type="end"),
                edges=[GraphEdge(id="a", source="t", target="a")],
            ),
            "unreachable_node",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(
                    id="update",
                    type="update_lead",
                    config={"field": "status", "value": "qualified"},
                ),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="update"),
                    GraphEdge(id="b", source="update", target="e"),
                ],
            ),
            "approval_bypass",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="approval", type="human_approval"),
                GraphNode(
                    id="update",
                    type="update_lead",
                    config={"field": "status", "value": "qualified"},
                ),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="approval"),
                    GraphEdge(id="b", source="approval", target="update"),
                    GraphEdge(id="c", source="update", target="e"),
                ],
            ),
            "missing_config",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(
                    id="a",
                    type="condition",
                    config={"field": "lead.status", "operator": "equals", "value": True},
                ),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="a"),
                    GraphEdge(id="b", source="a", target="e", source_handle="true"),
                ],
            ),
            "branch_paths_required",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="a", type="create_task", config={"title": "x", "priority": "invalid"}),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="a"),
                    GraphEdge(id="b", source="a", target="e"),
                ],
            ),
            "invalid_priority",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="a", type="create_task", config={"title": "x", "due_in_seconds": -1}),
                GraphNode(id="e", type="end"),
                edges=[
                    GraphEdge(id="a", source="t", target="a"),
                    GraphEdge(id="b", source="a", target="e"),
                ],
            ),
            "invalid_due_interval",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger", config={"api_token": "secret"}),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="t", target="e")],
            ),
            "credential_exposure",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="missing", target="e")],
            ),
            "edge_reference",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="t", target="missing")],
            ),
            "edge_reference",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="t", target="e", source_handle="bad")],
            ),
            "source_handle",
        ),
        (
            g(
                GraphNode(id="t", type="manual_trigger"),
                GraphNode(id="e", type="end"),
                edges=[GraphEdge(id="a", source="t", target="e", target_handle="bad")],
            ),
            "target_handle",
        ),
    ],
)
def test_executable_validator_rejects_unsafe_design(graph: GraphDefinition, code: str) -> None:
    assert any(issue.code == code for issue in validate_executable_graph(graph))


def _active_workflow(db, org, actor, graph: GraphDefinition) -> AutomationStudioWorkflow:
    workflow = AutomationStudioWorkflow(
        organization_id=org.id,
        created_by=actor.id,
        slug=f"runtime-{uuid.uuid4().hex[:8]}",
        name="Runtime workflow",
        status="active",
        graph_schema_version=1,
        draft_version=1,
        published_version=1,
        optimistic_version=1,
    )
    db.add(workflow)
    db.flush()
    version = AutomationStudioVersion(
        workflow_id=workflow.id,
        organization_id=org.id,
        version=1,
        state="executable",
        graph_schema_version=1,
        definition=graph.model_dump(mode="json"),
        validation_summary={"errors": 0, "warnings": 0, "issues": []},
        created_by=actor.id,
    )
    db.add(version)
    db.commit()
    db.refresh(workflow)
    return workflow


def _lead(db, org, actor, *, status: LeadStatus = LeadStatus.new):
    return crm.create_lead(
        db,
        org.id,
        actor.id,
        {"title": "Fictional runtime lead", "status": status, "source": "evaluation"},
    )


def test_manual_linear_run_persists_steps_and_task_idempotently(db) -> None:
    org = make_organization(db, "Runtime Workspace", f"runtime-{uuid.uuid4().hex[:8]}")
    actor = make_user(db, f"runtime-{uuid.uuid4().hex[:8]}@example.com")
    make_membership(db, actor, org, MembershipRole.admin)
    lead = _lead(db, org, actor)
    workflow = _active_workflow(db, org, actor, linear(task=True))
    run = create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input={"lead_id": str(lead.id)},
        idempotency_key="linear-" + uuid.uuid4().hex,
        authorization_principal="manual_user",
        execute=True,
    )
    assert run.state == StudioRunStatus.succeeded
    steps = list(
        db.scalars(
            select(AutomationStudioStep)
            .where(AutomationStudioStep.run_id == run.id)
            .order_by(AutomationStudioStep.ordinal)
        )
    )
    assert [step.state for step in steps] == [StudioStepStatus.succeeded] * 3
    assert (
        db.scalar(
            select(WorkflowTask).where(
                WorkflowTask.organization_id == org.id, WorkflowTask.source == "automation_studio"
            )
        )
        is not None
    )
    replay = create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input={"lead_id": str(lead.id)},
        idempotency_key=run.idempotency_key,
        authorization_principal="manual_user",
        execute=True,
    )
    assert replay.id == run.id
    assert (
        db.scalar(
            select(WorkflowTask.id).where(
                WorkflowTask.organization_id == org.id, WorkflowTask.source == "automation_studio"
            )
        )
        is not None
    )


def test_condition_skips_false_branch_and_completes(db) -> None:
    org = make_organization(db, "Branch Workspace", f"branch-{uuid.uuid4().hex[:8]}")
    actor = make_user(db, f"branch-{uuid.uuid4().hex[:8]}@example.com")
    make_membership(db, actor, org, MembershipRole.admin)
    lead = _lead(db, org, actor)
    graph = g(
        GraphNode(id="trigger", type="manual_trigger"),
        GraphNode(
            id="condition",
            type="condition",
            config={"field": "lead.status", "operator": "equals", "value": "qualified"},
        ),
        GraphNode(id="yes", type="create_task", config={"title": "Qualified follow-up"}),
        GraphNode(id="no", type="stop"),
        GraphNode(id="end", type="end"),
        edges=[
            GraphEdge(id="a", source="trigger", target="condition"),
            GraphEdge(id="b", source="condition", target="yes", source_handle="true"),
            GraphEdge(id="c", source="condition", target="no", source_handle="false"),
            GraphEdge(id="d", source="yes", target="end"),
        ],
    )
    workflow = _active_workflow(db, org, actor, graph)
    run = create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input={"lead_id": str(lead.id)},
        idempotency_key="branch-" + uuid.uuid4().hex,
        authorization_principal="manual_user",
        execute=True,
    )
    states = {
        step.node_id: step.state
        for step in db.scalars(
            select(AutomationStudioStep).where(AutomationStudioStep.run_id == run.id)
        )
    }
    assert run.state == StudioRunStatus.succeeded
    assert states["yes"] == StudioStepStatus.skipped
    assert states["no"] == StudioStepStatus.succeeded


def test_approval_is_bound_and_resume_executes_exact_owner_operation(db) -> None:
    org = make_organization(db, "Approval Workspace", f"approval-{uuid.uuid4().hex[:8]}")
    actor = make_user(db, f"approval-{uuid.uuid4().hex[:8]}@example.com")
    owner = make_user(db, f"owner-{uuid.uuid4().hex[:8]}@example.com")
    make_membership(db, actor, org, MembershipRole.admin)
    make_membership(db, owner, org, MembershipRole.staff)
    lead = _lead(db, org, actor)
    workflow = _active_workflow(db, org, actor, approval_graph())
    run = create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input={"lead_id": str(lead.id), "owner_id": str(owner.id)},
        idempotency_key="approval-" + uuid.uuid4().hex,
        authorization_principal="manual_user",
        execute=True,
    )
    assert run.state == StudioRunStatus.awaiting_approval
    approval_id = run.approval_id
    assert approval_id is not None
    approval = approval_service.decide(
        db, org.id, approval_id, actor.id, approved=True, note="Approved fictional operation"
    )
    db.refresh(run)
    db.refresh(lead)
    assert approval.status == "executed"
    assert run.state == StudioRunStatus.succeeded
    assert lead.owner_user_id == owner.id


def test_rejected_approval_does_not_mutate_lead(db) -> None:
    org = make_organization(db, "Reject Workspace", f"reject-{uuid.uuid4().hex[:8]}")
    actor = make_user(db, f"reject-{uuid.uuid4().hex[:8]}@example.com")
    owner = make_user(db, f"reject-owner-{uuid.uuid4().hex[:8]}@example.com")
    make_membership(db, actor, org, MembershipRole.admin)
    make_membership(db, owner, org, MembershipRole.staff)
    lead = _lead(db, org, actor)
    workflow = _active_workflow(db, org, actor, approval_graph())
    run = create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input={"lead_id": str(lead.id), "owner_id": str(owner.id)},
        idempotency_key="reject-" + uuid.uuid4().hex,
        authorization_principal="manual_user",
        execute=True,
    )
    approval_service.decide(db, org.id, run.approval_id, actor.id, approved=False, note="Rejected")
    db.refresh(run)
    db.refresh(lead)
    assert run.state == StudioRunStatus.rejected
    assert lead.owner_user_id == actor.id


def test_event_dispatch_deduplicates_and_enforces_tenant_scope(db) -> None:
    org = make_organization(db, "Event Workspace", f"event-{uuid.uuid4().hex[:8]}")
    other = make_organization(db, "Other Event Workspace", f"event-other-{uuid.uuid4().hex[:8]}")
    actor = make_user(db, f"event-{uuid.uuid4().hex[:8]}@example.com")
    make_membership(db, actor, org, MembershipRole.admin)
    make_membership(db, actor, other, MembershipRole.admin)
    _active_workflow(db, org, actor, linear())
    payload = {"event_id": "event-1", "origin": "evaluation"}
    first = dispatch_event(
        db, org.id, "manual_trigger", payload, actor_user_id=actor.id, execute=True
    )
    second = dispatch_event(
        db, org.id, "manual_trigger", payload, actor_user_id=actor.id, execute=True
    )
    assert len(first) == len(second) == 1
    assert first[0].id == second[0].id
    assert (
        db.scalar(
            select(AutomationStudioRun).where(AutomationStudioRun.organization_id == other.id)
        )
        is None
    )


def test_cancel_queued_run_is_terminal(db) -> None:
    org = make_organization(db, "Cancel Workspace", f"cancel-{uuid.uuid4().hex[:8]}")
    actor = make_user(db, f"cancel-{uuid.uuid4().hex[:8]}@example.com")
    make_membership(db, actor, org, MembershipRole.admin)
    workflow = _active_workflow(db, org, actor, linear())
    run = create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input={},
        idempotency_key="cancel-" + uuid.uuid4().hex,
        authorization_principal="manual_user",
    )
    from app.domains.automation.runtime import cancel_run

    cancelled = cancel_run(db, org.id, run.id, actor.id)
    assert cancelled.state == StudioRunStatus.cancelled
