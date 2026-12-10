"""Deterministic, tenant-scoped proactive business intelligence.

Detectors read authoritative application records and emit typed candidates. No
provider call is made and no candidate is allowed to manufacture financial
impact, identity, or severity.
"""

from __future__ import annotations

import enum
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import structlog
from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.approvals.models import Approval, ApprovalStatus
from app.domains.assistant.operations import prepare_operation
from app.domains.assistant.routing import Intent
from app.domains.automation.models import WorkflowRun, WorkflowStatus, WorkflowTask
from app.domains.crm.models import Company, Interaction, Lead, LeadStatus, Opportunity
from app.domains.identity.models import Membership, User
from app.domains.inbox.models import InboxConversation, InboxMessage, InboxStatus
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
from app.domains.provenance.origin import Origin

logger = structlog.get_logger(__name__)

DEFAULT_SETTINGS: dict[str, Any] = {
    "follow_up_inactivity_days": 1,
    "stalled_opportunity_days": 14,
    "inquiry_response_hours": 24,
    "approval_wait_hours": 24,
    "pipeline_concentration_threshold": 0.5,
    "minimum_severity": "low",
}
DETECTOR_VERSION = "1.0"
SEVERITY_RANK = {item.value: index for index, item in enumerate(InsightSeverity)}
OPEN_LEAD_STATUSES = (LeadStatus.new, LeadStatus.contacted, LeadStatus.qualified)
OPEN_STAGES = {"won", "lost", "closed", "cancelled"}


@dataclass(frozen=True)
class DetectorContext:
    db: Session
    organization_id: uuid.UUID
    now: datetime
    settings: dict[str, Any]
    companies: dict[uuid.UUID, str]
    users: dict[uuid.UUID, str]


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
class DetectorSpec:
    detector_id: str
    purpose: str
    category: InsightCategory
    required_data: tuple[str, ...]
    default_settings: dict[str, Any]
    evaluate: Callable[[DetectorContext], list[InsightCandidate]]
    required_permission: str


def _settings(db: Session, organization_id: uuid.UUID) -> dict[str, Any]:
    merged = dict(DEFAULT_SETTINGS)
    rows = db.scalars(
        select(InsightDetectorConfig).where(
            InsightDetectorConfig.organization_id == organization_id
        )
    ).all()
    for row in rows:
        if isinstance(row.settings, dict):
            merged.update(row.settings)
    return merged


def _context(db: Session, organization_id: uuid.UUID) -> DetectorContext:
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
    )


def _enum_text(value: object) -> str:
    return str(getattr(value, "value", value))


def _open_opportunity(row: Opportunity) -> bool:
    return row.archived_at is None and row.stage.casefold() not in OPEN_STAGES


def _severity(
    *, overdue_days: float = 0, waiting_hours: float = 0, affected: int = 1
) -> InsightSeverity:
    if overdue_days >= 14 or waiting_hours >= 72 or affected >= 10:
        return InsightSeverity.critical
    if overdue_days >= 7 or waiting_hours >= 48 or affected >= 5:
        return InsightSeverity.high
    if overdue_days >= 2 or waiting_hours >= 24 or affected >= 2:
        return InsightSeverity.medium
    return InsightSeverity.low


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


def _evidence(record_type: str, record_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
    return {"record_type": record_type, "record_id": str(record_id), "fields": fields}


def _overdue_followups(ctx: DetectorContext) -> list[InsightCandidate]:
    rows = ctx.db.execute(
        select(WorkflowTask, Opportunity)
        .join(
            Opportunity,
            (Opportunity.id == WorkflowTask.opportunity_id)
            & (Opportunity.organization_id == ctx.organization_id),
        )
        .where(
            WorkflowTask.organization_id == ctx.organization_id,
            WorkflowTask.opportunity_id.is_not(None),
            WorkflowTask.status != "completed",
            WorkflowTask.due_at.is_not(None),
            WorkflowTask.due_at < ctx.now,
            Opportunity.archived_at.is_(None),
        )
        .order_by(WorkflowTask.due_at.asc())
        .limit(500)
    ).all()
    results: list[InsightCandidate] = []
    minimum_days = int(ctx.settings["follow_up_inactivity_days"])
    for task, opportunity in rows:
        if not _open_opportunity(opportunity):
            continue
        overdue = _age_days(ctx.now, task.due_at)
        if overdue < minimum_days:
            continue
        owner_id = task.assignee_user_id or opportunity.owner_user_id
        customer = (
            ctx.companies.get(opportunity.company_id, "Unlinked customer")
            if opportunity.company_id
            else "Unlinked customer"
        )
        results.append(
            InsightCandidate(
                detector_id="overdue_opportunity_follow_up",
                category=InsightCategory.sales,
                severity=_severity(overdue_days=overdue),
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
                            "due_at": task.due_at.isoformat() if task.due_at else None,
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
                affected_entities=[
                    _entity("opportunity", opportunity.id, opportunity.title),
                    _entity("lead", opportunity.lead_id, "Related lead")
                    if opportunity.lead_id
                    else {"type": "lead", "id": None, "label": "No related lead"},
                    _entity("customer", opportunity.company_id, customer)
                    if opportunity.company_id
                    else {"type": "customer", "id": None, "label": customer},
                    _entity("task", task.id, task.title),
                    _entity("owner", owner_id, ctx.users.get(owner_id, "Unassigned"))
                    if owner_id
                    else {"type": "owner", "id": None, "label": "Unassigned"},
                ],
                metrics={
                    "overdue_days": overdue,
                    "opportunity_value": opportunity.value,
                    "pipeline_value": opportunity.value,
                    "stage": opportunity.stage,
                },
                currency=opportunity.currency if opportunity.value is not None else None,
                deduplication_key=f"overdue-opportunity-follow-up:{task.id}",
                suggested_investigation=(
                    "Review the opportunity, customer, owner, and recorded follow-up task."
                ),
                proposal_type="prepare_follow_up_tasks",
            )
        )
    return results


def _stalled_opportunities(ctx: DetectorContext) -> list[InsightCandidate]:
    last_interaction = (
        select(Interaction.lead_id, func.max(Interaction.created_at).label("last_interaction"))
        .where(Interaction.organization_id == ctx.organization_id)
        .group_by(Interaction.lead_id)
        .subquery()
    )
    rows = ctx.db.execute(
        select(Opportunity, last_interaction.c.last_interaction)
        .outerjoin(last_interaction, last_interaction.c.lead_id == Opportunity.lead_id)
        .where(
            Opportunity.organization_id == ctx.organization_id, Opportunity.archived_at.is_(None)
        )
        .order_by(Opportunity.updated_at.asc())
        .limit(500)
    ).all()
    threshold = int(ctx.settings["stalled_opportunity_days"])
    results: list[InsightCandidate] = []
    for opportunity, interaction_at in rows:
        if not _open_opportunity(opportunity):
            continue
        record_updated = _aware(opportunity.updated_at)
        last_activity = max(
            record_updated, _aware(interaction_at) if interaction_at else record_updated
        )
        inactive_days = _age_days(ctx.now, last_activity)
        if inactive_days < threshold:
            continue
        evidence_note = "last stored opportunity update"
        if interaction_at and _aware(interaction_at) >= record_updated:
            evidence_note = "last stored interaction"
        results.append(
            InsightCandidate(
                detector_id="stalled_opportunity",
                category=InsightCategory.sales,
                severity=_severity(overdue_days=inactive_days),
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
                        {
                            "last_recorded_interaction_at": interaction_at.isoformat()
                            if interaction_at
                            else None
                        },
                    ),
                ],
                affected_entities=[_entity("opportunity", opportunity.id, opportunity.title)],
                metrics={
                    "inactive_days": inactive_days,
                    "threshold_days": threshold,
                    "pipeline_value": opportunity.value,
                    "stage": opportunity.stage,
                },
                currency=opportunity.currency if opportunity.value is not None else None,
                deduplication_key=f"stalled-opportunity:{opportunity.id}",
                suggested_investigation=(
                    "Review current opportunity records and the customer's recorded activity."
                ),
                proposal_type="review_opportunity",
            )
        )
    return results


def _unassigned_leads(ctx: DetectorContext) -> list[InsightCandidate]:
    rows = ctx.db.scalars(
        select(Lead)
        .where(
            Lead.organization_id == ctx.organization_id,
            Lead.archived_at.is_(None),
            Lead.status.in_(OPEN_LEAD_STATUSES),
            Lead.owner_user_id.is_(None),
        )
        .order_by(Lead.created_at.asc())
        .limit(500)
    ).all()
    return [
        InsightCandidate(
            detector_id="unassigned_lead",
            category=InsightCategory.sales,
            severity=InsightSeverity.high
            if lead.status == LeadStatus.qualified
            else InsightSeverity.medium,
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
                        "status": _enum_text(lead.status),
                        "created_at": lead.created_at.isoformat(),
                        "source": lead.source,
                    },
                )
            ],
            affected_entities=[
                _entity("lead", lead.id, lead.title),
                {"type": "owner", "id": None, "label": "Unassigned"},
            ],
            metrics={
                "lead_age_days": _age_days(ctx.now, lead.created_at),
                "status": _enum_text(lead.status),
            },
            currency=None,
            deduplication_key=f"unassigned-lead:{lead.id}",
            suggested_investigation="Review the lead and choose an owner using workspace policy.",
            proposal_type="review_lead_ownership",
        )
        for lead in rows
    ]


def _unresolved_inquiries(ctx: DetectorContext) -> list[InsightCandidate]:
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
    rows = ctx.db.execute(
        select(InboxConversation, incoming.c.incoming_at, outgoing.c.outgoing_at)
        .join(incoming, incoming.c.conversation_id == InboxConversation.id)
        .outerjoin(outgoing, outgoing.c.conversation_id == InboxConversation.id)
        .where(
            InboxConversation.organization_id == ctx.organization_id,
            InboxConversation.status.in_([InboxStatus.open, InboxStatus.pending]),
            InboxConversation.archived_at.is_(None),
        )
        .limit(500)
    ).all()
    threshold = int(ctx.settings["inquiry_response_hours"])
    results: list[InsightCandidate] = []
    for conversation, incoming_at, outgoing_at in rows:
        if outgoing_at and _aware(outgoing_at) >= _aware(incoming_at):
            continue
        waiting = _age_hours(ctx.now, incoming_at)
        if waiting < threshold:
            continue
        results.append(
            InsightCandidate(
                detector_id="unresolved_customer_inquiry",
                category=InsightCategory.customer,
                severity=_severity(waiting_hours=waiting),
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
                            "last_incoming_at": incoming_at.isoformat(),
                            "last_staff_response_at": outgoing_at.isoformat()
                            if outgoing_at
                            else None,
                        },
                    )
                ],
                affected_entities=[_entity("conversation", conversation.id, conversation.subject)],
                metrics={
                    "waiting_hours": waiting,
                    "threshold_hours": threshold,
                    "channel": conversation.channel,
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
    return results


def _workflow_failures(ctx: DetectorContext) -> list[InsightCandidate]:
    rows = ctx.db.scalars(
        select(WorkflowRun)
        .where(
            WorkflowRun.organization_id == ctx.organization_id,
            WorkflowRun.status.in_([WorkflowStatus.failed, WorkflowStatus.needs_attention]),
        )
        .order_by(WorkflowRun.created_at.desc())
        .limit(300)
    ).all()
    results: list[InsightCandidate] = []
    for row in rows:
        payload = row.payload if isinstance(row.payload, dict) else {}
        raw_steps = (
            cast(list[dict[str, Any]], payload.get("steps"))
            if isinstance(payload.get("steps"), list)
            else []
        )
        failed_steps = [
            {"name": item.get("name"), "status": item.get("status"), "error": item.get("error")}
            for item in raw_steps
            if isinstance(item, dict) and item.get("status") == "failed"
        ][:5]
        recurring = row.attempt_count >= 3
        results.append(
            InsightCandidate(
                detector_id="workflow_failure",
                category=InsightCategory.operations,
                severity=InsightSeverity.critical
                if recurring or row.status == WorkflowStatus.needs_attention
                else InsightSeverity.high,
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
                        },
                    )
                ],
                affected_entities=[_entity("workflow_run", row.id, row.kind.value)],
                metrics={"attempt_count": row.attempt_count, "failure_status": row.status.value},
                currency=None,
                deduplication_key=f"workflow-failure:{row.id}",
                suggested_investigation=(
                    "Review the recorded workflow steps and error detail. Do not retry "
                    "consequential operations automatically."
                ),
                proposal_type="review_workflow_failure",
            )
        )
    return results


def _approval_bottlenecks(ctx: DetectorContext) -> list[InsightCandidate]:
    rows = ctx.db.scalars(
        select(Approval)
        .where(
            Approval.organization_id == ctx.organization_id,
            Approval.status == ApprovalStatus.pending,
        )
        .order_by(Approval.created_at.asc())
        .limit(300)
    ).all()
    threshold = int(ctx.settings["approval_wait_hours"])
    results: list[InsightCandidate] = []
    for row in rows:
        waiting = _age_hours(ctx.now, row.created_at)
        if waiting < threshold:
            continue
        payload = row.payload if isinstance(row.payload, dict) else {}
        ids = {
            key: value
            for key, value in payload.items()
            if key.endswith("_id") and isinstance(value, str)
        }
        results.append(
            InsightCandidate(
                detector_id="approval_bottleneck",
                category=InsightCategory.operations,
                severity=_severity(waiting_hours=waiting),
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
                metrics={"waiting_hours": waiting, "threshold_hours": threshold},
                currency=None,
                deduplication_key=f"approval-bottleneck:{row.id}",
                suggested_investigation=(
                    "Review the exact recorded approval payload and current entity permissions."
                ),
                proposal_type="review_approval",
            )
        )
    return results


def _pipeline_concentration(ctx: DetectorContext) -> list[InsightCandidate]:
    rows = ctx.db.scalars(
        select(Opportunity)
        .where(
            Opportunity.organization_id == ctx.organization_id, Opportunity.archived_at.is_(None)
        )
        .limit(1000)
    ).all()
    grouped: dict[tuple[uuid.UUID, str], float] = {}
    totals: dict[str, float] = {}
    for row in rows:
        if (
            not _open_opportunity(row)
            or row.company_id is None
            or row.value is None
            or row.value <= 0
        ):
            continue
        key = (row.company_id, row.currency.upper())
        grouped[key] = grouped.get(key, 0.0) + float(row.value)
        totals[row.currency.upper()] = totals.get(row.currency.upper(), 0.0) + float(row.value)
    threshold = float(ctx.settings["pipeline_concentration_threshold"])
    results: list[InsightCandidate] = []
    for (company_id, currency), value in grouped.items():
        denominator = totals[currency]
        share = value / denominator if denominator else 0.0
        if share < threshold:
            continue
        customer = ctx.companies.get(company_id, "Unknown customer")
        results.append(
            InsightCandidate(
                detector_id="pipeline_concentration",
                category=InsightCategory.sales,
                severity=InsightSeverity.high if share >= 0.75 else InsightSeverity.medium,
                title=f"Pipeline concentration: {customer}",
                description=(
                    f"{customer} represents {share:.0%} of the current open {currency} "
                    "pipeline. This is a concentration measure, not a prediction of future loss."
                ),
                evidence=[
                    _evidence(
                        "company",
                        company_id,
                        {
                            "name": customer,
                            "open_pipeline_value": round(value, 2),
                            "currency": currency,
                            "aggregation_period": "current open pipeline snapshot",
                        },
                    )
                ],
                affected_entities=[_entity("customer", company_id, customer)],
                metrics={
                    "customer_value": round(value, 2),
                    "currency_total": round(denominator, 2),
                    "share": round(share, 6),
                    "threshold": threshold,
                    "period": "current_open_pipeline_snapshot",
                    "aggregation_period": "current open pipeline snapshot",
                },
                currency=currency,
                deduplication_key=f"pipeline-concentration:{company_id}:{currency}",
                suggested_investigation=(
                    "Review the open opportunities contributing to this currency-specific "
                    "concentration."
                ),
                proposal_type="review_pipeline_concentration",
            )
        )
    return results


def _overdue_tasks(ctx: DetectorContext) -> list[InsightCandidate]:
    rows = ctx.db.scalars(
        select(WorkflowTask)
        .where(
            WorkflowTask.organization_id == ctx.organization_id,
            WorkflowTask.status != "completed",
            WorkflowTask.due_at.is_not(None),
            WorkflowTask.due_at < ctx.now,
            WorkflowTask.opportunity_id.is_(None),
        )
        .order_by(WorkflowTask.due_at.asc())
        .limit(500)
    ).all()
    results: list[InsightCandidate] = []
    for task in rows:
        overdue = _age_days(ctx.now, task.due_at)
        assignee = (
            ctx.users.get(task.assignee_user_id, "Unassigned")
            if task.assignee_user_id
            else "Unassigned"
        )
        results.append(
            InsightCandidate(
                detector_id="overdue_operational_task",
                category=InsightCategory.operations,
                severity=_severity(overdue_days=overdue),
                title=f"Operational task overdue: {task.title}",
                description=(
                    f"This incomplete operational task is {overdue:g} day(s) overdue and "
                    f"assigned to {assignee}."
                ),
                evidence=[
                    _evidence(
                        "workflow_task",
                        task.id,
                        {
                            "title": task.title,
                            "status": task.status,
                            "priority": task.priority,
                            "due_at": task.due_at.isoformat() if task.due_at else None,
                            "assignee_user_id": str(task.assignee_user_id)
                            if task.assignee_user_id
                            else None,
                        },
                    )
                ],
                affected_entities=[
                    _entity("task", task.id, task.title),
                    _entity("owner", task.assignee_user_id, assignee)
                    if task.assignee_user_id
                    else {"type": "owner", "id": None, "label": assignee},
                ],
                metrics={"overdue_days": overdue, "priority": task.priority},
                currency=None,
                deduplication_key=f"overdue-operational-task:{task.id}",
                suggested_investigation="Review the task status, assignee, and related records.",
                proposal_type="prepare_task_follow_up",
            )
        )
    return results


DETECTORS: tuple[DetectorSpec, ...] = (
    DetectorSpec(
        "overdue_opportunity_follow_up",
        "Open opportunities with overdue associated follow-up tasks",
        InsightCategory.sales,
        ("opportunities", "workflow_tasks"),
        {"follow_up_inactivity_days": 1},
        _overdue_followups,
        "member",
    ),
    DetectorSpec(
        "stalled_opportunity",
        "Open opportunities beyond recorded activity threshold",
        InsightCategory.sales,
        ("opportunities", "interactions"),
        {"stalled_opportunity_days": 14},
        _stalled_opportunities,
        "member",
    ),
    DetectorSpec(
        "unassigned_lead",
        "Active leads without an owner",
        InsightCategory.sales,
        ("leads",),
        {},
        _unassigned_leads,
        "member",
    ),
    DetectorSpec(
        "unresolved_customer_inquiry",
        "Open conversations waiting for a staff response",
        InsightCategory.customer,
        ("inbox_conversations", "inbox_messages"),
        {"inquiry_response_hours": 24},
        _unresolved_inquiries,
        "member",
    ),
    DetectorSpec(
        "workflow_failure",
        "Recorded failed or needs-attention workflow runs",
        InsightCategory.operations,
        ("workflow_runs",),
        {},
        _workflow_failures,
        "member",
    ),
    DetectorSpec(
        "approval_bottleneck",
        "Pending approvals beyond the waiting threshold",
        InsightCategory.operations,
        ("approvals",),
        {"approval_wait_hours": 24},
        _approval_bottlenecks,
        "member",
    ),
    DetectorSpec(
        "pipeline_concentration",
        "Currency-safe concentration of open pipeline by customer",
        InsightCategory.sales,
        ("opportunities",),
        {"pipeline_concentration_threshold": 0.5},
        _pipeline_concentration,
        "member",
    ),
    DetectorSpec(
        "overdue_operational_task",
        "Incomplete non-opportunity tasks past due",
        InsightCategory.operations,
        ("workflow_tasks",),
        {},
        _overdue_tasks,
        "member",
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
        }
        for item in DETECTORS
    ]


def _passes_severity(candidate: InsightCandidate, settings: dict[str, Any]) -> bool:
    minimum = str(settings.get("minimum_severity", "low"))
    return SEVERITY_RANK[candidate.severity.value] >= SEVERITY_RANK.get(minimum, 0)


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
        configured = {
            row.detector_id: row.enabled
            for row in db.scalars(
                select(InsightDetectorConfig).where(
                    InsightDetectorConfig.organization_id == organization_id
                )
            ).all()
        }
        candidates = [
            candidate
            for spec in DETECTORS
            if configured.get(spec.detector_id, True)
            for candidate in spec.evaluate(ctx)
            if _passes_severity(candidate, ctx.settings)
        ]
        by_key: dict[str, InsightCandidate] = {}
        for candidate in candidates:
            by_key[candidate.deduplication_key] = candidate
        current = list(
            db.scalars(select(Insight).where(Insight.organization_id == organization_id)).all()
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
                db.add(
                    InsightLifecycleEvent(
                        organization_id=organization_id,
                        insight_id=row.id,
                        event_type=InsightEventType.detected,
                        detail={
                            "detector_id": candidate.detector_id,
                            "detector_version": DETECTOR_VERSION,
                        },
                    )
                )
                run.created_insights += 1
                trigger_insights.append(row)
                continue
            was_inactive = row.lifecycle_state in {InsightState.dismissed, InsightState.resolved}
            if was_inactive:
                row.lifecycle_state = InsightState.active
                row.dismissed_by = None
                row.dismissed_at = None
                row.resolved_at = None
                row.resolution_reason = None
                event_type = InsightEventType.recurred
            else:
                event_type = InsightEventType.refreshed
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
            db.add(
                InsightLifecycleEvent(
                    organization_id=organization_id,
                    insight_id=row.id,
                    event_type=event_type,
                    detail={
                        "detector_id": candidate.detector_id,
                        "severity": candidate.severity.value,
                    },
                )
            )
            run.updated_insights += 1
            if was_inactive:
                trigger_insights.append(row)
        for row in current:
            if row.deduplication_key in by_key or row.lifecycle_state not in {
                InsightState.active,
                InsightState.acknowledged,
            }:
                continue
            row.lifecycle_state = InsightState.resolved
            row.resolved_at = now
            row.resolution_reason = "The detector no longer found the source condition."
            db.add(
                InsightLifecycleEvent(
                    organization_id=organization_id,
                    insight_id=row.id,
                    event_type=InsightEventType.resolved,
                    detail={"reason": row.resolution_reason},
                )
            )
            run.resolved_insights += 1
        run.evaluated_records = len(candidates)
        run.status = DetectionRunStatus.completed
        run.finished_at = datetime.now(UTC)
        db.commit()
        db.refresh(run)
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


def list_insights(
    db: Session,
    organization_id: uuid.UUID,
    *,
    page: int,
    page_size: int,
    category: InsightCategory | None,
    severity: InsightSeverity | None,
    state: InsightState | None,
    detector_id: str | None,
    sort: str,
) -> tuple[list[Insight], int]:
    filters: list[Any] = [Insight.organization_id == organization_id]
    if category is not None:
        filters.append(Insight.category == category)
    if severity is not None:
        filters.append(Insight.severity == severity)
    if state is not None:
        filters.append(Insight.lifecycle_state == state)
    if detector_id is not None:
        if detector_id not in DETECTOR_MAP:
            raise AppError(422, "invalid_detector", "Unsupported insight detector")
        filters.append(Insight.detector_id == detector_id)
    safe_page = max(1, page)
    safe_size = min(max(1, page_size), 100)
    total = int(db.scalar(select(func.count()).select_from(Insight).where(*filters)) or 0)
    priority = case(
        (Insight.severity == InsightSeverity.critical, 0),
        (Insight.severity == InsightSeverity.high, 1),
        (Insight.severity == InsightSeverity.medium, 2),
        else_=3,
    )
    order = Insight.updated_at.desc() if sort == "recent" else priority.asc()
    rows = list(
        db.scalars(
            select(Insight)
            .where(*filters)
            .order_by(order, Insight.created_at.desc())
            .offset((safe_page - 1) * safe_size)
            .limit(safe_size)
        ).all()
    )
    return rows, total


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
            .order_by(InsightLifecycleEvent.created_at.desc())
            .limit(100)
        ).all()
    )


def transition(
    db: Session,
    organization_id: uuid.UUID,
    insight_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    state: InsightState,
) -> Insight:
    row = get_insight(db, organization_id, insight_id)
    if state == InsightState.acknowledged:
        row.acknowledged_by = actor_user_id
        row.acknowledged_at = datetime.now(UTC)
        event = InsightEventType.acknowledged
    elif state == InsightState.dismissed:
        row.dismissed_by = actor_user_id
        row.dismissed_at = datetime.now(UTC)
        row.resolution_reason = "Dismissed by a workspace member."
        event = InsightEventType.dismissed
    else:
        raise AppError(
            422, "invalid_insight_transition", "Only acknowledge or dismiss is supported"
        )
    row.lifecycle_state = state
    db.add(
        InsightLifecycleEvent(
            organization_id=organization_id,
            insight_id=row.id,
            actor_user_id=actor_user_id,
            event_type=event,
            detail={"state": state.value},
        )
    )
    db.commit()
    db.refresh(row)
    return row


def config(db: Session, organization_id: uuid.UUID) -> dict[str, Any]:
    return {
        "settings": _settings(db, organization_id),
        "detector_ids": [item.detector_id for item in DETECTORS],
    }


def save_config(
    db: Session, organization_id: uuid.UUID, actor_user_id: uuid.UUID, values: dict[str, Any]
) -> dict[str, Any]:
    settings = _settings(db, organization_id)
    for key, value in values.items():
        if value is not None:
            settings[key] = value.value if isinstance(value, enum.Enum) else value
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
    return config(db, organization_id)


def current_investigation(
    db: Session, organization_id: uuid.UUID, insight_id: uuid.UUID, actor_user_id: uuid.UUID
) -> dict[str, Any]:
    row = get_insight(db, organization_id, insight_id)
    current_state: dict[str, Any] = {
        "lifecycle_state": _enum_text(row.lifecycle_state),
        "last_observed_at": row.last_observed_at.isoformat(),
        "source_records": [],
    }
    for entity in row.affected_entities:
        if not isinstance(entity, dict) or not entity.get("id"):
            continue
        try:
            source_id = uuid.UUID(str(entity["id"]))
        except ValueError:
            continue
        source_type = str(entity.get("type"))
        source: Any | None = None
        if source_type == "opportunity":
            source = db.scalar(
                select(Opportunity).where(
                    Opportunity.id == source_id,
                    Opportunity.organization_id == organization_id,
                )
            )
        elif source_type == "lead":
            source = db.scalar(
                select(Lead).where(Lead.id == source_id, Lead.organization_id == organization_id)
            )
        elif source_type == "task":
            source = db.scalar(
                select(WorkflowTask).where(
                    WorkflowTask.id == source_id,
                    WorkflowTask.organization_id == organization_id,
                )
            )
        elif source_type == "conversation":
            source = db.scalar(
                select(InboxConversation).where(
                    InboxConversation.id == source_id,
                    InboxConversation.organization_id == organization_id,
                )
            )
        elif source_type == "workflow_run":
            source = db.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.id == source_id,
                    WorkflowRun.organization_id == organization_id,
                )
            )
        elif source_type == "approval":
            source = db.scalar(
                select(Approval).where(
                    Approval.id == source_id,
                    Approval.organization_id == organization_id,
                )
            )
        elif source_type == "customer":
            source = db.scalar(
                select(Company).where(
                    Company.id == source_id,
                    Company.organization_id == organization_id,
                )
            )
        else:
            continue
        current_state["source_records"].append(
            {
                "type": source_type,
                "id": str(source_id),
                "present": source is not None,
                "status": _enum_text(getattr(source, "status", "present"))
                if source is not None
                else "missing",
            }
        )
    db.add(
        InsightLifecycleEvent(
            organization_id=organization_id,
            insight_id=row.id,
            actor_user_id=actor_user_id,
            event_type=InsightEventType.investigation_started,
            detail={"source_count": len(current_state["source_records"])},
        )
    )
    db.commit()
    question = row.suggested_investigation
    return {
        "insight_id": row.id,
        "question": question,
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
