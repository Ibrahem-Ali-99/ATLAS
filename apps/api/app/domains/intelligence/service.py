"""Deterministic, tenant-scoped proactive business intelligence.

Detectors read authoritative application records and emit typed candidates. No
provider call is made and no candidate is allowed to manufacture financial
impact, identity, or severity.

Contracts (documented in full in the Phase 4.1 report):

* Severity comes from ``severity.py``: explicit rules over recorded facts, stored with each
  finding so the reason can be shown and tested.
* A detector evaluates at most ``DETECTOR_RECORD_LIMIT`` records per run, worst first. The
  number of records that qualified is always counted, so truncation is visible, and a
  truncated detector never resolves findings it did not evaluate.
* Lifecycle: ``active`` -> ``acknowledged`` | ``dismissed`` -> ``resolved``. Acknowledging
  and dismissing never claim the condition was fixed. ``resolved`` is only ever written by
  detection, when the source condition is verifiably gone. A later reappearance is a
  ``recurred`` event and starts a new active episode.
"""

from __future__ import annotations

import enum
import re
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import structlog
from sqlalchemy import Select, String, Text, and_, case, func, or_, select, text
from sqlalchemy import cast as sql_cast
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.approvals.models import Approval, awaiting_decision
from app.domains.assistant.operations import prepare_operation
from app.domains.assistant.routing import Intent
from app.domains.automation.models import (
    AutomationStudioRun,
    AutomationStudioStep,
    AutomationStudioWorkflow,
    StudioRunStatus,
    StudioStepStatus,
    WorkflowRun,
    WorkflowStatus,
    WorkflowTask,
)
from app.domains.automation.runtime import MAX_RETRIES
from app.domains.crm.metrics import (
    ACTIVE_LEAD_STATUSES,
    open_opportunity_condition,
    overdue_task_conditions,
)
from app.domains.crm.models import Company, Contact, Interaction, Lead, Opportunity
from app.domains.identity.models import Membership, User
from app.domains.inbox.models import InboxConversation, InboxMessage, InboxStatus
from app.domains.intelligence import severity as sev
from app.domains.intelligence.models import (
    DetectionRunStatus,
    Insight,
    InsightCategory,
    InsightDetectionRun,
    InsightDetectorConfig,
    InsightEventType,
    InsightLifecycleEvent,
    InsightSeverity,
    InsightState,
)
from app.domains.intelligence.rules import (
    DETECTOR_RECORD_LIMIT,
    RULES,
    SETTING_BY_KEY,
    SETTINGS,
)
from app.domains.provenance.origin import DataScope, Origin, scope_clause

logger = structlog.get_logger(__name__)

DEFAULT_SETTINGS: dict[str, Any] = {item.key: item.default for item in SETTINGS}
DETECTOR_VERSION = "1.1"
SEVERITY_RANK = {item.value: index for index, item in enumerate(InsightSeverity)}
MAX_CONTRIBUTING_OPPORTUNITIES = 10
MAX_FAILED_STEPS = 5
MIN_CONCENTRATION_OPPORTUNITIES = 3
MIN_CONCENTRATION_CUSTOMERS = 2
LIVE_STATES = (InsightState.active, InsightState.acknowledged)


@dataclass(frozen=True)
class DetectorContext:
    db: Session
    organization_id: uuid.UUID
    now: datetime
    settings: dict[str, Any]
    companies: dict[uuid.UUID, str]
    users: dict[uuid.UUID, str]
    limit: int = DETECTOR_RECORD_LIMIT


@dataclass(frozen=True)
class InsightCandidate:
    detector_id: str
    category: InsightCategory
    severity: InsightSeverity
    title: str
    description: str
    evidence: list[dict[str, Any]]
    affected_entities: list[dict[str, Any]]
    metrics: dict[str, Any]
    currency: str | None
    deduplication_key: str
    suggested_investigation: str
    proposal_type: str | None


@dataclass(frozen=True)
class DetectorResult:
    """What one detector found, and how much of what qualified it looked at."""

    candidates: list[InsightCandidate]
    qualifying: int
    evaluated: int

    @property
    def truncated(self) -> bool:
        return self.qualifying > self.evaluated


@dataclass(frozen=True)
class DetectorSpec:
    detector_id: str
    purpose: str
    category: InsightCategory
    required_data: tuple[str, ...]
    default_settings: dict[str, Any]
    evaluate: Callable[[DetectorContext], DetectorResult]
    required_permission: str


def _sanitise(key: str, value: Any) -> Any:
    """Coerce a stored setting to its declared type and bounds, or fall back to its default."""

    definition = SETTING_BY_KEY[key]
    if definition.choices:
        return value if value in definition.choices else definition.default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return definition.default
    if definition.minimum is not None:
        number = max(number, float(definition.minimum))
    if definition.maximum is not None:
        number = min(number, float(definition.maximum))
    return number if isinstance(definition.default, float) else int(number)


def _settings(db: Session, organization_id: uuid.UUID) -> dict[str, Any]:
    stored: dict[str, Any] = {}
    rows = db.scalars(
        select(InsightDetectorConfig).where(
            InsightDetectorConfig.organization_id == organization_id
        )
    ).all()
    for row in rows:
        if isinstance(row.settings, dict):
            stored.update(row.settings)
    return {
        key: _sanitise(key, stored[key]) if key in stored else default
        for key, default in DEFAULT_SETTINGS.items()
    }


def stalled_threshold_days(db: Session, organization_id: uuid.UUID) -> int:
    """The workspace's configured "stalled opportunity" threshold, in days."""

    return int(_settings(db, organization_id)["stalled_opportunity_days"])


def _context(
    db: Session, organization_id: uuid.UUID, *, limit: int = DETECTOR_RECORD_LIMIT
) -> DetectorContext:
    users = {
        row.id: row.full_name
        for row in db.scalars(
            select(User)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.organization_id == organization_id)
        ).all()
    }
    companies = {
        row.id: row.name
        for row in db.scalars(
            select(Company).where(Company.organization_id == organization_id)
        ).all()
    }
    return DetectorContext(
        db=db,
        organization_id=organization_id,
        now=datetime.now(UTC),
        settings=_settings(db, organization_id),
        companies=companies,
        users=users,
        limit=limit,
    )


def _enum_text(value: object) -> str:
    return str(getattr(value, "value", value))


def _age_days(now: datetime, value: datetime | None) -> float:
    if value is None:
        return 0.0
    return round(max(0.0, (now - _aware(value)).total_seconds() / 86400), 1)


def _age_hours(now: datetime, value: datetime | None) -> float:
    return round(_age_days(now, value) * 24, 1)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _entity(kind: str, record_id: uuid.UUID, label: str, **extra: Any) -> dict[str, Any]:
    return {"type": kind, "id": str(record_id), "label": label, **extra}


def _owner_entity(ctx: DetectorContext, owner_id: uuid.UUID | None) -> dict[str, Any]:
    if owner_id is None:
        return {"type": "owner", "id": None, "label": "Unassigned"}
    return _entity("owner", owner_id, ctx.users.get(owner_id, "Unassigned"))


def _evidence(record_type: str, record_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
    return {"record_type": record_type, "record_id": str(record_id), "fields": fields}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _titles(
    ctx: DetectorContext, model: Any, column: Any, ids: Sequence[uuid.UUID | None]
) -> dict[uuid.UUID, str]:
    wanted = {item for item in ids if item is not None}
    if not wanted:
        return {}
    rows = ctx.db.execute(
        select(model.id, column).where(
            model.organization_id == ctx.organization_id, model.id.in_(wanted)
        )
    ).all()
    return {row[0]: str(row[1]) for row in rows}


def _fetch(
    ctx: DetectorContext,
    build: Callable[..., Select[Any]],
    columns: tuple[Any, ...],
    order: tuple[Any, ...],
) -> tuple[list[Any], int]:
    """Count every qualifying record, then read the worst ``ctx.limit`` of them."""

    total = int(ctx.db.scalar(build(func.count())) or 0)
    if ctx.limit <= 0 or total == 0:
        return [], total
    rows = ctx.db.execute(build(*columns).order_by(*order).limit(ctx.limit)).all()
    return list(rows), total


def _grace_days(ctx: DetectorContext) -> int:
    return int(ctx.settings["follow_up_inactivity_days"])


def _task_overdue_conditions(ctx: DetectorContext) -> list[Any]:
    """The shared overdue definition, held back by the configured grace period."""

    cutoff = ctx.now - timedelta(days=_grace_days(ctx))
    return [
        WorkflowTask.organization_id == ctx.organization_id,
        *overdue_task_conditions(ctx.now),
        WorkflowTask.due_at <= cutoff,
    ]


def _open_opportunities_subquery(ctx: DetectorContext) -> Select[Any]:
    return select(Opportunity.id).where(
        Opportunity.organization_id == ctx.organization_id,
        Opportunity.archived_at.is_(None),
        open_opportunity_condition(),
    )


def _overdue_followups(ctx: DetectorContext) -> DetectorResult:
    def build(*columns: Any) -> Select[Any]:
        return (
            select(*columns)
            .select_from(WorkflowTask)
            .join(
                Opportunity,
                and_(
                    Opportunity.id == WorkflowTask.opportunity_id,
                    Opportunity.organization_id == ctx.organization_id,
                ),
            )
            .where(
                *_task_overdue_conditions(ctx),
                Opportunity.archived_at.is_(None),
                open_opportunity_condition(),
            )
        )

    rows, total = _fetch(
        ctx, build, (WorkflowTask, Opportunity), (WorkflowTask.due_at.asc(), WorkflowTask.id)
    )
    leads = _titles(ctx, Lead, Lead.title, [opportunity.lead_id for _task, opportunity in rows])
    results: list[InsightCandidate] = []
    for task, opportunity in rows:
        overdue = _age_days(ctx.now, task.due_at)
        owner_id = task.assignee_user_id or opportunity.owner_user_id
        customer = (
            ctx.companies.get(opportunity.company_id, "Unlinked customer")
            if opportunity.company_id
            else "Unlinked customer"
        )
        decision = sev.overdue_follow_up(overdue, task.priority)
        entities = [
            _entity("opportunity", opportunity.id, opportunity.title),
            _entity("task", task.id, task.title),
        ]
        if opportunity.lead_id:
            entities.append(
                _entity("lead", opportunity.lead_id, leads.get(opportunity.lead_id, "Related lead"))
            )
        if opportunity.company_id:
            entities.append(_entity("customer", opportunity.company_id, customer))
        entities.append(_owner_entity(ctx, owner_id))
        results.append(
            InsightCandidate(
                detector_id="overdue_opportunity_follow_up",
                category=InsightCategory.sales,
                severity=decision.severity,
                title=f"Follow-up overdue for {opportunity.title}",
                description=(
                    f"{task.title} is {overdue:g} day(s) overdue for {customer}. "
                    "The opportunity remains open; the recorded amount is associated "
                    "pipeline value, not predicted loss."
                ),
                evidence=[
                    _evidence(
                        "workflow_task",
                        task.id,
                        {
                            "title": task.title,
                            "status": task.status,
                            "priority": task.priority,
                            "due_at": _iso(task.due_at),
                        },
                    ),
                    _evidence(
                        "opportunity",
                        opportunity.id,
                        {
                            "title": opportunity.title,
                            "value": opportunity.value,
                            "currency": opportunity.currency,
                            "stage": opportunity.stage,
                        },
                    ),
                ],
                affected_entities=entities,
                metrics={
                    "overdue_days": overdue,
                    "grace_days": _grace_days(ctx),
                    "opportunity_value": opportunity.value,
                    "pipeline_value": opportunity.value,
                    "stage": opportunity.stage,
                    "task_priority": task.priority,
                    "severity_basis": decision.as_basis(),
                },
                currency=opportunity.currency if opportunity.value is not None else None,
                deduplication_key=f"overdue-opportunity-follow-up:{task.id}",
                suggested_investigation=(
                    "Review the opportunity, customer, owner, and recorded follow-up task."
                ),
                proposal_type="prepare_follow_up_tasks",
            )
        )
    return DetectorResult(results, total, len(rows))


def _stalled_opportunities(ctx: DetectorContext) -> DetectorResult:
    last_interaction = (
        select(Interaction.lead_id, func.max(Interaction.created_at).label("last_interaction"))
        .where(Interaction.organization_id == ctx.organization_id)
        .group_by(Interaction.lead_id)
        .subquery()
    )
    threshold = int(ctx.settings["stalled_opportunity_days"])
    activity = func.greatest(
        Opportunity.updated_at,
        func.coalesce(last_interaction.c.last_interaction, Opportunity.updated_at),
    )

    def build(*columns: Any) -> Select[Any]:
        return (
            select(*columns)
            .select_from(Opportunity)
            .outerjoin(last_interaction, last_interaction.c.lead_id == Opportunity.lead_id)
            .where(
                Opportunity.organization_id == ctx.organization_id,
                Opportunity.archived_at.is_(None),
                open_opportunity_condition(),
                activity <= ctx.now - timedelta(days=threshold),
            )
        )

    rows, total = _fetch(
        ctx,
        build,
        (Opportunity, last_interaction.c.last_interaction),
        (activity.asc(), Opportunity.id),
    )
    results: list[InsightCandidate] = []
    for opportunity, interaction_at in rows:
        record_updated = _aware(opportunity.updated_at)
        last_activity = max(
            record_updated, _aware(interaction_at) if interaction_at else record_updated
        )
        inactive_days = _age_days(ctx.now, last_activity)
        evidence_note = "last stored opportunity update"
        if interaction_at and _aware(interaction_at) >= record_updated:
            evidence_note = "last stored interaction"
        decision = sev.stalled_opportunity(inactive_days, threshold, opportunity.stage)
        entities = [_entity("opportunity", opportunity.id, opportunity.title)]
        if opportunity.lead_id:
            entities.append(_entity("lead", opportunity.lead_id, "Related lead"))
        if opportunity.company_id:
            entities.append(
                _entity(
                    "customer",
                    opportunity.company_id,
                    ctx.companies.get(opportunity.company_id, "Customer"),
                )
            )
        results.append(
            InsightCandidate(
                detector_id="stalled_opportunity",
                category=InsightCategory.sales,
                severity=decision.severity,
                title=f"Opportunity may be stalled: {opportunity.title}",
                description=(
                    "The open opportunity has had no recorded opportunity or interaction "
                    "activity for "
                    f"{inactive_days:g} day(s), based on the {evidence_note}. "
                    "Missing records are not proof that no communication occurred."
                ),
                evidence=[
                    _evidence(
                        "opportunity",
                        opportunity.id,
                        {
                            "title": opportunity.title,
                            "stage": opportunity.stage,
                            "created_at": opportunity.created_at.isoformat(),
                            "updated_at": opportunity.updated_at.isoformat(),
                        },
                    ),
                    _evidence(
                        "interaction_summary",
                        opportunity.id,
                        {"last_recorded_interaction_at": _iso(interaction_at)},
                    ),
                ],
                affected_entities=entities,
                metrics={
                    "inactive_days": inactive_days,
                    "threshold_days": threshold,
                    "pipeline_value": opportunity.value,
                    "stage": opportunity.stage,
                    "severity_basis": decision.as_basis(),
                },
                currency=opportunity.currency if opportunity.value is not None else None,
                deduplication_key=f"stalled-opportunity:{opportunity.id}",
                suggested_investigation=(
                    "Review current opportunity records and the customer's recorded activity."
                ),
                proposal_type="review_opportunity",
            )
        )
    return DetectorResult(results, total, len(rows))


def _unassigned_leads(ctx: DetectorContext) -> DetectorResult:
    operational = scope_clause(Lead.origin, DataScope.operational)

    def build(*columns: Any) -> Select[Any]:
        conditions: list[Any] = [
            Lead.organization_id == ctx.organization_id,
            Lead.archived_at.is_(None),
            Lead.status.in_(ACTIVE_LEAD_STATUSES),
            Lead.owner_user_id.is_(None),
        ]
        if operational is not None:
            conditions.append(operational)
        return select(*columns).select_from(Lead).where(*conditions)

    rows, total = _fetch(ctx, build, (Lead,), (Lead.created_at.asc(), Lead.id))
    results: list[InsightCandidate] = []
    for (lead,) in rows:
        age = _age_days(ctx.now, lead.created_at)
        status = _enum_text(lead.status)
        decision = sev.unassigned_lead(age, status)
        entities = [_entity("lead", lead.id, lead.title)]
        if lead.company_id:
            entities.append(
                _entity("customer", lead.company_id, ctx.companies.get(lead.company_id, "Customer"))
            )
        entities.append({"type": "owner", "id": None, "label": "Unassigned"})
        results.append(
            InsightCandidate(
                detector_id="unassigned_lead",
                category=InsightCategory.sales,
                severity=decision.severity,
                title=f"Lead needs an owner: {lead.title}",
                description=(
                    "This active lead has no assigned owner. ATLAS does not infer who should "
                    "receive it."
                ),
                evidence=[
                    _evidence(
                        "lead",
                        lead.id,
                        {
                            "title": lead.title,
                            "status": status,
                            "created_at": lead.created_at.isoformat(),
                            "source": lead.source,
                        },
                    )
                ],
                affected_entities=entities,
                metrics={
                    "lead_age_days": age,
                    "status": status,
                    "severity_basis": decision.as_basis(),
                },
                currency=None,
                deduplication_key=f"unassigned-lead:{lead.id}",
                suggested_investigation=(
                    "Review the lead and choose an owner using workspace policy."
                ),
                proposal_type="review_lead_ownership",
            )
        )
    return DetectorResult(results, total, len(rows))


def _unresolved_inquiries(ctx: DetectorContext) -> DetectorResult:
    incoming = (
        select(InboxMessage.conversation_id, func.max(InboxMessage.created_at).label("incoming_at"))
        .where(
            InboxMessage.organization_id == ctx.organization_id,
            InboxMessage.direction.in_(["in", "inbound"]),
        )
        .group_by(InboxMessage.conversation_id)
        .subquery()
    )
    outgoing = (
        select(InboxMessage.conversation_id, func.max(InboxMessage.created_at).label("outgoing_at"))
        .where(
            InboxMessage.organization_id == ctx.organization_id,
            InboxMessage.direction.in_(["out", "outbound"]),
        )
        .group_by(InboxMessage.conversation_id)
        .subquery()
    )
    threshold = int(ctx.settings["inquiry_response_hours"])

    def build(*columns: Any) -> Select[Any]:
        return (
            select(*columns)
            .select_from(InboxConversation)
            .join(incoming, incoming.c.conversation_id == InboxConversation.id)
            .outerjoin(outgoing, outgoing.c.conversation_id == InboxConversation.id)
            .where(
                InboxConversation.organization_id == ctx.organization_id,
                InboxConversation.status.in_([InboxStatus.open, InboxStatus.pending]),
                InboxConversation.archived_at.is_(None),
                incoming.c.incoming_at <= ctx.now - timedelta(hours=threshold),
                or_(
                    outgoing.c.outgoing_at.is_(None),
                    outgoing.c.outgoing_at < incoming.c.incoming_at,
                ),
            )
        )

    rows, total = _fetch(
        ctx,
        build,
        (InboxConversation, incoming.c.incoming_at, outgoing.c.outgoing_at),
        (incoming.c.incoming_at.asc(), InboxConversation.id),
    )
    contacts = _titles(
        ctx, Contact, Contact.full_name, [conversation.contact_id for conversation, *_ in rows]
    )
    leads = _titles(ctx, Lead, Lead.title, [conversation.lead_id for conversation, *_ in rows])
    results: list[InsightCandidate] = []
    for conversation, incoming_at, outgoing_at in rows:
        waiting = _age_hours(ctx.now, incoming_at)
        decision = sev.unresolved_inquiry(waiting, threshold)
        entities = [_entity("conversation", conversation.id, conversation.subject)]
        if conversation.contact_id:
            entities.append(
                _entity(
                    "contact",
                    conversation.contact_id,
                    contacts.get(conversation.contact_id, "Contact"),
                )
            )
        if conversation.lead_id:
            entities.append(
                _entity("lead", conversation.lead_id, leads.get(conversation.lead_id, "Lead"))
            )
        results.append(
            InsightCandidate(
                detector_id="unresolved_customer_inquiry",
                category=InsightCategory.customer,
                severity=decision.severity,
                title=f"Customer inquiry needs a response: {conversation.subject}",
                description=(
                    f"The conversation has an incoming message waiting for {waiting:g} "
                    f"hour(s) and remains {conversation.status.value}."
                ),
                evidence=[
                    _evidence(
                        "inbox_conversation",
                        conversation.id,
                        {
                            "subject": conversation.subject,
                            "status": conversation.status.value,
                            "channel": conversation.channel,
                            "last_incoming_at": _iso(incoming_at),
                            "last_staff_response_at": _iso(outgoing_at),
                        },
                    )
                ],
                affected_entities=entities,
                metrics={
                    "waiting_hours": waiting,
                    "threshold_hours": threshold,
                    "channel": conversation.channel,
                    "severity_basis": decision.as_basis(),
                },
                currency=None,
                deduplication_key=f"unresolved-inquiry:{conversation.id}",
                suggested_investigation=(
                    "Open the conversation and review the latest incoming message before "
                    "responding."
                ),
                proposal_type="prepare_customer_response",
            )
        )
    return DetectorResult(results, total, len(rows))


def _workflow_failures(ctx: DetectorContext) -> DetectorResult:
    def build(*columns: Any) -> Select[Any]:
        return (
            select(*columns)
            .select_from(WorkflowRun)
            .where(
                WorkflowRun.organization_id == ctx.organization_id,
                WorkflowRun.status.in_([WorkflowStatus.failed, WorkflowStatus.needs_attention]),
            )
        )

    needs_attention_first = case((WorkflowRun.status == WorkflowStatus.needs_attention, 0), else_=1)
    rows, total = _fetch(
        ctx,
        build,
        (WorkflowRun,),
        (needs_attention_first, WorkflowRun.updated_at.desc(), WorkflowRun.id),
    )
    leads = _titles(ctx, Lead, Lead.title, [row.lead_id for (row,) in rows])
    results: list[InsightCandidate] = []
    for (row,) in rows:
        payload = row.payload if isinstance(row.payload, dict) else {}
        raw_steps = (
            cast(list[dict[str, Any]], payload.get("steps"))
            if isinstance(payload.get("steps"), list)
            else []
        )
        failed_all = [
            {"name": item.get("name"), "status": item.get("status"), "error": item.get("error")}
            for item in raw_steps
            if isinstance(item, dict) and item.get("status") == "failed"
        ]
        failed_steps = failed_all[:MAX_FAILED_STEPS]
        decision = sev.workflow_failure(
            row.status.value, row.attempt_count, _age_days(ctx.now, row.updated_at)
        )
        entities = [_entity("workflow_run", row.id, row.kind.value)]
        if row.lead_id:
            entities.append(_entity("lead", row.lead_id, leads.get(row.lead_id, "Lead")))
        results.append(
            InsightCandidate(
                detector_id="workflow_failure",
                category=InsightCategory.operations,
                severity=decision.severity,
                title=f"Workflow execution needs attention: {row.kind.value}",
                description=(
                    "A workflow execution is recorded as failed or needing attention. The "
                    "stored failure detail is shown without inferring an unverified root cause."
                ),
                evidence=[
                    _evidence(
                        "workflow_run",
                        row.id,
                        {
                            "kind": row.kind.value,
                            "status": row.status.value,
                            "last_error": row.last_error,
                            "attempt_count": row.attempt_count,
                            "failed_steps": failed_steps,
                            "failed_steps_total": len(failed_all),
                            "failed_steps_sampled": len(failed_all) > len(failed_steps),
                        },
                    )
                ],
                affected_entities=entities,
                metrics={
                    "attempt_count": row.attempt_count,
                    "failure_status": row.status.value,
                    "days_since_update": _age_days(ctx.now, row.updated_at),
                    "severity_basis": decision.as_basis(),
                },
                currency=None,
                deduplication_key=f"workflow-failure:{row.id}",
                suggested_investigation=(
                    "Review the recorded workflow steps and error detail. Do not retry "
                    "consequential operations automatically."
                ),
                proposal_type="review_workflow_failure",
            )
        )
    studio = _studio_run_failures(ctx)
    return DetectorResult(
        results + studio.candidates, total + studio.qualifying, len(rows) + studio.evaluated
    )


def _studio_run_failures(ctx: DetectorContext) -> DetectorResult:
    """Terminally failed Studio runs.

    Waiting for approval, a scheduled retry, rejection and cancellation are not failures.
    A retried run leaves the failed state, which resolves its finding.
    """

    def build(*columns: Any) -> Select[Any]:
        return (
            select(*columns)
            .select_from(AutomationStudioRun)
            .join(
                AutomationStudioWorkflow,
                AutomationStudioWorkflow.id == AutomationStudioRun.workflow_id,
            )
            .where(
                AutomationStudioRun.organization_id == ctx.organization_id,
                AutomationStudioRun.state == StudioRunStatus.failed,
            )
        )

    rows, total = _fetch(
        ctx,
        build,
        (AutomationStudioRun, AutomationStudioWorkflow.name),
        (AutomationStudioRun.finished_at.desc(), AutomationStudioRun.id),
    )
    run_ids = [run.id for run, _name in rows]
    failed_steps = {
        step.run_id: step
        for step in ctx.db.scalars(
            select(AutomationStudioStep).where(
                AutomationStudioStep.organization_id == ctx.organization_id,
                AutomationStudioStep.run_id.in_(run_ids),
                AutomationStudioStep.state == StudioStepStatus.failed,
            )
        )
    }
    failures_by_workflow = {
        workflow_id: count
        for workflow_id, count in ctx.db.execute(
            build(AutomationStudioRun.workflow_id, func.count()).group_by(
                AutomationStudioRun.workflow_id
            )
        )
    }
    results: list[InsightCandidate] = []
    for run, name in rows:
        step = failed_steps.get(run.id)
        attempts = step.attempts if step else 0
        retriable = step is not None and attempts < MAX_RETRIES
        age = _age_days(ctx.now, run.finished_at or run.updated_at)
        decision = sev.workflow_failure("failed", attempts, age)
        facts = {
            "workflow": name,
            "status": "failed",
            "error_code": run.error_code,
            "last_error": run.error_message,
            "failed_node": step.node_id if step else None,
            "attempt_count": attempts,
            "safe_retry_available": retriable,
            "trigger": run.trigger_type,
            "failed_runs_of_this_workflow": failures_by_workflow.get(run.workflow_id, 1),
        }
        results.append(
            InsightCandidate(
                detector_id="workflow_failure",
                category=InsightCategory.operations,
                severity=decision.severity,
                title=f"Automation run failed: {name}",
                description=(
                    "An Automation Studio run is recorded as failed. The stored failure "
                    "detail is shown without inferring an unverified root cause."
                ),
                evidence=[_evidence("studio_run", run.id, facts)],
                affected_entities=[_entity("studio_run", run.id, name)],
                metrics={
                    "attempt_count": attempts,
                    "failure_status": "failed",
                    "days_since_update": age,
                    "severity_basis": decision.as_basis(),
                },
                currency=None,
                deduplication_key=f"studio-run-failure:{run.id}",
                suggested_investigation=(
                    "Open the run, review the failed step and its error, then retry only if "
                    "the operation is safe to repeat."
                ),
                proposal_type="review_workflow_failure",
            )
        )
    return DetectorResult(results, total, len(rows))


def _approval_bottlenecks(ctx: DetectorContext) -> DetectorResult:
    threshold = int(ctx.settings["approval_wait_hours"])

    def build(*columns: Any) -> Select[Any]:
        return (
            select(*columns)
            .select_from(Approval)
            .where(
                Approval.organization_id == ctx.organization_id,
                awaiting_decision(ctx.now),
                Approval.created_at <= ctx.now - timedelta(hours=threshold),
            )
        )

    rows, total = _fetch(ctx, build, (Approval,), (Approval.created_at.asc(), Approval.id))
    results: list[InsightCandidate] = []
    for (row,) in rows:
        waiting = _age_hours(ctx.now, row.created_at)
        payload = row.payload if isinstance(row.payload, dict) else {}
        ids = {
            key: value
            for key, value in payload.items()
            if key.endswith("_id") and isinstance(value, str)
        }
        decision = sev.approval_wait(waiting, threshold)
        results.append(
            InsightCandidate(
                detector_id="approval_bottleneck",
                category=InsightCategory.operations,
                severity=decision.severity,
                title=f"Approval waiting: {_enum_text(row.action_type)}",
                description=(
                    f"This approval has been pending for {waiting:g} hour(s). Only the "
                    "recorded operation and entity identifiers are surfaced here."
                ),
                evidence=[
                    _evidence(
                        "approval",
                        row.id,
                        {
                            "action_type": _enum_text(row.action_type),
                            "created_at": row.created_at.isoformat(),
                            "entity_ids": ids,
                        },
                    )
                ],
                affected_entities=[_entity("approval", row.id, _enum_text(row.action_type))],
                metrics={
                    "waiting_hours": waiting,
                    "threshold_hours": threshold,
                    "severity_basis": decision.as_basis(),
                },
                currency=None,
                deduplication_key=f"approval-bottleneck:{row.id}",
                suggested_investigation=(
                    "Review the exact recorded approval payload and current entity permissions."
                ),
                proposal_type="review_approval",
            )
        )
    return DetectorResult(results, total, len(rows))


def _pipeline_concentration(ctx: DetectorContext) -> DetectorResult:
    currency = func.upper(Opportunity.currency)
    base = [
        Opportunity.organization_id == ctx.organization_id,
        Opportunity.archived_at.is_(None),
        open_opportunity_condition(),
        Opportunity.company_id.is_not(None),
        Opportunity.value.is_not(None),
        Opportunity.value > 0,
    ]
    grouped_rows = ctx.db.execute(
        select(
            Opportunity.company_id,
            currency,
            func.sum(Opportunity.value),
            func.count(),
        )
        .where(*base)
        .group_by(Opportunity.company_id, currency)
    ).all()
    totals: dict[str, float] = {}
    counts: dict[str, int] = {}
    customers: dict[str, int] = {}
    for _company_id, code, value, count in grouped_rows:
        totals[code] = totals.get(code, 0.0) + float(value)
        counts[code] = counts.get(code, 0) + int(count)
        customers[code] = customers.get(code, 0) + 1
    threshold = float(ctx.settings["pipeline_concentration_threshold"])
    flagged: list[tuple[uuid.UUID, str, float, int, float]] = []
    for company_id, code, value, count in grouped_rows:
        if (
            counts[code] < MIN_CONCENTRATION_OPPORTUNITIES
            or customers[code] < MIN_CONCENTRATION_CUSTOMERS
        ):
            continue
        share = float(value) / totals[code] if totals[code] else 0.0
        if share >= threshold:
            flagged.append((company_id, code, float(value), int(count), share))
    flagged.sort(key=lambda item: (-item[4], str(item[0])))
    total = len(flagged)
    results: list[InsightCandidate] = []
    for company_id, code, value, count, share in flagged[: max(ctx.limit, 0)]:
        denominator = totals[code]
        customer = ctx.companies.get(company_id, "Unknown customer")
        contributing = ctx.db.scalars(
            select(Opportunity)
            .where(*base, Opportunity.company_id == company_id, currency == code)
            .order_by(Opportunity.value.desc(), Opportunity.id)
            .limit(MAX_CONTRIBUTING_OPPORTUNITIES)
        ).all()
        decision = sev.pipeline_concentration(share, threshold)
        sampled = count > len(contributing)
        results.append(
            InsightCandidate(
                detector_id="pipeline_concentration",
                category=InsightCategory.sales,
                severity=decision.severity,
                title=f"Pipeline concentration: {customer}",
                description=(
                    f"{customer} represents {share:.0%} of the current open {code} "
                    "pipeline. This is a concentration measure, not a prediction of future loss."
                ),
                evidence=[
                    _evidence(
                        "company",
                        company_id,
                        {
                            "name": customer,
                            "open_pipeline_value": round(value, 2),
                            "currency": code,
                            "open_opportunity_count": count,
                            "aggregation_period": "current open pipeline snapshot",
                        },
                    ),
                    *[
                        _evidence(
                            "opportunity",
                            item.id,
                            {
                                "title": item.title,
                                "stage": item.stage,
                                "value": item.value,
                                "currency": item.currency,
                                "sampled": sampled,
                            },
                        )
                        for item in contributing
                    ],
                ],
                affected_entities=[
                    _entity("customer", company_id, customer),
                    *[_entity("opportunity", item.id, item.title) for item in contributing],
                ],
                metrics={
                    "customer_value": round(value, 2),
                    "currency_total": round(denominator, 2),
                    "share": round(share, 6),
                    "threshold": threshold,
                    "period": "current_open_pipeline_snapshot",
                    "aggregation_period": "current open pipeline snapshot",
                    "contributing_opportunities_total": count,
                    "contributing_opportunities_shown": len(contributing),
                    "evidence_sampled": sampled,
                    "severity_basis": decision.as_basis(),
                },
                currency=code,
                deduplication_key=f"pipeline-concentration:{company_id}:{code}",
                suggested_investigation=(
                    "Review the open opportunities contributing to this currency-specific "
                    "concentration."
                ),
                proposal_type="review_pipeline_concentration",
            )
        )
    return DetectorResult(results, total, len(results))


def _overdue_tasks(ctx: DetectorContext) -> DetectorResult:
    covered_by_follow_up = and_(
        WorkflowTask.opportunity_id.is_not(None),
        WorkflowTask.opportunity_id.in_(_open_opportunities_subquery(ctx)),
    )

    def build(*columns: Any) -> Select[Any]:
        return (
            select(*columns)
            .select_from(WorkflowTask)
            .where(*_task_overdue_conditions(ctx), ~covered_by_follow_up)
        )

    rows, total = _fetch(ctx, build, (WorkflowTask,), (WorkflowTask.due_at.asc(), WorkflowTask.id))
    leads = _titles(ctx, Lead, Lead.title, [task.lead_id for (task,) in rows])
    contacts = _titles(ctx, Contact, Contact.full_name, [task.contact_id for (task,) in rows])
    opportunities = _titles(
        ctx, Opportunity, Opportunity.title, [task.opportunity_id for (task,) in rows]
    )
    results: list[InsightCandidate] = []
    for (task,) in rows:
        overdue = _age_days(ctx.now, task.due_at)
        assignee = (
            ctx.users.get(task.assignee_user_id, "Unassigned")
            if task.assignee_user_id
            else "Unassigned"
        )
        decision = sev.overdue_task(overdue, task.priority)
        entities = [_entity("task", task.id, task.title)]
        if task.lead_id:
            entities.append(_entity("lead", task.lead_id, leads.get(task.lead_id, "Lead")))
        if task.contact_id:
            entities.append(
                _entity("contact", task.contact_id, contacts.get(task.contact_id, "Contact"))
            )
        if task.opportunity_id:
            entities.append(
                _entity(
                    "opportunity",
                    task.opportunity_id,
                    opportunities.get(task.opportunity_id, "Closed opportunity"),
                )
            )
        entities.append(_owner_entity(ctx, task.assignee_user_id))
        results.append(
            InsightCandidate(
                detector_id="overdue_operational_task",
                category=InsightCategory.operations,
                severity=decision.severity,
                title=f"Operational task overdue: {task.title}",
                description=(
                    f"This incomplete task is {overdue:g} day(s) overdue and assigned to "
                    f"{assignee}. It is not linked to an open opportunity."
                ),
                evidence=[
                    _evidence(
                        "workflow_task",
                        task.id,
                        {
                            "title": task.title,
                            "status": task.status,
                            "priority": task.priority,
                            "due_at": _iso(task.due_at),
                            "assignee_user_id": str(task.assignee_user_id)
                            if task.assignee_user_id
                            else None,
                        },
                    )
                ],
                affected_entities=entities,
                metrics={
                    "overdue_days": overdue,
                    "grace_days": _grace_days(ctx),
                    "priority": task.priority,
                    "severity_basis": decision.as_basis(),
                },
                currency=None,
                deduplication_key=f"overdue-operational-task:{task.id}",
                suggested_investigation="Review the task status, assignee, and related records.",
                proposal_type="prepare_task_follow_up",
            )
        )
    return DetectorResult(results, total, len(rows))


def _spec(
    detector_id: str,
    purpose: str,
    category: InsightCategory,
    required_data: tuple[str, ...],
    evaluate: Callable[[DetectorContext], DetectorResult],
) -> DetectorSpec:
    defaults = {key: SETTING_BY_KEY[key].default for key in RULES[detector_id].settings}
    return DetectorSpec(detector_id, purpose, category, required_data, defaults, evaluate, "member")


DETECTORS: tuple[DetectorSpec, ...] = (
    _spec(
        "overdue_opportunity_follow_up",
        "Open opportunities with overdue associated follow-up tasks",
        InsightCategory.sales,
        ("opportunities", "workflow_tasks"),
        _overdue_followups,
    ),
    _spec(
        "stalled_opportunity",
        "Open opportunities beyond recorded activity threshold",
        InsightCategory.sales,
        ("opportunities", "interactions"),
        _stalled_opportunities,
    ),
    _spec(
        "unassigned_lead",
        "Active leads without an owner",
        InsightCategory.sales,
        ("leads",),
        _unassigned_leads,
    ),
    _spec(
        "unresolved_customer_inquiry",
        "Open conversations waiting for a staff response",
        InsightCategory.customer,
        ("inbox_conversations", "inbox_messages"),
        _unresolved_inquiries,
    ),
    _spec(
        "workflow_failure",
        "Recorded failed or needs-attention workflow and automation runs",
        InsightCategory.operations,
        ("workflow_runs", "automation_studio_runs"),
        _workflow_failures,
    ),
    _spec(
        "approval_bottleneck",
        "Pending approvals beyond the waiting threshold",
        InsightCategory.operations,
        ("approvals",),
        _approval_bottlenecks,
    ),
    _spec(
        "pipeline_concentration",
        "Currency-safe concentration of open pipeline by customer",
        InsightCategory.sales,
        ("opportunities",),
        _pipeline_concentration,
    ),
    _spec(
        "overdue_operational_task",
        "Incomplete tasks past due that the opportunity follow-up detector does not cover",
        InsightCategory.operations,
        ("workflow_tasks",),
        _overdue_tasks,
    ),
)
DETECTOR_MAP = {item.detector_id: item for item in DETECTORS}


def detector_catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": item.detector_id,
            "purpose": item.purpose,
            "category": item.category.value,
            "required_data": list(item.required_data),
            "defaults": item.default_settings,
            "required_permission": item.required_permission,
            "version": DETECTOR_VERSION,
            "label": RULES[item.detector_id].label,
            "rule": rule_description(item.detector_id),
        }
        for item in DETECTORS
    ]


def rule_description(detector_id: str, settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """The business definition of a detector, with the thresholds that govern it."""

    doc = RULES[detector_id]
    values = settings if settings is not None else DEFAULT_SETTINGS
    return {
        "label": doc.label,
        "condition": doc.condition,
        "why_it_matters": doc.why_it_matters,
        "eligible": doc.eligible,
        "excluded": doc.excluded,
        "time_semantics": doc.time_semantics,
        "evidence": doc.evidence,
        "resolution": doc.resolution,
        "identity": doc.identity,
        "limitation": doc.limitation,
        "record_limit": DETECTOR_RECORD_LIMIT,
        "thresholds": [
            {
                "key": key,
                "label": SETTING_BY_KEY[key].label,
                "unit": SETTING_BY_KEY[key].unit,
                "value": values.get(key, SETTING_BY_KEY[key].default),
                "default": SETTING_BY_KEY[key].default,
            }
            for key in doc.settings
        ],
    }


def _passes_severity(candidate: InsightCandidate, settings: dict[str, Any]) -> bool:
    minimum = str(settings.get("minimum_severity", "low"))
    return SEVERITY_RANK[candidate.severity.value] >= SEVERITY_RANK.get(minimum, 0)


@dataclass
class _Tally:
    created: int = 0
    refreshed: int = 0
    resolved: int = 0
    reactivated: int = 0
    evaluated: int = 0
    coverage: list[dict[str, Any]] = field(default_factory=list)


def _record(
    db: Session,
    organization_id: uuid.UUID,
    insight_id: uuid.UUID,
    event: InsightEventType,
    detail: dict[str, Any],
    actor_user_id: uuid.UUID | None = None,
) -> None:
    db.add(
        InsightLifecycleEvent(
            organization_id=organization_id,
            insight_id=insight_id,
            actor_user_id=actor_user_id,
            event_type=event,
            detail=detail,
        )
    )


def _apply_candidate(row: Insight, candidate: InsightCandidate, now: datetime) -> None:
    row.detector_id = candidate.detector_id
    row.category = candidate.category
    row.severity = candidate.severity
    row.title = candidate.title
    row.description = candidate.description
    row.evidence = candidate.evidence
    row.affected_entities = candidate.affected_entities
    row.metrics = candidate.metrics
    row.currency = candidate.currency
    row.detector_version = DETECTOR_VERSION
    row.last_observed_at = now
    row.suggested_investigation = candidate.suggested_investigation
    row.proposal_type = candidate.proposal_type


def run_detection(
    db: Session, organization_id: uuid.UUID, *, trigger: str = "manual"
) -> InsightDetectionRun:
    lock_name = f"atlas:intelligence:{organization_id}"
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:lock_name))"), {"lock_name": lock_name})
    existing = db.scalar(
        select(InsightDetectionRun).where(
            InsightDetectionRun.organization_id == organization_id,
            InsightDetectionRun.status == DetectionRunStatus.running,
        )
    )
    if existing is not None:
        raise AppError(409, "detection_in_progress", "Insight detection is already running")
    run = InsightDetectionRun(
        organization_id=organization_id,
        status=DetectionRunStatus.running,
        trigger=trigger,
    )
    db.add(run)
    db.flush()
    try:
        trigger_insights: list[Insight] = []
        ctx = _context(db, organization_id)
        enabled = {
            row.detector_id: row.enabled
            for row in db.scalars(
                select(InsightDetectorConfig).where(
                    InsightDetectorConfig.organization_id == organization_id
                )
            ).all()
        }
        tally = _Tally()
        by_key: dict[str, InsightCandidate] = {}
        suppressed: set[str] = set()
        skipped_detectors: dict[str, str] = {}
        for spec in DETECTORS:
            if not enabled.get(spec.detector_id, True):
                skipped_detectors[spec.detector_id] = "disabled"
                tally.coverage.append(_coverage_row(spec, None, enabled=False))
                continue
            result = spec.evaluate(ctx)
            tally.evaluated += result.evaluated
            tally.coverage.append(_coverage_row(spec, result, enabled=True))
            if result.truncated:
                skipped_detectors[spec.detector_id] = "truncated"
            for candidate in result.candidates:
                if _passes_severity(candidate, ctx.settings):
                    by_key[candidate.deduplication_key] = candidate
                else:
                    suppressed.add(candidate.deduplication_key)
        # Lock the workspace's findings so a concurrent acknowledge or dismiss cannot be
        # overwritten by this run.
        current = list(
            db.scalars(
                select(Insight).where(Insight.organization_id == organization_id).with_for_update()
            ).all()
        )
        existing_by_key = {item.deduplication_key: item for item in current}
        now = ctx.now
        for key, candidate in by_key.items():
            row = existing_by_key.get(key)
            if row is None:
                row = Insight(
                    organization_id=organization_id,
                    detector_id=candidate.detector_id,
                    category=candidate.category,
                    severity=candidate.severity,
                    title=candidate.title,
                    description=candidate.description,
                    evidence=candidate.evidence,
                    affected_entities=candidate.affected_entities,
                    metrics=candidate.metrics,
                    currency=candidate.currency,
                    detector_version=DETECTOR_VERSION,
                    lifecycle_state=InsightState.active,
                    deduplication_key=key,
                    suggested_investigation=candidate.suggested_investigation,
                    proposal_type=candidate.proposal_type,
                )
                db.add(row)
                db.flush()
                _record(
                    db,
                    organization_id,
                    row.id,
                    InsightEventType.detected,
                    {
                        "detector_id": candidate.detector_id,
                        "detector_version": DETECTOR_VERSION,
                        "severity": candidate.severity.value,
                    },
                )
                run.created_insights += 1
                tally.created += 1
                trigger_insights.append(row)
                continue
            previous = InsightSeverity(row.severity)
            previous_state = InsightState(row.lifecycle_state)
            if previous_state == InsightState.resolved:
                _apply_candidate(row, candidate, now)
                row.lifecycle_state = InsightState.active
                row.acknowledged_by = None
                row.acknowledged_at = None
                row.dismissed_by = None
                row.dismissed_at = None
                row.resolved_at = None
                row.resolution_reason = None
                _record(
                    db,
                    organization_id,
                    row.id,
                    InsightEventType.recurred,
                    {
                        "detector_id": candidate.detector_id,
                        "severity": candidate.severity.value,
                    },
                )
                run.updated_insights += 1
                tally.reactivated += 1
                trigger_insights.append(row)
                continue
            escalated = SEVERITY_RANK[candidate.severity.value] > SEVERITY_RANK[previous.value]
            _apply_candidate(row, candidate, now)
            changed = candidate.severity != previous
            if escalated and previous_state in {InsightState.acknowledged, InsightState.dismissed}:
                # A worse severity supersedes an earlier acknowledgement or dismissal.
                row.lifecycle_state = InsightState.active
                row.acknowledged_by = None
                row.acknowledged_at = None
                row.dismissed_by = None
                row.dismissed_at = None
            if changed:
                _record(
                    db,
                    organization_id,
                    row.id,
                    InsightEventType.refreshed,
                    {
                        "severity_from": previous.value,
                        "severity_to": candidate.severity.value,
                        "reactivated": row.lifecycle_state != previous_state,
                    },
                )
            run.updated_insights += 1
            tally.refreshed += 1
        for row in current:
            if row.deduplication_key in by_key or row.lifecycle_state not in {
                InsightState.active,
                InsightState.acknowledged,
                InsightState.dismissed,
            }:
                continue
            skip = skipped_detectors.get(row.detector_id)
            if skip == "truncated":
                # Not every qualifying record was evaluated, so absence proves nothing.
                continue
            if skip == "disabled":
                reason = "The detector is disabled for this workspace."
            elif row.deduplication_key in suppressed:
                reason = (
                    "The condition still exists but its severity is below the workspace "
                    f"minimum ({ctx.settings['minimum_severity']})."
                )
            else:
                reason = "The detector no longer found the source condition."
            previous_state = InsightState(row.lifecycle_state)
            row.lifecycle_state = InsightState.resolved
            row.resolved_at = now
            row.resolution_reason = reason
            _record(
                db,
                organization_id,
                row.id,
                InsightEventType.resolved,
                {"reason": reason, "previous_state": previous_state.value},
            )
            run.resolved_insights += 1
            tally.resolved += 1
        run.evaluated_records = tally.evaluated
        run.status = DetectionRunStatus.completed
        run.finished_at = datetime.now(UTC)
        db.commit()
        db.refresh(run)
        run.coverage = tally.coverage  # type: ignore[attr-defined]
        if trigger_insights:
            from app.domains.automation.runtime import dispatch_event

            for insight in trigger_insights:
                entities = {
                    str(item.get("type")): item.get("id")
                    for item in (insight.affected_entities or [])
                    if isinstance(item, dict) and item.get("id")
                }
                dispatch_event(
                    db,
                    organization_id,
                    "intelligence_insight",
                    {
                        "event_id": f"insight:{insight.id}:{run.id}",
                        "insight_id": str(insight.id),
                        "detector_id": insight.detector_id,
                        "category": insight.category.value,
                        "severity": insight.severity.value,
                        "origin": Origin.evaluation.value,
                        "lead_id": str(entities["lead"]) if entities.get("lead") else None,
                        "opportunity_id": str(entities["opportunity"])
                        if entities.get("opportunity")
                        else None,
                    },
                    execute=True,
                )
        return run
    except Exception as exc:
        db.rollback()
        failed = InsightDetectionRun(
            organization_id=organization_id,
            status=DetectionRunStatus.failed,
            trigger=trigger,
            error_message=str(exc)[:500],
            finished_at=datetime.now(UTC),
        )
        db.add(failed)
        db.commit()
        raise


def _coverage_row(
    spec: DetectorSpec, result: DetectorResult | None, *, enabled: bool
) -> dict[str, Any]:
    qualifying = result.qualifying if result else 0
    evaluated = result.evaluated if result else 0
    return {
        "detector_id": spec.detector_id,
        "label": RULES[spec.detector_id].label,
        "category": spec.category.value,
        "enabled": enabled,
        "qualifying": qualifying,
        "evaluated": evaluated,
        "limit": DETECTOR_RECORD_LIMIT,
        "truncated": bool(result and result.truncated),
    }


def detector_coverage(db: Session, organization_id: uuid.UUID) -> dict[str, Any]:
    """How many records qualify for each detector right now, and whether a run covers them.

    Only counts are read, so this is cheap and never writes. ``recorded`` is the number of
    findings that are still open for the detector; a difference from ``qualifying`` means
    records changed since the last detection run.
    """

    ctx = _context(db, organization_id, limit=0)
    enabled = {
        row.detector_id: row.enabled
        for row in db.scalars(
            select(InsightDetectorConfig).where(
                InsightDetectorConfig.organization_id == organization_id
            )
        ).all()
    }
    recorded = dict(
        db.execute(
            select(Insight.detector_id, func.count())
            .where(
                Insight.organization_id == organization_id,
                Insight.lifecycle_state.in_(
                    [InsightState.active, InsightState.acknowledged, InsightState.dismissed]
                ),
            )
            .group_by(Insight.detector_id)
        ).all()
    )
    detectors: list[dict[str, Any]] = []
    for spec in DETECTORS:
        is_enabled = enabled.get(spec.detector_id, True)
        qualifying = spec.evaluate(ctx).qualifying if is_enabled else 0
        detectors.append(
            {
                "detector_id": spec.detector_id,
                "label": RULES[spec.detector_id].label,
                "category": spec.category.value,
                "enabled": is_enabled,
                "qualifying": qualifying,
                "limit": DETECTOR_RECORD_LIMIT,
                "truncated": qualifying > DETECTOR_RECORD_LIMIT,
                "recorded": int(recorded.get(spec.detector_id, 0)),
                "limitation": RULES[spec.detector_id].limitation or None,
            }
        )
    last_run = db.scalar(
        select(InsightDetectionRun)
        .where(
            InsightDetectionRun.organization_id == organization_id,
            InsightDetectionRun.status == DetectionRunStatus.completed,
        )
        .order_by(InsightDetectionRun.started_at.desc())
        .limit(1)
    )
    return {
        "record_limit": DETECTOR_RECORD_LIMIT,
        "partial": any(item["truncated"] for item in detectors),
        "last_run_at": last_run.finished_at or last_run.started_at if last_run else None,
        "last_run_trigger": last_run.trigger if last_run else None,
        "detectors": detectors,
    }


def _like(value: str) -> str:
    escaped = re.sub(r"([\\%_])", r"\\\1", value.strip())
    return f"%{escaped}%"


def _insight_filters(
    organization_id: uuid.UUID,
    *,
    category: Sequence[InsightCategory] | None,
    severity: Sequence[InsightSeverity] | None,
    state: Sequence[InsightState] | None,
    detector_ids: Sequence[str] | None,
    query: str | None,
    skip: str | None = None,
) -> list[Any]:
    filters: list[Any] = [Insight.organization_id == organization_id]
    if category and skip != "category":
        filters.append(Insight.category.in_([item.value for item in category]))
    if severity and skip != "severity":
        filters.append(Insight.severity.in_([item.value for item in severity]))
    if state and skip != "state":
        filters.append(Insight.lifecycle_state.in_([item.value for item in state]))
    if detector_ids and skip != "detector":
        filters.append(Insight.detector_id.in_(list(detector_ids)))
    if query and query.strip():
        pattern = _like(query)
        filters.append(
            or_(
                Insight.title.ilike(pattern, escape="\\"),
                sql_cast(Insight.affected_entities, Text).ilike(pattern, escape="\\"),
            )
        )
    return filters


def list_insights(
    db: Session,
    organization_id: uuid.UUID,
    *,
    page: int,
    page_size: int,
    category: Sequence[InsightCategory] | InsightCategory | None,
    severity: Sequence[InsightSeverity] | InsightSeverity | None,
    state: Sequence[InsightState] | InsightState | None,
    detector_id: Sequence[str] | str | None,
    sort: str,
    query: str | None = None,
) -> tuple[list[Insight], int]:
    detectors = [detector_id] if isinstance(detector_id, str) else list(detector_id or [])
    for item in detectors:
        if item not in DETECTOR_MAP:
            raise AppError(422, "invalid_detector", "Unsupported insight detector")
    filters = _insight_filters(
        organization_id,
        category=_as_list(category),
        severity=_as_list(severity),
        state=_as_list(state),
        detector_ids=detectors,
        query=query,
    )
    safe_page = max(1, page)
    safe_size = min(max(1, page_size), 100)
    total = int(db.scalar(select(func.count()).select_from(Insight).where(*filters)) or 0)
    priority = case(
        (Insight.severity == InsightSeverity.critical, 0),
        (Insight.severity == InsightSeverity.high, 1),
        (Insight.severity == InsightSeverity.medium, 2),
        else_=3,
    )
    orders: dict[str, tuple[Any, ...]] = {
        "priority": (priority.asc(), Insight.first_detected_at.asc(), Insight.id),
        "recent": (Insight.first_detected_at.desc(), priority.asc(), Insight.id),
        "oldest": (Insight.first_detected_at.asc(), priority.asc(), Insight.id),
    }
    rows = list(
        db.scalars(
            select(Insight)
            .where(*filters)
            .order_by(*orders.get(sort, orders["priority"]))
            .offset((safe_page - 1) * safe_size)
            .limit(safe_size)
        ).all()
    )
    return rows, total


def _as_list(value: Any) -> list[Any] | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def insight_facets(
    db: Session,
    organization_id: uuid.UUID,
    *,
    category: Sequence[InsightCategory] | None,
    severity: Sequence[InsightSeverity] | None,
    state: Sequence[InsightState] | None,
    detector_id: Sequence[str] | None,
    query: str | None,
) -> dict[str, dict[str, int]]:
    """Counts per value of each filter, applying every other active filter.

    The totals come from the same server-side filters as the list, so a count shown next to
    a filter is the number of findings that choosing it would show.
    """

    columns: dict[str, Any] = {
        "state": Insight.lifecycle_state,
        "severity": Insight.severity,
        "category": Insight.category,
        "detector": Insight.detector_id,
    }
    facets: dict[str, dict[str, int]] = {}
    for name, column in columns.items():
        filters = _insight_filters(
            organization_id,
            category=category,
            severity=severity,
            state=state,
            detector_ids=detector_id,
            query=query,
            skip=name,
        )
        rows = db.execute(
            select(sql_cast(column, String), func.count()).where(*filters).group_by(column)
        ).all()
        facets[name] = {str(key): int(count) for key, count in rows}
    return facets


def last_detection_run(db: Session, organization_id: uuid.UUID) -> InsightDetectionRun | None:
    return db.scalar(
        select(InsightDetectionRun)
        .where(InsightDetectionRun.organization_id == organization_id)
        .order_by(InsightDetectionRun.started_at.desc())
        .limit(1)
    )


def get_insight(db: Session, organization_id: uuid.UUID, insight_id: uuid.UUID) -> Insight:
    row = db.scalar(
        select(Insight).where(Insight.id == insight_id, Insight.organization_id == organization_id)
    )
    if row is None:
        raise AppError(404, "not_found", "Resource not found")
    return row


def insight_events(
    db: Session, organization_id: uuid.UUID, insight_id: uuid.UUID
) -> list[InsightLifecycleEvent]:
    get_insight(db, organization_id, insight_id)
    return list(
        db.scalars(
            select(InsightLifecycleEvent)
            .where(
                InsightLifecycleEvent.organization_id == organization_id,
                InsightLifecycleEvent.insight_id == insight_id,
            )
            .order_by(InsightLifecycleEvent.created_at.desc(), InsightLifecycleEvent.id)
            .limit(100)
        ).all()
    )


ENTITY_SOURCES: dict[str, tuple[Any, Any]] = {
    "opportunity": (Opportunity, Opportunity.stage),
    "lead": (Lead, Lead.status),
    "task": (WorkflowTask, WorkflowTask.status),
    "conversation": (InboxConversation, InboxConversation.status),
    "workflow_run": (WorkflowRun, WorkflowRun.status),
    "studio_run": (AutomationStudioRun, AutomationStudioRun.state),
    "approval": (Approval, Approval.status),
    "customer": (Company, None),
    "contact": (Contact, None),
}


def resolve_entities(
    db: Session, organization_id: uuid.UUID, entities: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Check each referenced record against the database, inside the organization.

    The browser never decides that a record exists. ``available`` is false when the record
    was deleted, belongs to another organization, or is archived.
    """

    wanted: dict[str, set[uuid.UUID]] = {}
    for entity in entities:
        if not isinstance(entity, dict) or not entity.get("id"):
            continue
        kind = str(entity.get("type"))
        if kind not in ENTITY_SOURCES and kind != "owner":
            continue
        try:
            wanted.setdefault(kind, set()).add(uuid.UUID(str(entity["id"])))
        except ValueError:
            continue
    found: dict[tuple[str, uuid.UUID], str | None] = {}
    for kind, ids in wanted.items():
        if kind == "owner":
            for (user_id,) in db.execute(
                select(Membership.user_id).where(
                    Membership.organization_id == organization_id, Membership.user_id.in_(ids)
                )
            ).all():
                found[(kind, user_id)] = "member"
            continue
        model, status_column = ENTITY_SOURCES[kind]
        columns: list[Any] = [model.id, status_column if status_column is not None else model.id]
        archived = getattr(model, "archived_at", None)
        if archived is not None:
            columns.append(archived)
        for row in db.execute(
            select(*columns).where(model.organization_id == organization_id, model.id.in_(ids))
        ).all():
            if archived is not None and row[2] is not None:
                found[(kind, row[0])] = "archived"
            else:
                found[(kind, row[0])] = None if status_column is None else _enum_text(row[1])
    resolved: list[dict[str, Any]] = []
    for entity in entities:
        item = dict(entity)
        key: tuple[str, uuid.UUID] | None = None
        if entity.get("id"):
            try:
                key = (str(entity.get("type")), uuid.UUID(str(entity["id"])))
            except ValueError:
                key = None
        present = key in found if key else False
        status = found.get(key) if key else None
        item["available"] = present and status != "archived"
        item["current_status"] = status if present else ("missing" if entity.get("id") else None)
        resolved.append(item)
    return resolved


def describe_insight(db: Session, organization_id: uuid.UUID, row: Insight) -> dict[str, Any]:
    """Everything the investigation view needs beyond the stored finding."""

    settings = _settings(db, organization_id)
    detector = row.detector_id if row.detector_id in RULES else None
    events = insight_events(db, organization_id, row.id)
    metrics = row.metrics if isinstance(row.metrics, dict) else {}
    return {
        "rule": rule_description(detector, settings) if detector else None,
        "severity_basis": metrics.get("severity_basis"),
        "entities": resolve_entities(db, organization_id, list(row.affected_entities or [])),
        "recurrence_count": sum(
            1 for item in events if item.event_type == InsightEventType.recurred.value
        ),
        "events": events,
    }


_TRANSITIONS: dict[InsightState, set[InsightState]] = {
    InsightState.acknowledged: {InsightState.active},
    InsightState.dismissed: {InsightState.active, InsightState.acknowledged},
}


def transition(
    db: Session,
    organization_id: uuid.UUID,
    insight_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    state: InsightState,
) -> Insight:
    """Acknowledge or dismiss a finding.

    Neither changes whether the business condition exists. Only detection resolves a
    finding. Resolved findings cannot be acknowledged or dismissed: a reappearance starts a
    new active episode instead.
    """

    if state not in _TRANSITIONS:
        raise AppError(
            422, "invalid_insight_transition", "Only acknowledge or dismiss is supported"
        )
    row = db.scalar(
        select(Insight)
        .where(Insight.id == insight_id, Insight.organization_id == organization_id)
        .with_for_update()
    )
    if row is None:
        raise AppError(404, "not_found", "Resource not found")
    current = InsightState(row.lifecycle_state)
    if current == state:
        return row
    if current not in _TRANSITIONS[state]:
        raise AppError(
            409,
            "invalid_insight_transition",
            f"A {current.value} finding cannot be {state.value}",
        )
    now = datetime.now(UTC)
    if state == InsightState.acknowledged:
        row.acknowledged_by = actor_user_id
        row.acknowledged_at = now
        event = InsightEventType.acknowledged
    else:
        row.dismissed_by = actor_user_id
        row.dismissed_at = now
        event = InsightEventType.dismissed
    row.lifecycle_state = state
    _record(
        db,
        organization_id,
        row.id,
        event,
        {"from": current.value, "to": state.value},
        actor_user_id,
    )
    db.commit()
    db.refresh(row)
    return row


def config(db: Session, organization_id: uuid.UUID, *, editable: bool = False) -> dict[str, Any]:
    settings = _settings(db, organization_id)
    enabled = {
        row.detector_id: row.enabled
        for row in db.scalars(
            select(InsightDetectorConfig).where(
                InsightDetectorConfig.organization_id == organization_id
            )
        ).all()
    }
    return {
        "settings": settings,
        "detector_ids": [item.detector_id for item in DETECTORS],
        "fields": [
            {
                "key": item.key,
                "label": item.label,
                "description": item.description,
                "unit": item.unit,
                "default": item.default,
                "value": settings[item.key],
                "minimum": item.minimum,
                "maximum": item.maximum,
                "choices": list(item.choices),
                "detectors": list(item.detectors),
            }
            for item in SETTINGS
        ],
        "detectors": [
            {
                "id": spec.detector_id,
                "label": RULES[spec.detector_id].label,
                "category": spec.category.value,
                "enabled": enabled.get(spec.detector_id, True),
            }
            for spec in DETECTORS
        ],
        "editable": editable,
        "required_role": "admin",
        "effect": (
            "Changes apply to future detection runs. Existing findings keep their recorded "
            "severity and evidence until the next run refreshes them."
        ),
    }


def save_config(
    db: Session,
    organization_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    values: dict[str, Any],
    *,
    editable: bool = True,
) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    for key, value in values.items():
        if value is None:
            continue
        definition = SETTING_BY_KEY.get(key)
        if definition is None:
            raise AppError(422, "invalid_insight_setting", f"Unknown setting: {key}")
        updates[key] = value.value if isinstance(value, enum.Enum) else value
        if _sanitise(key, updates[key]) != (
            float(updates[key]) if isinstance(definition.default, float) else updates[key]
        ):
            raise AppError(
                422, "invalid_insight_setting", f"{definition.label} is outside its allowed range"
            )
    settings = _settings(db, organization_id)
    settings.update({key: _sanitise(key, value) for key, value in updates.items()})
    row = db.scalar(
        select(InsightDetectorConfig).where(
            InsightDetectorConfig.organization_id == organization_id,
            InsightDetectorConfig.detector_id == "global",
        )
    )
    if row is None:
        row = InsightDetectorConfig(
            organization_id=organization_id,
            detector_id="global",
            settings=settings,
            updated_by=actor_user_id,
        )
        db.add(row)
    else:
        row.settings = settings
        row.updated_by = actor_user_id
    db.commit()
    return config(db, organization_id, editable=editable)


def current_investigation(
    db: Session, organization_id: uuid.UUID, insight_id: uuid.UUID, actor_user_id: uuid.UUID
) -> dict[str, Any]:
    row = get_insight(db, organization_id, insight_id)
    records = resolve_entities(db, organization_id, list(row.affected_entities or []))
    current_state: dict[str, Any] = {
        "lifecycle_state": _enum_text(row.lifecycle_state),
        "last_observed_at": row.last_observed_at.isoformat(),
        "source_records": [
            {
                "type": str(item.get("type")),
                "id": str(item["id"]),
                "present": bool(item["available"]) or item["current_status"] == "archived",
                "available": bool(item["available"]),
                "status": item["current_status"] or "present",
            }
            for item in records
            if item.get("id")
        ],
    }
    _record(
        db,
        organization_id,
        row.id,
        InsightEventType.investigation_started,
        {"source_count": len(current_state["source_records"])},
        actor_user_id,
    )
    db.commit()
    return {
        "insight_id": row.id,
        "question": row.suggested_investigation,
        "current_state": current_state,
        "evidence": row.evidence,
    }


def prepare_proposal(
    db: Session, organization_id: uuid.UUID, insight_id: uuid.UUID, actor_user_id: uuid.UUID
) -> dict[str, Any]:
    row = get_insight(db, organization_id, insight_id)
    if row.proposal_type != "prepare_follow_up_tasks":
        return {
            "insight_id": row.id,
            "supported": False,
            "summary": "No supported action proposal is available for this insight.",
            "payload": {},
        }
    lead: Lead | None = None
    for entity in row.affected_entities:
        if isinstance(entity, dict) and entity.get("type") == "lead" and entity.get("id"):
            try:
                lead = db.scalar(
                    select(Lead).where(
                        Lead.id == uuid.UUID(str(entity["id"])),
                        Lead.organization_id == organization_id,
                        Lead.archived_at.is_(None),
                    )
                )
            except ValueError:
                lead = None
            break
    if lead is None:
        return {
            "insight_id": row.id,
            "supported": False,
            "summary": "The affected lead is no longer available, so no proposal was prepared.",
            "payload": {},
        }
    _read, draft = prepare_operation(
        db, organization_id, Intent.task, f"Prepare a follow-up task for {lead.title}", lead=lead
    )
    if draft is None:
        return {
            "insight_id": row.id,
            "supported": False,
            "summary": "The current record does not support a follow-up task proposal.",
            "payload": {},
        }
    db.add(
        InsightLifecycleEvent(
            organization_id=organization_id,
            insight_id=row.id,
            actor_user_id=actor_user_id,
            event_type=InsightEventType.proposal_prepared,
            detail={"kind": draft.kind, "payload": draft.payload},
        )
    )
    db.commit()
    return {
        "insight_id": row.id,
        "supported": True,
        "kind": draft.kind,
        "title": draft.title,
        "summary": draft.summary,
        "payload": draft.payload,
    }


PERIODIC_DETECTION_INTERVAL = timedelta(minutes=5)


def _periodic_run_is_due(db: Session, organization_id: uuid.UUID, interval: timedelta) -> bool:
    """Claim the periodic slot for a workspace under its detection lock.

    Every API process that starts background workers runs this loop on its own clock.
    The cadence is decided from persisted runs, so an additional process sharing the
    database cannot add periodic refreshes for any workspace.
    """
    lock_name = f"atlas:intelligence:{organization_id}"
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:lock_name))"), {"lock_name": lock_name})
    latest = db.scalar(
        select(func.max(InsightDetectionRun.started_at)).where(
            InsightDetectionRun.organization_id == organization_id,
            InsightDetectionRun.trigger == "periodic",
        )
    )
    if latest is None:
        return True
    now = db.scalar(select(func.now()))
    return now is None or latest <= now - interval


def run_all_organizations(db: Session, *, interval: timedelta = PERIODIC_DETECTION_INTERVAL) -> int:
    from app.domains.identity.lifecycle import workspace_is_active
    from app.domains.identity.models import Organization

    count = 0
    for organization_id in db.scalars(select(Organization.id)).all():
        if not workspace_is_active(db, organization_id):
            continue
        if not _periodic_run_is_due(db, organization_id, interval):
            # End the read-only check so its transaction-scoped lock is released.
            db.commit()
            continue
        try:
            run_detection(db, organization_id, trigger="periodic")
        except Exception:
            # One workspace's failure must not stop detection for the others.
            db.rollback()
            logger.exception("periodic_detection_failed", organization_id=str(organization_id))
            continue
        count += 1
    return count
