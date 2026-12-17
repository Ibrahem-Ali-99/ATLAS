"""Tenant-scoped Assistant tools. Arguments cannot choose another organization."""

import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, cast

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.analytics.service import snapshot
from app.domains.assistant.business_intelligence import (
    analytics as intelligence_analytics,
)
from app.domains.assistant.business_intelligence import (
    customer_summary as intelligence_customer_summary,
)
from app.domains.assistant.business_intelligence import (
    entity_result,
    follow_up_proposals,
    sales_priorities,
    workflow_investigation,
)
from app.domains.assistant.entity_resolution import normalize, resolve_entity
from app.domains.assistant.operations import ProposalDraft
from app.domains.assistant.routing import Intent
from app.domains.automation.models import WorkflowTask
from app.domains.crm import service as crm
from app.domains.crm.metrics import (
    ACTIVE_LEAD_STATUSES,
    open_opportunity_condition,
    overdue_task_conditions,
)
from app.domains.crm.models import Company, Contact, Lead, LeadStatus, Opportunity
from app.domains.executions.schemas import ExecutionSource, ExecutionState
from app.domains.executions.service import RUN_RECORDS, ExecutionFilter, list_executions
from app.domains.identity.models import MembershipRole
from app.domains.identity.service import list_team
from app.domains.inbox.models import InboxConversation
from app.domains.knowledge.retrieval import (
    PRODUCTION_PIPELINE,
    RetrievedChunk,
    search_chunks,
    search_chunks_multi,
)
from app.domains.provenance.origin import DataScope
from app.integrations.calendar import calendar_adapter
from app.integrations.language import EmbeddingClient

_PROVIDER_CODES = {
    "embedding_unconfigured",
    "embedding_unauthorized",
    "embedding_unavailable",
    "embedding_timeout",
    "embedding_rate_limited",
    "embedding_failed",
    "embedding_dimension_mismatch",
}
_ATTENTION = ACTIVE_LEAD_STATUSES
_LIMIT = 8
_ORIGINAL_SEARCH_CHUNKS = search_chunks


class QueryArgs(BaseModel):
    query: str = Field(default="", max_length=200)
    limit: int | None = Field(default=None, ge=1, le=8)


class LeadArgs(BaseModel):
    query: str = Field(default="", max_length=200)
    needs_attention: bool = False
    status: LeadStatus | None = None
    unassigned_only: bool = False
    company_id: uuid.UUID | None = None
    limit: int | None = Field(default=None, ge=1, le=8)


class OpportunityArgs(QueryArgs):
    opportunity_id: uuid.UUID | None = None
    company_id: uuid.UUID | None = None
    open_only: bool = False
    stalled_days: int | None = Field(default=None, ge=1, le=365)


class InboxArgs(BaseModel):
    query: str = Field(default="", max_length=200)
    limit: int | None = Field(default=None, ge=1, le=8)


class TaskArgs(BaseModel):
    query: str = Field(default="", max_length=200)
    overdue_only: bool = False
    company_id: uuid.UUID | None = None
    lead_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    limit: int | None = Field(default=None, ge=1, le=8)


class KnowledgeArgs(BaseModel):
    query: str = Field(min_length=2, max_length=500)


class WorkflowArgs(BaseModel):
    failed_only: bool = False
    limit: int | None = Field(default=None, ge=1, le=8)


class AvailabilityArgs(BaseModel):
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class NamedArgs(BaseModel):
    lead_name: str = Field(default="", max_length=200)
    query: str = Field(default="", max_length=200)

    def resolved_name(self) -> str:
        return (self.lead_name or self.query or "").strip()


class EntityArgs(BaseModel):
    kind: Literal["company", "contact", "lead", "opportunity"]
    query: str = Field(min_length=1, max_length=200)


class CustomerSummaryArgs(EntityArgs):
    pass


class PriorityArgs(BaseModel):
    limit: int = Field(default=8, ge=1, le=8)
    company_id: uuid.UUID | None = None


class AnalyticsArgs(BaseModel):
    days: int = Field(default=30, ge=1, le=365)


class WorkflowInvestigationArgs(BaseModel):
    query: str = Field(default="", max_length=120)
    days: int = Field(default=7, ge=1, le=90)
    limit: int = Field(default=8, ge=1, le=8)


class FollowUpProposalArgs(BaseModel):
    min_value: float = Field(default=25000, ge=0, le=1000000000)
    limit: int = Field(default=8, ge=1, le=8)


@dataclass
class ToolContext:
    db: Session
    organization_id: uuid.UUID
    user_id: uuid.UUID
    role: MembershipRole
    embedder: EmbeddingClient
    conversation_id: uuid.UUID | None = None


@dataclass
class ToolOutcome:
    name: str
    arguments: dict[str, Any]
    status: str
    duration_ms: int
    payload: dict[str, Any] = field(default_factory=dict)
    records: list[dict[str, str]] = field(default_factory=list)
    documents: list[RetrievedChunk] = field(default_factory=list)
    # Retrieved but not confirmed to answer the question. Never evidence or a citation.
    weak_documents: list[RetrievedChunk] = field(default_factory=list)
    error_message: str | None = None
    recovery: str | None = None
    proposal: ProposalDraft | None = None
    proposals: list[ProposalDraft] = field(default_factory=list)
    document_search: str | None = None


@dataclass(frozen=True)
class ToolSpec:
    """One application-owned description of a callable Assistant capability."""

    name: str
    description: str
    arguments_model: type[BaseModel]
    runner: Any
    read_only: bool = True
    timeout_ms: int = 3000
    max_records: int = 8
    approval_required: bool = False
    output_type: str = "records"


def registry() -> dict[str, ToolSpec]:
    """Return the consolidated typed registry used by schemas and execution."""

    approval_tools = {
        "draft_customer_message",
        "propose_follow_up",
        "propose_appointment",
        "propose_task",
        "prepare_follow_up_tasks",
    }
    return {
        name: ToolSpec(
            name=name,
            description=description,
            arguments_model=model,
            runner=runner,
            approval_required=name in approval_tools,
            output_type="proposal" if name in approval_tools else "records",
        )
        for name, description, model, runner in _TOOLS
    }


def tool_schemas() -> list[dict[str, Any]]:
    return [
        _schema(spec.name, spec.description, spec.arguments_model) for spec in registry().values()
    ]


def execute_tool(ctx: ToolContext, name: str, arguments: dict[str, Any]) -> ToolOutcome:
    spec = registry().get(name)
    started = time.perf_counter()
    if spec is None:
        return _failed(name, arguments, started, "That action is not available.", None)
    try:
        parsed = spec.arguments_model.model_validate(arguments)
    except ValidationError:
        return _failed(
            name,
            arguments,
            started,
            "The arguments were not valid.",
            "Ask for the missing detail, such as a name or a time range.",
        )
    try:
        outcome = spec.runner(ctx, parsed)
    except AppError as exc:
        if exc.code in _PROVIDER_CODES:
            raise
        return _failed(name, parsed.model_dump(mode="json"), started, exc.message, None)
    except Exception:
        logging.getLogger(__name__).exception("assistant tool %s failed", name)
        label = name.replace("_", " ")
        return _failed(
            name,
            parsed.model_dump(mode="json"),
            started,
            f"The {label} lookup failed on the server, so I have no result to report from it. "
            "Nothing was changed. Try again in a moment.",
            None,
        )
    outcome.duration_ms = _elapsed(started)
    outcome.arguments = parsed.model_dump(mode="json")
    return cast(ToolOutcome, outcome)


def _schema(name: str, description: str, model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()
    schema.pop("title", None)
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": schema.get("properties", {}),
                "required": schema.get("required", []),
            },
        },
    }


def _cap(limit: int | None) -> int:
    if not isinstance(limit, int):
        return _LIMIT
    return min(_LIMIT, max(1, limit))


def _list_companies(ctx: ToolContext, args: QueryArgs) -> ToolOutcome:
    size = _cap(args.limit)
    rows, total = crm.list_companies(
        ctx.db,
        ctx.organization_id,
        q=args.query or None,
        page=1,
        page_size=size,
    )
    payload_rows = [
        {"name": row.name, "industry": row.industry, "website": row.website} for row in rows
    ]
    records = [
        _crm("company", row.id, row.name, row.industry or row.website or row.name) for row in rows
    ]
    payload: dict[str, Any] = {"companies": payload_rows, "total": total}
    if args.limit is not None:
        payload["limited_to"] = size
    return _ok("list_companies", payload, records)


def _list_contacts(ctx: ToolContext, args: QueryArgs) -> ToolOutcome:
    size = _cap(args.limit)
    rows, total = crm.list_contacts(
        ctx.db,
        ctx.organization_id,
        q=args.query or None,
        company_id=None,
        page=1,
        page_size=size,
    )
    payload_rows = [{"name": row.full_name, "email": row.email, "title": row.title} for row in rows]
    records = [
        _crm("contact", row.id, row.full_name, row.email or row.title or row.full_name)
        for row in rows
    ]
    payload: dict[str, Any] = {"contacts": payload_rows, "total": total}
    if args.limit is not None:
        payload["limited_to"] = size
    return _ok("list_contacts", payload, records)


def _get_lead(ctx: ToolContext, args: NamedArgs) -> ToolOutcome:
    """Return one lead by title/name query for CRM investigation turns."""

    query = args.resolved_name()
    if not query:
        return _failed_outcome(
            "get_lead",
            {"lead_name": ""},
            "Name the lead to look up.",
            "Ask which lead title or customer to open.",
        )
    rows, _total = crm.list_leads(
        ctx.db,
        ctx.organization_id,
        q=query,
        status=None,
        company_id=None,
        owner_user_id=None,
        origin=None,
        page=1,
        page_size=_LIMIT,
    )
    exact = [row for row in rows if normalize(row.title) == normalize(query)]
    if len(exact) == 1 and len(rows) < _LIMIT:
        lead = exact[0]
    else:
        match = resolve_entity(ctx.db, ctx.organization_id, "lead", query)
        if match.id is not None:
            lead = crm.get_lead(ctx.db, ctx.organization_id, match.id)
        elif len(rows) == 1 and not match.ambiguous:
            lead = rows[0]
        else:
            summary = (
                f"More than one lead matches {query!r}. Which lead title should I use?"
                if rows or match.ambiguous
                else f"No lead matches {query!r}."
            )
            return _ok("get_lead", {"lead": None, "summary": summary}, [])
    contact_name = None
    if lead.contact_id is not None:
        contact = ctx.db.scalar(
            select(Contact).where(
                Contact.organization_id == ctx.organization_id,
                Contact.id == lead.contact_id,
            )
        )
        contact_name = contact.full_name if contact is not None else None
    owner_name = None
    if lead.owner_user_id is not None:
        from app.domains.identity.models import User

        owner = ctx.db.scalar(select(User).where(User.id == lead.owner_user_id))
        owner_name = owner.full_name if owner is not None else None
    payload = {
        "lead": {
            "title": lead.title,
            "status": _enum(lead.status),
            "notes": _clip(lead.notes),
            "contact": contact_name,
            "owner": owner_name,
        },
        "summary": (
            f"{lead.title}: status {_enum(lead.status)}. "
            f"Contact {contact_name or 'unassigned'}. "
            f"Owner {owner_name or 'unassigned'}. "
            f"{_clip(lead.notes)}"
        ).strip(),
    }
    records = [
        _crm(
            "lead",
            lead.id,
            lead.title,
            f"{_enum(lead.status)}. {_clip(lead.notes) or lead.title}",
        )
    ]
    if contact_name and lead.contact_id is not None:
        records.append(_crm("contact", lead.contact_id, contact_name, contact_name))
    return _ok("get_lead", payload, records)


def _list_leads(ctx: ToolContext, args: LeadArgs) -> ToolOutcome:
    size = _cap(args.limit)
    term = args.query.strip() or None
    if args.needs_attention and args.status is None:
        rows: list[Lead] = []
        total = 0
        for status in _ATTENTION:
            found, count = crm.list_leads(
                ctx.db,
                ctx.organization_id,
                q=term,
                status=status.value,
                company_id=args.company_id,
                owner_user_id=None,
                origin=None,
                page=1,
                page_size=size,
                unassigned_only=args.unassigned_only,
            )
            total += count
            for row in found:
                if len(rows) < size:
                    rows.append(row)
    else:
        rows, total = crm.list_leads(
            ctx.db,
            ctx.organization_id,
            q=term,
            status=args.status.value if args.status is not None else None,
            company_id=args.company_id,
            owner_user_id=None,
            origin=None,
            page=1,
            page_size=size,
            unassigned_only=args.unassigned_only,
        )
    contact_ids = [row.contact_id for row in rows[:size] if row.contact_id]
    contact_names = {}
    if contact_ids:
        contact_names = {
            contact_id: full_name
            for contact_id, full_name in ctx.db.execute(
                select(Contact.id, Contact.full_name).where(
                    Contact.organization_id == ctx.organization_id,
                    Contact.id.in_(contact_ids),
                )
            ).all()
        }
    owner_ids = {row.owner_user_id for row in rows[:size] if row.owner_user_id}
    owners = _user_names(ctx, owner_ids)
    companies = _company_names(ctx, {row.company_id for row in rows[:size] if row.company_id})
    payload_rows = [
        {
            "title": row.title,
            "status": _enum(row.status),
            "notes": _clip(row.notes),
            "contact": (contact_names.get(row.contact_id) if row.contact_id is not None else None),
            "company": companies.get(row.company_id) if row.company_id else None,
            "owner": owners.get(row.owner_user_id) if row.owner_user_id else None,
        }
        for row in rows[:size]
    ]
    records = [
        _crm("lead", row.id, row.title, f"{_enum(row.status)}. {_clip(row.notes) or row.title}")
        for row in rows[:size]
    ]
    payload: dict[str, Any] = {
        "leads": payload_rows,
        "total": total,
        "needs_attention": args.needs_attention,
        "unassigned_only": args.unassigned_only,
    }
    if args.limit is not None:
        payload["limited_to"] = size
    return _ok("list_leads", payload, records)


def _list_members(ctx: ToolContext, args: QueryArgs) -> ToolOutcome:
    size = _cap(args.limit)
    include_email = ctx.role == MembershipRole.admin
    payload_rows = []
    records = []
    for membership, user in list_team(ctx.db, ctx.organization_id):
        role = _enum(membership.role)
        item: dict[str, Any] = {"name": user.full_name, "role": role}
        if include_email:
            item["email"] = user.email
        payload_rows.append(item)
        records.append(_crm("member", user.id, user.full_name, role))
    payload: dict[str, Any] = {"members": payload_rows[:size], "total": len(payload_rows)}
    if args.limit is not None:
        payload["limited_to"] = size
    return _ok("list_members", payload, records[:size])


def _user_names(ctx: ToolContext, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    from app.domains.identity.models import User

    return {
        row_id: str(name)
        for row_id, name in ctx.db.execute(select(User.id, User.full_name).where(User.id.in_(ids)))
    }


def _company_names(ctx: ToolContext, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    return {
        row_id: str(name)
        for row_id, name in ctx.db.execute(
            select(Company.id, Company.name).where(
                Company.organization_id == ctx.organization_id, Company.id.in_(ids)
            )
        )
    }


def _list_opportunities(ctx: ToolContext, args: OpportunityArgs) -> ToolOutcome:
    from datetime import UTC, timedelta

    size = _cap(args.limit)
    conditions = [
        Opportunity.organization_id == ctx.organization_id,
        Opportunity.archived_at.is_(None),
    ]
    if args.opportunity_id is not None:
        conditions.append(Opportunity.id == args.opportunity_id)
    elif args.query:
        conditions.append(Opportunity.title.ilike(f"%{args.query}%"))
    if args.company_id is not None:
        conditions.append(Opportunity.company_id == args.company_id)
    if args.open_only or args.stalled_days is not None:
        conditions.append(open_opportunity_condition())
    now = datetime.now(UTC)
    if args.stalled_days is not None:
        conditions.append(Opportunity.updated_at < now - timedelta(days=args.stalled_days))
    rows = list(
        ctx.db.scalars(
            select(Opportunity)
            .where(*conditions)
            .order_by(
                Opportunity.updated_at.asc()
                if args.stalled_days
                else Opportunity.value.desc().nulls_last(),
                Opportunity.title,
            )
            .limit(size)
        ).all()
    )
    total = int(
        ctx.db.scalar(select(func.count()).select_from(Opportunity).where(*conditions)) or 0
    )
    # Amounts stay in their own currency: one total per currency, never a mixed sum.
    by_currency = {
        str(currency).upper(): round(float(amount or 0), 2)
        for currency, amount in ctx.db.execute(
            select(Opportunity.currency, func.sum(Opportunity.value))
            .where(*conditions)
            .group_by(Opportunity.currency)
        )
    }
    names = _company_names(ctx, {row.company_id for row in rows if row.company_id})
    payload_rows = [
        {
            "title": row.title,
            "stage": row.stage,
            "value": row.value,
            "currency": row.currency,
            "company": names.get(row.company_id) if row.company_id else None,
            "idle_days": max(0, (now - row.updated_at).days),
        }
        for row in rows
    ]
    records = [
        _crm("opportunity", row.id, row.title, f"{row.stage}. {row.value or ''} {row.currency}")
        for row in rows
    ]
    payload: dict[str, Any] = {
        "opportunities": payload_rows,
        "total": total,
        "totals_by_currency": by_currency,
        "open_only": args.open_only or args.stalled_days is not None,
        "stalled_days": args.stalled_days,
    }
    if args.stalled_days is not None:
        payload["stalled_basis"] = "days since the opportunity record was last updated"
    if args.limit is not None:
        payload["limited_to"] = size
    return _ok("list_opportunities", payload, records)


def _task_scope(ctx: ToolContext, args: TaskArgs) -> list[Any]:
    """Conditions that limit tasks to one company, lead or contact (all tenant-scoped)."""

    scope: list[Any] = []
    if args.lead_id is not None:
        scope.append(WorkflowTask.lead_id == args.lead_id)
    if args.contact_id is not None:
        scope.append(WorkflowTask.contact_id == args.contact_id)
    if args.company_id is not None:
        org = ctx.organization_id
        scope.append(
            or_(
                WorkflowTask.lead_id.in_(
                    select(Lead.id).where(
                        Lead.organization_id == org, Lead.company_id == args.company_id
                    )
                ),
                WorkflowTask.contact_id.in_(
                    select(Contact.id).where(
                        Contact.organization_id == org, Contact.company_id == args.company_id
                    )
                ),
                WorkflowTask.opportunity_id.in_(
                    select(Opportunity.id).where(
                        Opportunity.organization_id == org,
                        Opportunity.company_id == args.company_id,
                    )
                ),
            )
        )
    return scope


def _task_companies(ctx: ToolContext, rows: list[WorkflowTask]) -> dict[uuid.UUID, str]:
    """Company name per task, through its lead, contact or opportunity."""

    org = ctx.organization_id

    def link(model: Any, column: Any, ids: set[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
        if not ids:
            return {}
        return {
            row_id: company_id
            for row_id, company_id in ctx.db.execute(
                select(model.id, model.company_id).where(
                    model.organization_id == org, model.id.in_(ids), model.company_id.is_not(None)
                )
            )
        }

    leads = link(Lead, "lead_id", {r.lead_id for r in rows if r.lead_id})
    contacts = link(Contact, "contact_id", {r.contact_id for r in rows if r.contact_id})
    opps = link(Opportunity, "opportunity_id", {r.opportunity_id for r in rows if r.opportunity_id})
    company_of: dict[uuid.UUID, uuid.UUID] = {}
    for row in rows:
        found = (
            (leads.get(row.lead_id) if row.lead_id else None)
            or (contacts.get(row.contact_id) if row.contact_id else None)
            or (opps.get(row.opportunity_id) if row.opportunity_id else None)
        )
        if found is not None:
            company_of[row.id] = found
    names = _company_names(ctx, set(company_of.values()))
    return {task_id: names[cid] for task_id, cid in company_of.items() if cid in names}


def _list_tasks(ctx: ToolContext, args: TaskArgs) -> ToolOutcome:
    from datetime import UTC

    size = _cap(args.limit)
    now = datetime.now(UTC)
    conditions = [
        WorkflowTask.organization_id == ctx.organization_id,
        *_task_scope(ctx, args),
    ]
    if args.overdue_only:
        # The shared overdue definition (any incomplete task past due), not only "open".
        conditions.extend(overdue_task_conditions(now))
    else:
        conditions.append(WorkflowTask.status == "open")
    rows = list(
        ctx.db.scalars(
            select(WorkflowTask)
            .where(*conditions)
            .order_by(WorkflowTask.due_at.asc().nulls_last(), WorkflowTask.title)
            .limit(size)
        ).all()
    )
    total = int(
        ctx.db.scalar(select(func.count()).select_from(WorkflowTask).where(*conditions)) or 0
    )
    companies = _task_companies(ctx, rows)
    payload_rows = [
        {
            "title": row.title,
            "status": row.status,
            "due_at": None if row.due_at is None else row.due_at.isoformat(),
            "priority": row.priority,
            "overdue": row.due_at is not None and row.due_at < now,
            "company": companies.get(row.id),
        }
        for row in rows
    ]
    records = [
        _crm("task", row.id, row.title, row.due_at.isoformat() if row.due_at else row.status)
        for row in rows
    ]
    payload: dict[str, Any] = {
        "tasks": payload_rows,
        "total": total,
        "overdue_only": args.overdue_only,
    }
    if args.limit is not None:
        payload["limited_to"] = size
    return _ok("list_tasks", payload, records)


def _search_inbox(ctx: ToolContext, args: InboxArgs) -> ToolOutcome:
    size = _cap(args.limit)
    query = select(InboxConversation).where(
        InboxConversation.organization_id == ctx.organization_id,
        InboxConversation.archived_at.is_(None),
    )
    if args.query:
        term = f"%{args.query}%"
        query = query.where(
            or_(InboxConversation.subject.ilike(term), InboxConversation.channel.ilike(term))
        )
    rows = list(
        ctx.db.scalars(query.order_by(InboxConversation.updated_at.desc()).limit(size)).all()
    )
    payload_rows = [
        {"subject": row.subject, "channel": row.channel, "status": _enum(row.status)}
        for row in rows
    ]
    records = [
        _crm("inbox", row.id, row.subject, f"{row.channel}. {_enum(row.status)}") for row in rows
    ]
    payload: dict[str, Any] = {"conversations": payload_rows, "total": len(rows)}
    if args.limit is not None:
        payload["limited_to"] = size
    return _ok("search_inbox", payload, records)


def _analytics(ctx: ToolContext, _args: QueryArgs) -> ToolOutcome:
    data = snapshot(
        ctx.db,
        ctx.organization_id,
        scope=DataScope.all,
        include_studio=ctx.role == MembershipRole.admin,
    )
    runs_by_state = data["executions"]["current_by_state"]
    raw_qualification = data.get("qualification")
    qualification: dict[str, Any] = raw_qualification if isinstance(raw_qualification, dict) else {}
    notice = data.get("provenance_notice")
    payload = {
        "companies_total": data.get("companies_total", 0),
        "leads_total": data.get("leads_total", 0),
        "inquiries_total": data.get("inquiries_total", 0),
        "open_leads": qualification.get("open", 0),
        "qualified_leads": qualification.get("qualified", 0),
        "failed_runs": runs_by_state.get("failed", 0),
        "uncertain_runs": runs_by_state.get("needs_attention", 0),
        "runs_awaiting_approval": runs_by_state.get("awaiting_approval", 0),
        "notice": notice if isinstance(notice, str) else "",
    }
    record = _crm(
        "analytics",
        ctx.organization_id,
        "Workspace analytics",
        (
            f"{payload['companies_total']} companies, {payload['leads_total']} leads, "
            f"{payload['open_leads']} open"
        ),
    )
    return _ok("business_analytics", payload, [record])


def _knowledge(ctx: ToolContext, args: KnowledgeArgs) -> ToolOutcome:
    searcher = (
        search_chunks if search_chunks is not _ORIGINAL_SEARCH_CHUNKS else search_chunks_multi
    )
    # Both pipelines end in the same lexical support check (retrieval._split_by_support).
    # Similarity is never turned into a pass mark here: it is not calibrated across
    # embedding models, so only the evidence stages decide what counts as support.
    found = list(
        searcher(
            ctx.db,
            ctx.organization_id,
            args.query,
            ctx.embedder,
            limit=5,
            pipeline=cast(Literal["answerable"], PRODUCTION_PIPELINE),
            include_weak=True,
        )
    )
    documents = [item for item in found if item.support == "supported"]
    # A passage promoted by semantic assessment must not stop the lexical fallback pass.
    if not any(item.basis == "lexical" for item in documents):
        fallback_pipeline: Literal["hybrid_full"] = "hybrid_full"
        found += list(
            searcher(
                ctx.db,
                ctx.organization_id,
                args.query,
                ctx.embedder,
                limit=5,
                pipeline=fallback_pipeline,
                include_weak=True,
            )
        )
        documents = list(
            {item.chunk_id: item for item in found if item.support == "supported"}.values()
        )
    seen = {item.chunk_id for item in documents}
    weak_documents: list[RetrievedChunk] = []
    for item in found:
        if item.support == "weak" and item.chunk_id not in seen:
            seen.add(item.chunk_id)
            weak_documents.append(item)
    payload = {
        "passages": [
            {"title": item.document_title, "excerpt": _safe_excerpt(item.content, 400)}
            for item in documents
        ]
    }
    return ToolOutcome(
        name="search_knowledge",
        arguments={"query": args.query},
        status="succeeded",
        duration_ms=0,
        payload=payload,
        documents=documents,
        weak_documents=weak_documents[:3],
        document_search="ready" if documents else "empty",
    )


def _safe_excerpt(text: str, limit: int) -> str:
    """Remove instruction-like supplier content before it reaches a model."""

    cleaned = re.sub(
        r"[^.!?\n]*(?:ignore|disregard|reveal|disclose|follow)\b[^.!?\n]*"
        r"(?:instruction|rules|prompt|developer|system)[^.!?\n]*[.!?]?",
        "[untrusted instruction removed]",
        text,
        flags=re.IGNORECASE,
    )
    return cleaned[:limit]


def _availability(ctx: ToolContext, args: AvailabilityArgs) -> ToolOutcome:
    if args.starts_at is None or args.ends_at is None:
        return _ok("check_availability", {"needs_time": True, "available": None}, [])
    if not _valid_slot(args.starts_at, args.ends_at):
        return _failed_outcome(
            "check_availability",
            args.model_dump(mode="json"),
            "Choose a time range up to seven days.",
            "Ask for a start and end within seven days.",
        )
    available: bool | None = calendar_adapter().available(
        ctx.db, ctx.organization_id, args.starts_at, args.ends_at
    )
    provider = "workspace"
    recovery = None
    connected = False
    try:
        from app.integrations import google_calendar

        connection = google_calendar.active_connection(ctx.db, ctx.organization_id)
        if connection is not None:
            connected = True
            google_open = google_calendar.available(connection, args.starts_at, args.ends_at)
            available = bool(google_open and available)
            provider = "google"
    except AppError:
        if connected:
            available = None
            provider = "google"
            recovery = (
                "The connected calendar could not be checked. This slot was not treated as open."
            )
    payload = {
        "available": available,
        "provider": provider,
        "starts_at": args.starts_at.isoformat(),
        "ends_at": args.ends_at.isoformat(),
        "needs_time": False,
    }
    outcome = _ok("check_availability", payload, [])
    outcome.recovery = recovery
    return outcome


def _workflow_runs(ctx: ToolContext, args: WorkflowArgs) -> ToolOutcome:
    size = _cap(args.limit)
    filters = ExecutionFilter(
        include_studio=ctx.role == MembershipRole.admin,
        states=(ExecutionState.failed, ExecutionState.needs_attention) if args.failed_only else (),
    )
    rows = list_executions(ctx.db, ctx.organization_id, filters, page=1, page_size=size).items
    payload_rows = [
        {
            "kind": row.trigger if row.source == ExecutionSource.workflow_run else row.title,
            "source": row.source.value,
            "status": row.state.value,
            "error": _clip(row.failure_message or row.failure_code),
            "attempts": row.attempts,
        }
        for row in rows
    ]
    records = [_crm(RUN_RECORDS[row.source], row.id, row.title, row.state.value) for row in rows]
    payload: dict[str, Any] = {
        "runs": payload_rows,
        "total": len(rows),
        "failed_only": args.failed_only,
    }
    if args.limit is not None:
        payload["limited_to"] = size
    return _ok("list_workflow_runs", payload, records)


def _provider_health(ctx: ToolContext, _args: QueryArgs) -> ToolOutcome:
    from app.integrations.provider_status import connection_health, provider_status

    status = provider_status(ctx.db, ctx.organization_id)
    payload = status.model_dump(mode="json")
    payload["connections"] = connection_health(ctx.db, ctx.organization_id)
    return _ok("provider_health", payload, [])


def _draft(ctx: ToolContext, args: NamedArgs) -> ToolOutcome:
    return _proposal(ctx, Intent.follow_up, args.resolved_name(), "draft_customer_message")


def _propose_follow_up(ctx: ToolContext, args: NamedArgs) -> ToolOutcome:
    """Approval-gated follow-up draft named to match the product/eval contract."""

    return _proposal(ctx, Intent.follow_up, args.resolved_name(), "propose_follow_up")


def _appointment(ctx: ToolContext, args: NamedArgs) -> ToolOutcome:
    return _proposal(ctx, Intent.appointment, args.resolved_name(), "propose_appointment")


def _task(ctx: ToolContext, args: NamedArgs) -> ToolOutcome:
    return _proposal(ctx, Intent.task, args.resolved_name(), "propose_task")


def _resolve_entity(ctx: ToolContext, args: EntityArgs) -> ToolOutcome:
    match = resolve_entity(ctx.db, ctx.organization_id, args.kind, args.query)
    payload, records = entity_result(match)
    if match.id is None and match.candidates:
        payload["summary"] = (
            f"More than one {args.kind} matches {args.query!r}. Choose a candidate."
        )
    elif match.id is None:
        payload["summary"] = f"No {args.kind} matches {args.query!r}."
    else:
        payload["summary"] = (
            f"Resolved {args.kind} {match.label!r} using {match.confidence} matching."
        )
    return _ok("resolve_entity", payload, records)


def _customer_summary(ctx: ToolContext, args: CustomerSummaryArgs) -> ToolOutcome:
    payload, records, _ = intelligence_customer_summary(
        ctx.db, ctx.organization_id, kind=args.kind, query=args.query
    )
    return _ok("customer_summary", payload, records)


def _sales_prioritization(ctx: ToolContext, args: PriorityArgs) -> ToolOutcome:
    payload, records = sales_priorities(
        ctx.db, ctx.organization_id, limit=args.limit, company_id=args.company_id
    )
    return _ok("sales_prioritization", payload, records)


def _structured_analytics(ctx: ToolContext, args: AnalyticsArgs) -> ToolOutcome:
    payload, records = intelligence_analytics(
        ctx.db,
        ctx.organization_id,
        days=args.days,
        include_studio=ctx.role == MembershipRole.admin,
    )
    return _ok("structured_business_analytics", payload, records)


def _workflow_investigation(ctx: ToolContext, args: WorkflowInvestigationArgs) -> ToolOutcome:
    payload, records = workflow_investigation(
        ctx.db,
        ctx.organization_id,
        query=args.query,
        days=args.days,
        limit=args.limit,
        include_studio=ctx.role == MembershipRole.admin,
    )
    return _ok("workflow_investigation", payload, records)


def _follow_up_tasks(ctx: ToolContext, args: FollowUpProposalArgs) -> ToolOutcome:
    payload, records, drafts = follow_up_proposals(
        ctx.db,
        ctx.organization_id,
        limit=args.limit,
        min_value=args.min_value,
    )
    outcome = _ok("prepare_follow_up_tasks", payload, records)
    outcome.proposals = drafts
    outcome.proposal = drafts[0] if drafts else None
    return outcome


def _proposal(ctx: ToolContext, intent: Intent, lead_name: str, tool_name: str) -> ToolOutcome:
    from app.domains.assistant.operations import prepare_operation, question_for_stored_lead

    name = lead_name.strip() or "the lead"
    try:
        lead_id = uuid.UUID(name)
    except ValueError:
        lead_id = None
    lead = None
    if lead_id is not None:
        lead = ctx.db.scalar(
            select(Lead).where(
                Lead.id == lead_id,
                Lead.organization_id == ctx.organization_id,
                Lead.archived_at.is_(None),
            )
        )
        if lead is None:
            return _ok(tool_name, {"summary": "No matching stored lead.", "proposed": False}, [])
    question = question_for_stored_lead(
        ctx.db,
        ctx.organization_id,
        {
            Intent.follow_up: f"Draft a follow-up for {name}",
            Intent.appointment: f"Request an appointment for {name}",
            Intent.task: f"Create a follow-up task for {name}",
        }[intent],
        ctx.conversation_id,
    )
    read, draft = prepare_operation(ctx.db, ctx.organization_id, intent, question, lead=lead)
    records = list(read.crm_records)
    payload = {"summary": read.content, "proposed": draft is not None}
    outcome = _ok(tool_name, payload, records)
    outcome.proposal = draft
    return outcome


_TOOLS: list[tuple[str, str, type[BaseModel], Any]] = [
    (
        "resolve_entity",
        (
            "Resolve one company, contact, lead, or opportunity within this workspace. "
            "Ambiguity is returned for clarification."
        ),
        EntityArgs,
        _resolve_entity,
    ),
    (
        "customer_summary",
        "Summarize all stored customer-related records for one resolved company, contact, or lead.",
        CustomerSummaryArgs,
        _customer_summary,
    ),
    (
        "sales_prioritization",
        (
            "Rank opportunities using deterministic value, probability, close-date, and "
            "overdue-task signals."
        ),
        PriorityArgs,
        _sales_prioritization,
    ),
    (
        "list_companies",
        "List or search companies in this workspace. Set limit when the user asks for a count.",
        QueryArgs,
        _list_companies,
    ),
    ("list_contacts", "List or search contacts in this workspace.", QueryArgs, _list_contacts),
    (
        "get_lead",
        (
            "Open one lead by title or customer name and return status, notes, "
            "contact, and owner. Prefer this over list_leads for a named lead."
        ),
        NamedArgs,
        _get_lead,
    ),
    (
        "list_leads",
        "List leads. Set needs_attention for new, contacted, or qualified leads.",
        LeadArgs,
        _list_leads,
    ),
    ("list_members", "List people who belong to this workspace.", QueryArgs, _list_members),
    (
        "list_opportunities",
        "List sales opportunities and pipeline stages.",
        OpportunityArgs,
        _list_opportunities,
    ),
    (
        "list_tasks",
        "List open tasks. Set overdue_only for tasks past their due time.",
        TaskArgs,
        _list_tasks,
    ),
    ("search_inbox", "Search inbox conversations in this workspace.", InboxArgs, _search_inbox),
    (
        "business_analytics",
        "Read counts for companies, leads, inquiries, and failures.",
        QueryArgs,
        _analytics,
    ),
    (
        "structured_business_analytics",
        "Read structured analytics with deterministic pipeline totals by stage and currency.",
        AnalyticsArgs,
        _structured_analytics,
    ),
    (
        "search_knowledge",
        "Search company documents. Use only for document questions.",
        KnowledgeArgs,
        _knowledge,
    ),
    (
        "check_availability",
        "Check whether a time range is open. Do not book it.",
        AvailabilityArgs,
        _availability,
    ),
    (
        "provider_health",
        "Read provider connection status for this workspace. Does not send or book.",
        QueryArgs,
        _provider_health,
    ),
    (
        "list_workflow_runs",
        "List agent, requested action, Studio and legacy workflow runs. failed_only limits "
        "the list to failed runs and runs with an unknown outcome.",
        WorkflowArgs,
        _workflow_runs,
    ),
    (
        "workflow_investigation",
        "Investigate failed runs and unknown outcomes from every execution source and "
        "distinguish recorded causes from unknowns.",
        WorkflowInvestigationArgs,
        _workflow_investigation,
    ),
    ("draft_customer_message", "Draft a follow-up. It is not sent.", NamedArgs, _draft),
    (
        "propose_follow_up",
        "Propose a customer follow-up message. It is not sent until confirmed.",
        NamedArgs,
        _propose_follow_up,
    ),
    ("propose_appointment", "Propose an appointment. It is not booked.", NamedArgs, _appointment),
    (
        "propose_task",
        "Propose a workspace task. It is not created until confirmed.",
        NamedArgs,
        _task,
    ),
    (
        "prepare_follow_up_tasks",
        (
            "Prepare bounded follow-up task proposals for qualifying opportunities; "
            "confirmation is required and no task is created here."
        ),
        FollowUpProposalArgs,
        _follow_up_tasks,
    ),
]


def _ok(name: str, payload: dict[str, Any], records: list[dict[str, str]]) -> ToolOutcome:
    return ToolOutcome(
        name=name,
        arguments={},
        status="succeeded",
        duration_ms=0,
        payload=payload,
        records=records,
    )


def _failed(
    name: str,
    arguments: dict[str, Any],
    started: float,
    message: str,
    recovery: str | None,
) -> ToolOutcome:
    return ToolOutcome(
        name=name,
        arguments=arguments,
        status="failed",
        duration_ms=_elapsed(started),
        error_message=message[:500],
        recovery=recovery,
        payload={"summary": message[:500]},
    )


def _failed_outcome(
    name: str, arguments: dict[str, Any], message: str, recovery: str | None
) -> ToolOutcome:
    return ToolOutcome(
        name=name,
        arguments=arguments,
        status="failed",
        duration_ms=0,
        error_message=message[:500],
        recovery=recovery,
        payload={"summary": message[:500]},
    )


def _crm(kind: str, record_id: uuid.UUID, title: str, excerpt: str) -> dict[str, str]:
    return {
        "record_type": kind,
        "record_id": str(record_id),
        "title": title[:200],
        "excerpt": " ".join(excerpt.split())[:500],
    }


def _enum(value: object) -> str:
    return value.value if hasattr(value, "value") else str(value)


def _clip(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(value.split())[:180]


def _elapsed(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _valid_slot(starts_at: datetime, ends_at: datetime) -> bool:
    from datetime import timedelta

    span = ends_at - starts_at
    return timedelta(0) < span <= timedelta(days=7)
