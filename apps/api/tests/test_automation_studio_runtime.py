import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.domains.approvals import service as approval_service
from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.automation.models import (
    AutomationStudioRun,
    AutomationStudioStep,
    AutomationStudioVersion,
    AutomationStudioWorkflow,
    CalendarBooking,
    EmailMessage,
    StudioRunStatus,
    StudioStepStatus,
    WorkflowTask,
)
from app.domains.automation.runtime import (
    _create_studio_task,
    cancel_run,
    create_run,
    dispatch_event,
    execute_run,
    validate_executable_graph,
)
from app.domains.automation.studio import (
    GraphDefinition,
    GraphEdge,
    GraphNode,
    instantiate_template,
    starter_templates,
)
from app.domains.crm import service as crm
from app.domains.crm.models import Inquiry, LeadStatus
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


@pytest.mark.parametrize("template", starter_templates(), ids=lambda template: template.id)
def test_template_execution_matches_approval_contract(db, template) -> None:
    org = make_organization(db, "Template contract workspace", "template-contract")
    actor = make_user(db, "admin@template-contract.example")
    other_owner = make_user(db, "owner@template-contract.example")
    make_membership(db, actor, org, MembershipRole.admin)
    make_membership(db, other_owner, org, MembershipRole.staff)
    lead = _lead(db, org, actor)
    inquiry = Inquiry(organization_id=org.id, lead_id=lead.id, subject="Quote", body="Storage")
    db.add(inquiry)
    db.commit()
    workflow = _active_workflow(db, org, actor, instantiate_template(template.id))
    run = create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type=template.supported_trigger,
        trigger_input={
            "lead_id": str(lead.id),
            "owner_id": str(other_owner.id),
            "inquiry_id": str(inquiry.id),
        },
        idempotency_key="template-contract",
        authorization_principal="manual_user",
        execute=True,
    )
    requires_decision = template.id in {"lead-approval", "client-onboarding-checklist"}
    if requires_decision:
        assert run.state == StudioRunStatus.awaiting_approval
        assert run.approval_id is not None
        assert db.scalar(select(WorkflowTask)) is None
        assert lead.owner_user_id != other_owner.id
        approval = approval_service.decide(
            db,
            org.id,
            run.approval_id,
            actor.id,
            approved=True,
            note="Verified fixture",
        )
        assert approval.status == ApprovalStatus.executed
        db.refresh(run)
        db.refresh(lead)
        if template.id == "lead-approval":
            assert lead.owner_user_id == other_owner.id
            assert db.scalar(select(WorkflowTask)) is None
        else:
            assert approval.action_type == ActionType.create_task
            task = db.scalars(select(WorkflowTask)).one()
            assert approval.execution_result == {"task_id": str(task.id), "lead_id": None}
    else:
        assert run.approval_id is None
        assert db.scalars(select(WorkflowTask)).one()
    assert run.state == StudioRunStatus.succeeded
    assert db.scalar(select(EmailMessage)) is None
    assert db.scalar(select(CalendarBooking)) is None


@pytest.mark.parametrize("decision", ["approve", "reject", "cancel"])
def test_onboarding_approval_cannot_be_skipped_or_replayed(db, decision) -> None:
    org = make_organization(db, "Onboarding contract workspace", "onboarding-contract")
    actor = make_user(db, "admin@onboarding-contract.example")
    make_membership(db, actor, org, MembershipRole.admin)
    workflow = _active_workflow(db, org, actor, instantiate_template("client-onboarding-checklist"))
    run = create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input={"approved": True},
        idempotency_key="onboarding-fixture",
        authorization_principal="manual_user",
        execute=True,
    )
    approval_id = run.approval_id
    assert approval_id is not None
    assert run.state == StudioRunStatus.awaiting_approval
    approval_service.execute_approved(db, org.id, approval_id)
    assert execute_run(db, run.id, worker_id="replay").state == StudioRunStatus.awaiting_approval
    assert db.scalar(select(WorkflowTask)) is None

    if decision == "cancel":
        assert cancel_run(db, org.id, run.id, actor.id).state == StudioRunStatus.cancelled
        with pytest.raises(AppError, match="cancelled"):
            approval_service.execute_approved(db, org.id, approval_id)
        db.rollback()
    else:
        result = approval_service.decide(
            db,
            org.id,
            approval_id,
            actor.id,
            approved=decision == "approve",
            note=None,
        )
        assert result.status == (
            ApprovalStatus.executed if decision == "approve" else ApprovalStatus.rejected
        )
    with pytest.raises(AppError) as duplicate:
        approval_service.decide(db, org.id, approval_id, actor.id, approved=True, note=None)
    assert duplicate.value.code == "already_decided"
    db.rollback()
    assert len(list(db.scalars(select(WorkflowTask)))) == (1 if decision == "approve" else 0)


def _pending_onboarding(db, slug: str):
    org = make_organization(db, "Onboarding integrity workspace", slug)
    actor = make_user(db, f"admin@{slug}.example")
    make_membership(db, actor, org, MembershipRole.admin)
    workflow = _active_workflow(db, org, actor, instantiate_template("client-onboarding-checklist"))
    run = create_run(
        db,
        org.id,
        workflow.id,
        actor_user_id=actor.id,
        trigger_type="manual_trigger",
        trigger_input={},
        idempotency_key=f"{slug}-run",
        authorization_principal="manual_user",
        execute=True,
    )
    assert run.state == StudioRunStatus.awaiting_approval and run.approval_id is not None
    return org, actor, run


def test_onboarding_task_payload_changed_after_request_is_not_executed(db) -> None:
    org, actor, run = _pending_onboarding(db, "onboarding-integrity")
    approval = db.get(Approval, run.approval_id)
    approval.payload = {**approval.payload, "title": "Substituted task"}
    db.commit()

    with pytest.raises(AppError) as refused:
        approval_service.decide(db, org.id, run.approval_id, actor.id, approved=True, note=None)
    assert refused.value.code == "approval_invalid"
    db.rollback()
    db.refresh(run)
    assert run.state == StudioRunStatus.failed
    assert db.scalar(select(WorkflowTask)) is None


def test_expired_onboarding_approval_ends_the_run_without_a_task(db) -> None:
    org, actor, run = _pending_onboarding(db, "onboarding-expired")
    approval = db.get(Approval, run.approval_id)
    approval.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()

    with pytest.raises(AppError) as expired:
        approval_service.decide(db, org.id, run.approval_id, actor.id, approved=True, note=None)
    assert expired.value.code == "approval_expired"
    db.rollback()
    db.refresh(run)
    assert run.state == StudioRunStatus.failed and run.error_code == "approval_expired"
    assert db.scalar(select(WorkflowTask)) is None


def test_onboarding_approval_cannot_be_decided_from_another_workspace(db) -> None:
    org, actor, run = _pending_onboarding(db, "onboarding-tenant")
    other = make_organization(db, "Other onboarding workspace", "onboarding-other")
    make_membership(db, actor, other, MembershipRole.admin)

    with pytest.raises(AppError) as hidden:
        approval_service.decide(db, other.id, run.approval_id, actor.id, approved=True, note=None)
    assert hidden.value.status_code == 404
    db.rollback()
    with pytest.raises(AppError):
        approval_service.execute_approved(db, other.id, run.approval_id)
    db.rollback()
    db.refresh(run)
    assert run.state == StudioRunStatus.awaiting_approval
    assert db.get(Approval, run.approval_id).status == ApprovalStatus.pending
    assert db.scalar(select(WorkflowTask)) is None


def test_approval_node_cannot_authorize_an_unbound_target() -> None:
    graph = approval_graph(operation="update_lead")
    graph.nodes.insert(2, GraphNode(id="task", type="create_task", config={"title": "Other task"}))
    graph.edges[1].target = "task"
    graph.edges.append(GraphEdge(id="task-update", source="task", target="operation"))
    assert "approval_bypass" in {issue.code for issue in validate_executable_graph(graph)}

    graph.edges[1].target = "end"
    assert "approval_binding_invalid" in {issue.code for issue in validate_executable_graph(graph)}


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


def test_task_description_is_stored_without_exposing_the_duplicate_key(db) -> None:
    org = make_organization(db, "Task Workspace", f"task-{uuid.uuid4().hex[:8]}")
    actor = make_user(db, f"task-{uuid.uuid4().hex[:8]}@example.com")
    make_membership(db, actor, org, MembershipRole.admin)
    for description, expected in (("  Call before Friday.  ", "Call before Friday."), (None, None)):
        graph = linear(task=True)
        extra = {"description": description} if description else {}
        graph.nodes[1].config = {"title": "Review lead", **extra}
        workflow = _active_workflow(db, org, actor, graph)
        run = create_run(
            db,
            org.id,
            workflow.id,
            actor_user_id=actor.id,
            trigger_type="manual_trigger",
            trigger_input={},
            idempotency_key="task-" + uuid.uuid4().hex,
            authorization_principal="manual_user",
            execute=True,
        )
        assert run.state == StudioRunStatus.succeeded
        step = db.scalars(
            select(AutomationStudioStep).where(
                AutomationStudioStep.run_id == run.id, AutomationStudioStep.node_id == "task"
            )
        ).one()
        task = db.get(WorkflowTask, uuid.UUID(step.output["task_id"]))
        assert task.user_description == expected
        assert step.idempotency_key in task.description
        arguments = {"title": "Review lead", "priority": "normal"}
        arguments.update(lead_id=None, assignee_user_id=None)
        repeated = _create_studio_task(db, run, step, arguments)
        assert repeated == {"task_id": str(task.id), "idempotent": True}
