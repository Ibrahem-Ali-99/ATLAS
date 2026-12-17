"""One ordered, paginated view of agent runs, Studio runs and legacy workflow runs.

A run, its steps, its approvals and its delivery attempts stay distinct: each row
here is one run, and the other units are only counted or referenced.
"""

import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CompoundSelect,
    String,
    Subquery,
    and_,
    case,
    cast,
    exists,
    func,
    not_,
    select,
    union_all,
)
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement, literal

from app.domains.agents.models import AgentEvent, AgentRun, RunStatus
from app.domains.approvals.models import Approval, ApprovalStatus, awaiting_decision
from app.domains.automation.models import (
    AutomationStudioRun,
    AutomationStudioStep,
    AutomationStudioVersion,
    AutomationStudioWorkflow,
    ExecutionAttempt,
    ExecutionIntent,
    IntentStatus,
    StudioRunStatus,
    StudioStepStatus,
    WorkflowRun,
    WorkflowStatus,
)
from app.domains.automation.runtime import MAX_RETRIES
from app.domains.crm.models import Inquiry
from app.domains.executions.schemas import (
    DayOutcomes,
    ExecutionDurations,
    ExecutionOut,
    ExecutionPage,
    ExecutionSource,
    ExecutionState,
    ExecutionSummary,
    RecordRef,
    SourceOutcomes,
)

# The first event of the inquiry pipeline; runs without it only carry an approval.
PIPELINE_STEP = "load_inquiry"
RECORD_KEYS = {
    "lead_id": "lead",
    "task_id": "task",
    "email_id": "email",
    "booking_id": "booking",
    "inquiry_id": "inquiry",
}
# Record types the Assistant cites for a run.
RUN_RECORDS = {
    ExecutionSource.agent_run: "agent_run",
    ExecutionSource.action_request: "agent_run",
    ExecutionSource.studio_run: "studio_run",
    ExecutionSource.workflow_run: "workflow_run",
}
TERMINAL = {
    ExecutionState.succeeded,
    ExecutionState.failed,
    ExecutionState.rejected,
    ExecutionState.expired,
    ExecutionState.cancelled,
}


@dataclass(frozen=True)
class ExecutionFilter:
    source: ExecutionSource | None = None
    state: ExecutionState | None = None
    needs_action: bool = False
    workflow_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None
    started_after: datetime | None = None
    # Exclusive upper bound, so adjacent periods never share a run.
    started_before: datetime | None = None
    # Any of these states; combines with ``state``.
    states: tuple[ExecutionState, ...] = ()
    # Studio runs are visible to administrators only.
    include_studio: bool = True


def _has_approval(*statuses: ApprovalStatus) -> ColumnElement[bool]:
    return exists().where(
        Approval.organization_id == AgentRun.organization_id,
        Approval.run_id == AgentRun.id,
        Approval.status.in_(statuses),
    )


def _has_pending(*, decidable: bool) -> ColumnElement[bool]:
    """A stored ``pending`` approval past its deadline has expired."""

    live = awaiting_decision()
    return exists().where(
        Approval.organization_id == AgentRun.organization_id,
        Approval.run_id == AgentRun.id,
        live if decidable else and_(Approval.status == ApprovalStatus.pending, not_(live)),
    )


def _has_intent(status: IntentStatus) -> ColumnElement[bool]:
    return exists().where(
        Approval.organization_id == AgentRun.organization_id,
        Approval.run_id == AgentRun.id,
        ExecutionIntent.approval_id == Approval.id,
        ExecutionIntent.status == status,
    )


def _agent_query(organization_id: uuid.UUID) -> Any:
    state = case(
        (_has_approval(ApprovalStatus.needs_attention), "needs_attention"),
        (AgentRun.status == RunStatus.failed, "failed"),
        (_has_approval(ApprovalStatus.failed), "failed"),
        (AgentRun.status == RunStatus.running, "running"),
        (_has_pending(decidable=True), "awaiting_approval"),
        (_has_intent(IntentStatus.dispatching), "running"),
        (_has_intent(IntentStatus.pending), "queued"),
        (_has_approval(ApprovalStatus.approved), "awaiting_execution"),
        (_has_approval(ApprovalStatus.executed), "succeeded"),
        (_has_approval(ApprovalStatus.rejected), "rejected"),
        (_has_approval(ApprovalStatus.expired), "expired"),
        (_has_pending(decidable=False), "expired"),
        (AgentRun.status == RunStatus.awaiting_approval, "awaiting_approval"),
        else_="succeeded",
    )
    pipeline = exists().where(AgentEvent.run_id == AgentRun.id, AgentEvent.step == PIPELINE_STEP)
    decided = (
        select(func.max(func.coalesce(Approval.executed_at, Approval.decided_at)))
        .where(Approval.organization_id == AgentRun.organization_id, Approval.run_id == AgentRun.id)
        .scalar_subquery()
    )
    return select(
        case((pipeline, "agent_run"), else_="action_request").label("source"),
        AgentRun.id.label("id"),
        state.label("state"),
        cast(AgentRun.status, String).label("source_state"),
        AgentRun.started_at.label("started_at"),
        func.greatest(AgentRun.finished_at, decided).label("finished_at"),
        literal(None, AutomationStudioRun.workflow_id.type).label("workflow_id"),
    ).where(AgentRun.organization_id == organization_id)


def _studio_query(organization_id: uuid.UUID) -> Any:
    source_state = cast(AutomationStudioRun.state, String)
    return select(
        literal("studio_run").label("source"),
        AutomationStudioRun.id.label("id"),
        source_state.label("state"),
        source_state.label("source_state"),
        func.coalesce(AutomationStudioRun.started_at, AutomationStudioRun.created_at).label(
            "started_at"
        ),
        AutomationStudioRun.finished_at.label("finished_at"),
        AutomationStudioRun.workflow_id.label("workflow_id"),
    ).where(AutomationStudioRun.organization_id == organization_id)


def _workflow_query(organization_id: uuid.UUID) -> Any:
    source_state = cast(WorkflowRun.status, String)
    state = case(
        (WorkflowRun.status == WorkflowStatus.pending, "queued"),
        (WorkflowRun.status == WorkflowStatus.dispatching, "running"),
        (WorkflowRun.status == WorkflowStatus.accepted, "delegated"),
        (WorkflowRun.status == WorkflowStatus.completed, "succeeded"),
        else_=source_state,
    )
    return select(
        literal("workflow_run").label("source"),
        WorkflowRun.id.label("id"),
        state.label("state"),
        source_state.label("source_state"),
        WorkflowRun.created_at.label("started_at"),
        WorkflowRun.updated_at.label("finished_at"),
        literal(None, AutomationStudioRun.workflow_id.type).label("workflow_id"),
    ).where(WorkflowRun.organization_id == organization_id)


def _runs(organization_id: uuid.UUID, filters: ExecutionFilter) -> Subquery:
    parts = [_agent_query(organization_id), _workflow_query(organization_id)]
    if filters.include_studio:
        parts.append(_studio_query(organization_id))
    union: CompoundSelect = union_all(*parts)
    return union.subquery("executions")


def _bounds(runs: Subquery, filters: ExecutionFilter) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.started_after is not None:
        conditions.append(runs.c.started_at >= filters.started_after)
    if filters.started_before is not None:
        conditions.append(runs.c.started_at < filters.started_before)
    return conditions


def summarize(
    db: Session, organization_id: uuid.UUID, filters: ExecutionFilter
) -> ExecutionSummary:
    """Outcome totals over the same rows the execution list returns. Uses the period and
    Studio visibility from ``filters``; one run is counted once, never its steps or attempts."""

    runs = _runs(organization_id, filters)
    conditions = _bounds(runs, filters)
    day = func.date_trunc("day", func.timezone("UTC", runs.c.started_at)).label("day")
    grouped = db.execute(
        select(day, runs.c.source, runs.c.state, func.count())
        .where(*conditions)
        .group_by(day, runs.c.source, runs.c.state)
    ).all()
    by_state: Counter[str] = Counter()
    by_source: dict[str, Counter[str]] = defaultdict(Counter)
    days: dict[date, Counter[str]] = defaultdict(Counter)
    for started_day, source, state, count in grouped:
        by_state[state] += count
        by_source[source][state] += count
        outcome = state if state in {"succeeded", "failed", "needs_attention"} else "other"
        days[started_day.date()][outcome] += count
    elapsed = func.extract("epoch", runs.c.finished_at - runs.c.started_at)
    sample, median, average = db.execute(
        select(
            func.count(elapsed),
            func.percentile_cont(0.5).within_group(elapsed),
            func.avg(elapsed),
        ).where(*conditions, runs.c.state.in_(["succeeded", "failed"]))
    ).one()
    completed = by_state["succeeded"] + by_state["failed"]
    return ExecutionSummary(
        studio_included=filters.include_studio,
        total=sum(by_state.values()),
        by_state=dict(by_state),
        by_source=[
            SourceOutcomes(
                source=ExecutionSource(source),
                total=sum(counts.values()),
                succeeded=counts["succeeded"],
                failed=counts["failed"],
                needs_attention=counts["needs_attention"],
                waiting=counts["awaiting_approval"] + counts["awaiting_execution"],
            )
            for source, counts in sorted(by_source.items())
        ],
        success_rate=round(by_state["succeeded"] / completed, 6) if completed else None,
        completed_sample=completed,
        durations=ExecutionDurations(
            sample=sample,
            median_seconds=None if median is None else round(max(float(median), 0.0), 1),
            average_seconds=None if average is None else round(max(float(average), 0.0), 1),
        ),
        trend=[DayOutcomes(day=key, **days[key]) for key in sorted(days)],
    )


def export_rows(
    db: Session, organization_id: uuid.UUID, filters: ExecutionFilter, limit: int = 5000
) -> list[list[str]]:
    runs = _runs(organization_id, filters)
    rows = db.execute(
        select(runs)
        .where(*_bounds(runs, filters))
        .order_by(runs.c.started_at, runs.c.id)
        .limit(limit)
    ).all()
    return [
        [
            row.source,
            row.state,
            row.started_at.isoformat(),
            row.finished_at.isoformat()
            if row.finished_at and ExecutionState(row.state) in TERMINAL
            else "",
        ]
        for row in rows
    ]


def list_executions(
    db: Session,
    organization_id: uuid.UUID,
    filters: ExecutionFilter,
    *,
    page: int,
    page_size: int,
) -> ExecutionPage:
    runs = _runs(organization_id, filters)
    conditions: list[ColumnElement[bool]] = []
    if filters.source is not None:
        conditions.append(runs.c.source == filters.source.value)
    if filters.workflow_id is not None:
        conditions.append(runs.c.workflow_id == filters.workflow_id)
    if filters.run_id is not None:
        conditions.append(runs.c.id == filters.run_id)
    conditions.extend(_bounds(runs, filters))
    state_counts = {
        str(state): int(count)
        for state, count in db.execute(
            select(runs.c.state, func.count()).where(*conditions).group_by(runs.c.state)
        )
    }
    if filters.state is not None:
        conditions.append(runs.c.state == filters.state.value)
    if filters.states:
        conditions.append(runs.c.state.in_([state.value for state in filters.states]))
    if filters.needs_action:
        conditions.append(
            runs.c.state.in_(
                ["awaiting_approval", "awaiting_execution", "failed", "needs_attention"]
            )
        )
    total = db.scalar(select(func.count()).select_from(runs).where(*conditions)) or 0
    rows = db.execute(
        select(runs)
        .where(*conditions)
        .order_by(runs.c.started_at.desc(), runs.c.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return ExecutionPage(
        items=_describe(db, organization_id, rows),
        total=int(total),
        page=page,
        page_size=page_size,
        state_counts=state_counts,
    )


def _describe(db: Session, organization_id: uuid.UUID, rows: Sequence[Any]) -> list[ExecutionOut]:
    agent_ids = [row.id for row in rows if row.source in {"agent_run", "action_request"}]
    studio_ids = [row.id for row in rows if row.source == "studio_run"]
    workflow_ids = [row.id for row in rows if row.source == "workflow_run"]
    details: dict[uuid.UUID, dict[str, Any]] = {}
    details.update(_agent_details(db, organization_id, agent_ids))
    details.update(_studio_details(db, organization_id, studio_ids))
    details.update(_workflow_details(db, organization_id, workflow_ids))
    items: list[ExecutionOut] = []
    for row in rows:
        detail = details[row.id]
        state = ExecutionState(row.state)
        finished = detail.pop("finished_at") if state in TERMINAL else None
        detail.pop("finished_at", None)
        source = ExecutionSource(row.source)
        duration = (finished - row.started_at).total_seconds() if finished else None
        items.append(
            ExecutionOut(
                source=source,
                id=row.id,
                state=state,
                source_state=row.source_state,
                started_at=row.started_at,
                finished_at=finished,
                duration_seconds=max(duration, 0.0) if duration is not None else None,
                recovery=_recovery(source, state, detail.pop("retryable", False)),
                workflow_id=row.workflow_id,
                **detail,
            )
        )
    return items


def _recovery(source: ExecutionSource, state: ExecutionState, retryable: bool) -> list[str]:
    actions: list[str] = []
    if state in {ExecutionState.awaiting_approval, ExecutionState.awaiting_execution}:
        actions.append("review_approval")
    if state == ExecutionState.needs_attention:
        actions.append("investigate")
    if source == ExecutionSource.studio_run:
        if state in {
            ExecutionState.queued,
            ExecutionState.running,
            ExecutionState.awaiting_approval,
            ExecutionState.retry_scheduled,
        }:
            actions.append("cancel")
        if state == ExecutionState.failed and retryable:
            actions.append("retry")
    return actions


def _records(payloads: Sequence[dict[str, Any] | None]) -> list[RecordRef]:
    found: dict[tuple[str, uuid.UUID], RecordRef] = {}
    for payload in payloads:
        for key, kind in RECORD_KEYS.items():
            try:
                record_id = uuid.UUID(str((payload or {}).get(key)))
            except ValueError:
                continue
            found[(kind, record_id)] = RecordRef(type=kind, id=record_id)
    return list(found.values())


def _words(value: str) -> str:
    return value.replace("_", " ").capitalize()


def _agent_details(
    db: Session, organization_id: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    if not ids:
        return {}
    runs = db.execute(
        select(AgentRun, Inquiry.subject)
        .join(Inquiry, Inquiry.id == AgentRun.inquiry_id)
        .where(AgentRun.organization_id == organization_id, AgentRun.id.in_(ids))
    ).all()
    approvals: dict[uuid.UUID, list[Approval]] = defaultdict(list)
    for approval in db.scalars(
        select(Approval)
        .where(Approval.organization_id == organization_id, Approval.run_id.in_(ids))
        .order_by(Approval.position, Approval.id)
    ):
        if approval.run_id is not None:
            approvals[approval.run_id].append(approval)
    steps: dict[uuid.UUID, str] = {}
    pipeline: set[uuid.UUID] = set()
    for run_id, step in db.execute(
        select(AgentEvent.run_id, AgentEvent.step)
        .where(AgentEvent.organization_id == organization_id, AgentEvent.run_id.in_(ids))
        .order_by(AgentEvent.created_at, AgentEvent.id)
    ):
        steps[run_id] = step
        if step == PIPELINE_STEP:
            pipeline.add(run_id)
    counted = db.execute(
        select(Approval.run_id, func.count(ExecutionAttempt.id))
        .join(ExecutionIntent, ExecutionIntent.approval_id == Approval.id)
        .join(ExecutionAttempt, ExecutionAttempt.intent_id == ExecutionIntent.id)
        .where(Approval.organization_id == organization_id, Approval.run_id.in_(ids))
        .group_by(Approval.run_id)
    )
    attempts = {run_id: count for run_id, count in counted}
    result: dict[uuid.UUID, dict[str, Any]] = {}
    for run, subject in runs:
        own = approvals[run.id]
        problem = next((item for item in own if item.execution_error), None)
        requested = _words(str(own[0].action_type)) if own else "Requested action"
        is_pipeline = run.id in pipeline
        decided = [item.executed_at or item.decided_at for item in own]
        finished = max([stamp for stamp in [run.finished_at, *decided] if stamp], default=None)
        result[run.id] = {
            "title": f"{'Inquiry agent' if is_pipeline else requested}: {subject}",
            "trigger": "inquiry" if is_pipeline else "requested_action",
            "finished_at": finished,
            "current_step": _words(steps[run.id]) if run.id in steps else None,
            "steps_done": None,
            "steps_total": None,
            "attempts": attempts.get(run.id, 0),
            "approval_ids": [item.id for item in own],
            "failure_code": run.error_code or (str(problem.status) if problem else None),
            "failure_message": run.error_message or (problem.execution_error if problem else None),
            "records": _records([item.execution_result for item in own]),
            "version": None,
        }
    return result


def _studio_details(
    db: Session, organization_id: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    if not ids:
        return {}
    runs = db.execute(
        select(AutomationStudioRun, AutomationStudioWorkflow.name, AutomationStudioVersion)
        .join(
            AutomationStudioWorkflow,
            AutomationStudioWorkflow.id == AutomationStudioRun.workflow_id,
        )
        .join(AutomationStudioVersion, AutomationStudioVersion.id == AutomationStudioRun.version_id)
        .where(
            AutomationStudioRun.organization_id == organization_id,
            AutomationStudioRun.id.in_(ids),
        )
    ).all()
    steps: dict[uuid.UUID, list[AutomationStudioStep]] = defaultdict(list)
    for step in db.scalars(
        select(AutomationStudioStep)
        .where(
            AutomationStudioStep.organization_id == organization_id,
            AutomationStudioStep.run_id.in_(ids),
        )
        .order_by(AutomationStudioStep.ordinal)
    ):
        steps[step.run_id].append(step)
    result: dict[uuid.UUID, dict[str, Any]] = {}
    for run, name, version in runs:
        own = steps[run.id]
        labels = {
            node["id"]: node.get("label") or _words(node["type"])
            for node in version.definition.get("nodes", [])
        }
        failed = next((item for item in own if item.state == StudioStepStatus.failed), None)
        open_step = next(
            (
                item
                for item in own
                if item.state
                in {
                    StudioStepStatus.running,
                    StudioStepStatus.awaiting_approval,
                    StudioStepStatus.retry_scheduled,
                    StudioStepStatus.failed,
                }
            ),
            None,
        )
        failed_run = run.state == StudioRunStatus.failed
        result[run.id] = {
            "title": name,
            "trigger": run.trigger_type,
            "finished_at": run.finished_at,
            "current_step": labels.get(open_step.node_id) if open_step else None,
            "steps_done": sum(item.state == StudioStepStatus.succeeded for item in own),
            "steps_total": len(own),
            "attempts": sum(item.attempts for item in own),
            "approval_ids": [item.approval_id for item in own if item.approval_id],
            "failure_code": run.error_code if failed_run else None,
            "failure_message": run.error_message if failed_run else None,
            "records": _records([run.trigger_input, *(item.output for item in own)]),
            "version": version.version,
            "retryable": failed is not None and failed.attempts < MAX_RETRIES,
        }
    return result


def _workflow_details(
    db: Session, organization_id: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    if not ids:
        return {}
    result: dict[uuid.UUID, dict[str, Any]] = {}
    for run in db.scalars(
        select(WorkflowRun).where(
            WorkflowRun.organization_id == organization_id, WorkflowRun.id.in_(ids)
        )
    ):
        result[run.id] = {
            "title": _words(str(run.kind)),
            "trigger": str(run.kind),
            "finished_at": run.updated_at,
            "current_step": None,
            "steps_done": None,
            "steps_total": None,
            "attempts": run.attempt_count,
            "approval_ids": [],
            "failure_code": str(run.status) if run.last_error else None,
            "failure_message": run.last_error,
            "records": _records([{"lead_id": str(run.lead_id)} if run.lead_id else None]),
            "version": None,
        }
    return result
