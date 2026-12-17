"""Purpose-built, server-side CRM list views.

Every view filters, sorts and paginates over the complete matching dataset, resolves the display
names a table needs in the same query, and is scoped to the caller's organization. The write
endpoints and the plain list endpoints in ``crm.py`` are unchanged.

Business semantics used by the filters:

- Active leads are the lead statuses new, contacted and qualified (``crm.metrics``).
- Open opportunities are the ones whose stage is not won or lost.
- An overdue task is incomplete with a deadline in the past (the Analytics definition).
- An opportunity is "past its expected close" when it is open and the expected close date is
  before today. The Overview does not use this figure.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.domains.automation.models import WorkflowTask
from app.domains.crm.metrics import (
    ACTIVE_LEAD_STATUSES,
    open_opportunity_condition,
    overdue_task_conditions,
)
from app.domains.crm.models import (
    Company,
    Contact,
    Inquiry,
    Interaction,
    InteractionKind,
    Lead,
    LeadStatus,
    Opportunity,
)
from app.domains.crm.service import page_bounds
from app.domains.identity.dependencies import DbSession, Member
from app.domains.identity.models import User
from app.domains.provenance.origin import Origin

router = APIRouter(prefix="/organizations/{organization_id}/crm", tags=["crm-views"])

Archived = Literal["exclude", "only", "include"]
Direction = Literal["asc", "desc"]
TaskStatus = Literal["open", "in_progress", "completed"]
TaskPriority = Literal["low", "normal", "high", "urgent"]
PageNo = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]

_PRIORITY_RANK = case(
    (WorkflowTask.priority == "urgent", 4),
    (WorkflowTask.priority == "high", 3),
    (WorkflowTask.priority == "normal", 2),
    else_=1,
)


class ViewPage(BaseModel):
    page: int
    page_size: int
    total: int
    items: list[dict[str, Any]]
    summary: dict[str, Any] | None = None


def _start(day: date | None) -> datetime | None:
    return datetime.combine(day, time.min, tzinfo=UTC) if day else None


def _end(day: date | None) -> datetime | None:
    return datetime.combine(day, time.max, tzinfo=UTC) if day else None


def _like(term: str | None) -> str | None:
    cleaned = (term or "").strip()
    if not cleaned:
        return None
    escaped = cleaned.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _archived(column: Any, mode: Archived) -> list[Any]:
    if mode == "only":
        return [column.is_not(None)]
    if mode == "exclude":
        return [column.is_(None)]
    return []


def _order(column: Any, direction: Direction) -> Any:
    return column.asc().nulls_last() if direction == "asc" else column.desc().nulls_last()


def _run(
    db: Session,
    stmt: Any,
    count_stmt: Any,
    order: list[Any],
    page: int,
    page_size: int,
) -> tuple[list[Any], int, int, int]:
    safe_page, safe_size = page_bounds(page, page_size)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.execute(
        stmt.order_by(*order).offset((safe_page - 1) * safe_size).limit(safe_size)
    ).all()
    return list(rows), total, safe_page, safe_size


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# --- Companies ----------------------------------------------------------------------------


@router.get("/companies", response_model=ViewPage)
def companies_view(
    member: Member,
    db: DbSession,
    q: str | None = None,
    id: uuid.UUID | None = None,  # noqa: A002 - public query parameter name
    industry: str | None = Query(default=None, max_length=120),
    archived: Archived = "exclude",
    sort: Literal["name", "updated", "created", "industry", "contacts", "opportunities"] = "name",
    direction: Direction = "asc",
    page: PageNo = 1,
    page_size: PageSize = 25,
) -> ViewPage:
    org = member.organization.id
    contacts = (
        select(func.count())
        .where(
            Contact.company_id == Company.id,
            Contact.organization_id == org,
            Contact.archived_at.is_(None),
        )
        .correlate(Company)
        .scalar_subquery()
    )
    leads = (
        select(func.count())
        .where(
            Lead.company_id == Company.id,
            Lead.organization_id == org,
            Lead.archived_at.is_(None),
            Lead.status.in_(ACTIVE_LEAD_STATUSES),
        )
        .correlate(Company)
        .scalar_subquery()
    )
    opportunities = (
        select(func.count())
        .where(
            Opportunity.company_id == Company.id,
            Opportunity.organization_id == org,
            Opportunity.archived_at.is_(None),
            open_opportunity_condition(),
        )
        .correlate(Company)
        .scalar_subquery()
    )
    conds: list[Any] = [Company.organization_id == org, *_archived(Company.archived_at, archived)]
    if industry:
        conds.append(func.lower(Company.industry) == industry.strip().lower())
    if id is not None:
        conds.append(Company.id == id)
    term = _like(q)
    if term:
        conds.append(
            or_(
                Company.name.ilike(term, escape="\\"),
                Company.industry.ilike(term, escape="\\"),
                Company.website.ilike(term, escape="\\"),
            )
        )
    stmt = select(
        Company,
        contacts.label("contact_count"),
        leads.label("active_lead_count"),
        opportunities.label("open_opportunity_count"),
    ).where(*conds)
    count_stmt = select(func.count()).select_from(Company).where(*conds)
    sort_column = {
        "name": func.lower(Company.name),
        "updated": Company.updated_at,
        "created": Company.created_at,
        "industry": func.lower(Company.industry),
        "contacts": contacts,
        "opportunities": opportunities,
    }[sort]
    rows, total, safe_page, safe_size = _run(
        db, stmt, count_stmt, [_order(sort_column, direction), Company.id], page, page_size
    )
    items = [
        {
            "id": str(company.id),
            "name": company.name,
            "website": company.website,
            "industry": company.industry,
            "notes": company.notes,
            "origin": company.origin.value,
            "created_at": _iso(company.created_at),
            "updated_at": _iso(company.updated_at),
            "archived_at": _iso(company.archived_at),
            "contact_count": int(contact_count or 0),
            "active_lead_count": int(lead_count or 0),
            "open_opportunity_count": int(opportunity_count or 0),
        }
        for company, contact_count, lead_count, opportunity_count in rows
    ]
    return ViewPage(page=safe_page, page_size=safe_size, total=total, items=items)


# --- Contacts -----------------------------------------------------------------------------


@router.get("/contacts", response_model=ViewPage)
def contacts_view(
    member: Member,
    db: DbSession,
    q: str | None = None,
    id: uuid.UUID | None = None,  # noqa: A002 - public query parameter name
    company_id: uuid.UUID | None = None,
    archived: Archived = "exclude",
    sort: Literal["name", "updated", "company", "title"] = "name",
    direction: Direction = "asc",
    page: PageNo = 1,
    page_size: PageSize = 25,
) -> ViewPage:
    org = member.organization.id
    conds: list[Any] = [Contact.organization_id == org, *_archived(Contact.archived_at, archived)]
    if company_id is not None:
        conds.append(Contact.company_id == company_id)
    if id is not None:
        conds.append(Contact.id == id)
    term = _like(q)
    if term:
        conds.append(
            or_(
                Contact.full_name.ilike(term, escape="\\"),
                Contact.email.ilike(term, escape="\\"),
                Contact.title.ilike(term, escape="\\"),
                Company.name.ilike(term, escape="\\"),
            )
        )
    base = Contact.__table__.outerjoin(Company, Company.id == Contact.company_id)
    stmt = select(Contact, Company.name).select_from(base).where(*conds)
    count_stmt = select(func.count()).select_from(base).where(*conds)
    sort_column = {
        "name": func.lower(Contact.full_name),
        "updated": Contact.updated_at,
        "company": func.lower(Company.name),
        "title": func.lower(Contact.title),
    }[sort]
    rows, total, safe_page, safe_size = _run(
        db, stmt, count_stmt, [_order(sort_column, direction), Contact.id], page, page_size
    )
    items = [
        {
            "id": str(contact.id),
            "full_name": contact.full_name,
            "email": contact.email,
            "phone": contact.phone,
            "title": contact.title,
            "company_id": str(contact.company_id) if contact.company_id else None,
            "company_name": company_name,
            "origin": contact.origin.value,
            "created_at": _iso(contact.created_at),
            "updated_at": _iso(contact.updated_at),
            "archived_at": _iso(contact.archived_at),
        }
        for contact, company_name in rows
    ]
    return ViewPage(page=safe_page, page_size=safe_size, total=total, items=items)


# --- Leads --------------------------------------------------------------------------------


@router.get("/leads", response_model=ViewPage)
def leads_view(
    member: Member,
    db: DbSession,
    q: str | None = None,
    id: uuid.UUID | None = None,  # noqa: A002 - public query parameter name
    status: Annotated[list[LeadStatus] | None, Query()] = None,
    active: bool | None = None,
    owner_user_id: uuid.UUID | None = None,
    unassigned: bool = False,
    company_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    origin: Origin | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    archived: Archived = "exclude",
    sort: Literal["updated", "created", "title", "status", "owner", "activity", "company"] = (
        "updated"
    ),
    direction: Direction = "desc",
    page: PageNo = 1,
    page_size: PageSize = 25,
) -> ViewPage:
    org = member.organization.id
    owner = aliased(User)
    last_activity = (
        select(func.max(Interaction.created_at))
        .where(Interaction.lead_id == Lead.id, Interaction.organization_id == org)
        .correlate(Lead)
        .scalar_subquery()
    )
    interaction_count = (
        select(func.count())
        .where(Interaction.lead_id == Lead.id, Interaction.organization_id == org)
        .correlate(Lead)
        .scalar_subquery()
    )
    opportunity_count = (
        select(func.count())
        .where(
            Opportunity.lead_id == Lead.id,
            Opportunity.organization_id == org,
            Opportunity.archived_at.is_(None),
        )
        .correlate(Lead)
        .scalar_subquery()
    )
    conds: list[Any] = [Lead.organization_id == org, *_archived(Lead.archived_at, archived)]
    if status:
        conds.append(Lead.status.in_(status))
    if active is True:
        conds.append(Lead.status.in_(ACTIVE_LEAD_STATUSES))
    elif active is False:
        conds.append(Lead.status.not_in(ACTIVE_LEAD_STATUSES))
    if owner_user_id is not None:
        conds.append(Lead.owner_user_id == owner_user_id)
    if unassigned:
        conds.append(Lead.owner_user_id.is_(None))
    if company_id is not None:
        conds.append(Lead.company_id == company_id)
    if contact_id is not None:
        conds.append(Lead.contact_id == contact_id)
    if origin is not None:
        conds.append(Lead.origin == origin)
    if created_from:
        conds.append(Lead.created_at >= _start(created_from))
    if created_to:
        conds.append(Lead.created_at <= _end(created_to))
    if id is not None:
        conds.append(Lead.id == id)
    term = _like(q)
    if term:
        conds.append(
            or_(
                Lead.title.ilike(term, escape="\\"),
                Lead.source.ilike(term, escape="\\"),
                Lead.notes.ilike(term, escape="\\"),
                Company.name.ilike(term, escape="\\"),
                Contact.full_name.ilike(term, escape="\\"),
            )
        )
    base = (
        Lead.__table__.outerjoin(Company, Company.id == Lead.company_id)
        .outerjoin(Contact, Contact.id == Lead.contact_id)
        .outerjoin(owner, owner.id == Lead.owner_user_id)
    )
    stmt = (
        select(
            Lead,
            Company.name,
            Contact.full_name,
            owner.full_name,
            last_activity.label("last_activity_at"),
            interaction_count.label("interaction_count"),
            opportunity_count.label("opportunity_count"),
        )
        .select_from(base)
        .where(*conds)
    )
    count_stmt = select(func.count()).select_from(base).where(*conds)
    sort_column = {
        "updated": Lead.updated_at,
        "created": Lead.created_at,
        "title": func.lower(Lead.title),
        "status": Lead.status,
        "owner": func.lower(owner.full_name),
        "activity": last_activity,
        "company": func.lower(Company.name),
    }[sort]
    rows, total, safe_page, safe_size = _run(
        db, stmt, count_stmt, [_order(sort_column, direction), Lead.id], page, page_size
    )
    items = [
        {
            "id": str(lead.id),
            "title": lead.title,
            "status": lead.status.value,
            "source": lead.source,
            "notes": lead.notes,
            "origin": lead.origin.value,
            "company_id": str(lead.company_id) if lead.company_id else None,
            "company_name": company_name,
            "contact_id": str(lead.contact_id) if lead.contact_id else None,
            "contact_name": contact_name,
            "owner_user_id": str(lead.owner_user_id) if lead.owner_user_id else None,
            "owner_name": owner_name,
            "created_at": _iso(lead.created_at),
            "updated_at": _iso(lead.updated_at),
            "archived_at": _iso(lead.archived_at),
            "last_activity_at": _iso(activity_at),
            "interaction_count": int(interactions or 0),
            "opportunity_count": int(opportunities or 0),
        }
        for (
            lead,
            company_name,
            contact_name,
            owner_name,
            activity_at,
            interactions,
            opportunities,
        ) in rows
    ]
    return ViewPage(page=safe_page, page_size=safe_size, total=total, items=items)


# --- Opportunities ------------------------------------------------------------------------


@router.get("/opportunities", response_model=ViewPage)
def opportunities_view(
    member: Member,
    db: DbSession,
    q: str | None = None,
    id: uuid.UUID | None = None,  # noqa: A002 - public query parameter name
    stage: Annotated[list[str] | None, Query(max_length=20)] = None,
    open: bool | None = None,  # noqa: A002 - public query parameter name
    owner_user_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    lead_id: uuid.UUID | None = None,
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    close_from: date | None = None,
    close_to: date | None = None,
    past_expected_close: bool = False,
    archived: Archived = "exclude",
    sort: Literal["updated", "created", "title", "value", "close", "stage", "company"] = "updated",
    direction: Direction = "desc",
    page: PageNo = 1,
    page_size: PageSize = 25,
) -> ViewPage:
    org = member.organization.id
    owner = aliased(User)
    conds: list[Any] = [
        Opportunity.organization_id == org,
        *_archived(Opportunity.archived_at, archived),
    ]
    if stage:
        conds.append(func.lower(Opportunity.stage).in_([item.strip().lower() for item in stage]))
    if open is True:
        conds.append(open_opportunity_condition())
    elif open is False:
        conds.append(~open_opportunity_condition())
    if owner_user_id is not None:
        conds.append(Opportunity.owner_user_id == owner_user_id)
    if company_id is not None:
        conds.append(Opportunity.company_id == company_id)
    if contact_id is not None:
        conds.append(Opportunity.contact_id == contact_id)
    if lead_id is not None:
        conds.append(Opportunity.lead_id == lead_id)
    if currency:
        conds.append(Opportunity.currency == currency.upper())
    if close_from:
        conds.append(Opportunity.expected_close_date >= _start(close_from))
    if close_to:
        conds.append(Opportunity.expected_close_date <= _end(close_to))
    if past_expected_close:
        conds.extend(
            [
                open_opportunity_condition(),
                Opportunity.expected_close_date.is_not(None),
                Opportunity.expected_close_date < _start(datetime.now(UTC).date()),
            ]
        )
    if id is not None:
        conds.append(Opportunity.id == id)
    term = _like(q)
    if term:
        conds.append(
            or_(
                Opportunity.title.ilike(term, escape="\\"),
                Company.name.ilike(term, escape="\\"),
                Contact.full_name.ilike(term, escape="\\"),
            )
        )
    base = (
        Opportunity.__table__.outerjoin(Company, Company.id == Opportunity.company_id)
        .outerjoin(Contact, Contact.id == Opportunity.contact_id)
        .outerjoin(Lead, Lead.id == Opportunity.lead_id)
        .outerjoin(owner, owner.id == Opportunity.owner_user_id)
    )
    stmt = (
        select(Opportunity, Company.name, Contact.full_name, Lead.title, owner.full_name)
        .select_from(base)
        .where(*conds)
    )
    count_stmt = select(func.count()).select_from(base).where(*conds)
    sort_column = {
        "updated": Opportunity.updated_at,
        "created": Opportunity.created_at,
        "title": func.lower(Opportunity.title),
        "value": Opportunity.value,
        "close": Opportunity.expected_close_date,
        "stage": func.lower(Opportunity.stage),
        "company": func.lower(Company.name),
    }[sort]
    rows, total, safe_page, safe_size = _run(
        db, stmt, count_stmt, [_order(sort_column, direction), Opportunity.id], page, page_size
    )
    # Totals cover the whole filtered set, per stage and per currency. They are never converted
    # between currencies.
    grouped = db.execute(
        select(
            func.lower(Opportunity.stage),
            Opportunity.currency,
            func.count(),
            func.coalesce(func.sum(Opportunity.value), 0),
            func.count(Opportunity.value),
        )
        .select_from(base)
        .where(*conds)
        .group_by(func.lower(Opportunity.stage), Opportunity.currency)
    ).all()
    summary = {
        "by_stage": [
            {
                "stage": stage_key,
                "currency": code,
                "count": int(count),
                "value": float(total_value),
                "valued": int(valued),
            }
            for stage_key, code, count, total_value, valued in grouped
        ]
    }
    items = [
        {
            "id": str(row.id),
            "title": row.title,
            "stage": row.stage,
            "value": row.value,
            "currency": row.currency,
            "expected_close_date": _iso(row.expected_close_date),
            "probability": row.probability,
            "loss_reason": row.loss_reason,
            "owner_user_id": str(row.owner_user_id),
            "owner_name": owner_name,
            "company_id": str(row.company_id) if row.company_id else None,
            "company_name": company_name,
            "contact_id": str(row.contact_id) if row.contact_id else None,
            "contact_name": contact_name,
            "lead_id": str(row.lead_id) if row.lead_id else None,
            "lead_title": lead_title,
            "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at),
            "archived_at": _iso(row.archived_at),
        }
        for row, company_name, contact_name, lead_title, owner_name in rows
    ]
    return ViewPage(page=safe_page, page_size=safe_size, total=total, items=items, summary=summary)


# --- Tasks --------------------------------------------------------------------------------


@router.get("/tasks", response_model=ViewPage)
def tasks_view(
    member: Member,
    db: DbSession,
    q: str | None = None,
    id: uuid.UUID | None = None,  # noqa: A002 - public query parameter name
    status: Annotated[list[TaskStatus] | None, Query()] = None,
    incomplete: bool | None = None,
    priority: Annotated[list[TaskPriority] | None, Query()] = None,
    assignee_user_id: uuid.UUID | None = None,
    unassigned: bool = False,
    overdue: bool = False,
    due_from: date | None = None,
    due_to: date | None = None,
    lead_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    opportunity_id: uuid.UUID | None = None,
    sort: Literal["updated", "created", "title", "due", "priority", "status"] = "due",
    direction: Direction = "asc",
    page: PageNo = 1,
    page_size: PageSize = 25,
) -> ViewPage:
    org = member.organization.id
    assignee = aliased(User)
    now = datetime.now(UTC)
    conds: list[Any] = [WorkflowTask.organization_id == org]
    if status:
        conds.append(WorkflowTask.status.in_(list(status)))
    if incomplete is True:
        conds.append(WorkflowTask.status != "completed")
    elif incomplete is False:
        conds.append(WorkflowTask.status == "completed")
    if priority:
        conds.append(WorkflowTask.priority.in_(list(priority)))
    if assignee_user_id is not None:
        conds.append(WorkflowTask.assignee_user_id == assignee_user_id)
    if unassigned:
        conds.append(WorkflowTask.assignee_user_id.is_(None))
    if overdue:
        conds.extend(overdue_task_conditions(now))
    if due_from:
        conds.append(WorkflowTask.due_at >= _start(due_from))
    if due_to:
        conds.append(WorkflowTask.due_at <= _end(due_to))
    if lead_id is not None:
        conds.append(WorkflowTask.lead_id == lead_id)
    if contact_id is not None:
        conds.append(WorkflowTask.contact_id == contact_id)
    if opportunity_id is not None:
        conds.append(WorkflowTask.opportunity_id == opportunity_id)
    if id is not None:
        conds.append(WorkflowTask.id == id)
    term = _like(q)
    if term:
        conds.append(
            or_(
                WorkflowTask.title.ilike(term, escape="\\"),
                WorkflowTask.description.ilike(term, escape="\\"),
                Lead.title.ilike(term, escape="\\"),
            )
        )
    base = (
        WorkflowTask.__table__.outerjoin(Lead, Lead.id == WorkflowTask.lead_id)
        .outerjoin(Contact, Contact.id == WorkflowTask.contact_id)
        .outerjoin(Opportunity, Opportunity.id == WorkflowTask.opportunity_id)
        .outerjoin(assignee, assignee.id == WorkflowTask.assignee_user_id)
    )
    stmt = (
        select(
            WorkflowTask,
            Lead.title,
            Contact.full_name,
            Opportunity.title,
            assignee.full_name,
        )
        .select_from(base)
        .where(*conds)
    )
    count_stmt = select(func.count()).select_from(base).where(*conds)
    sort_column = {
        "updated": WorkflowTask.updated_at,
        "created": WorkflowTask.created_at,
        "title": func.lower(WorkflowTask.title),
        "due": WorkflowTask.due_at,
        "priority": _PRIORITY_RANK,
        "status": WorkflowTask.status,
    }[sort]
    rows, total, safe_page, safe_size = _run(
        db, stmt, count_stmt, [_order(sort_column, direction), WorkflowTask.id], page, page_size
    )
    overdue_total = int(
        db.scalar(
            select(func.count())
            .select_from(base)
            .where(
                *conds,
                *overdue_task_conditions(now),
            )
        )
        or 0
    )
    items = []
    for task, lead_title, contact_name, opportunity_title, assignee_name in rows:
        due = task.due_at
        if due is not None and due.tzinfo is None:
            due = due.replace(tzinfo=UTC)
        items.append(
            {
                "id": str(task.id),
                "title": task.title,
                "description": task.user_description,
                "status": task.status,
                "priority": task.priority,
                "source": task.source,
                "due_at": _iso(task.due_at),
                "overdue": bool(task.status != "completed" and due is not None and due < now),
                "assignee_user_id": str(task.assignee_user_id) if task.assignee_user_id else None,
                "assignee_name": assignee_name,
                "lead_id": str(task.lead_id) if task.lead_id else None,
                "lead_title": lead_title,
                "contact_id": str(task.contact_id) if task.contact_id else None,
                "contact_name": contact_name,
                "opportunity_id": str(task.opportunity_id) if task.opportunity_id else None,
                "opportunity_title": opportunity_title,
                "created_at": _iso(task.created_at),
                "updated_at": _iso(task.updated_at),
            }
        )
    return ViewPage(
        page=safe_page,
        page_size=safe_size,
        total=total,
        items=items,
        summary={"overdue": overdue_total},
    )


# --- Inquiries ----------------------------------------------------------------------------


@router.get("/inquiries", response_model=ViewPage)
def inquiries_view(
    member: Member,
    db: DbSession,
    q: str | None = None,
    id: uuid.UUID | None = None,  # noqa: A002 - public query parameter name
    company_id: uuid.UUID | None = None,
    lead_id: uuid.UUID | None = None,
    linked: bool | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    archived: Archived = "exclude",
    sort: Literal["created", "subject", "company"] = "created",
    direction: Direction = "desc",
    page: PageNo = 1,
    page_size: PageSize = 25,
) -> ViewPage:
    org = member.organization.id
    conds: list[Any] = [Inquiry.organization_id == org, *_archived(Inquiry.archived_at, archived)]
    if company_id is not None:
        conds.append(Inquiry.company_id == company_id)
    if lead_id is not None:
        conds.append(Inquiry.lead_id == lead_id)
    if linked is True:
        conds.append(Inquiry.lead_id.is_not(None))
    elif linked is False:
        conds.append(Inquiry.lead_id.is_(None))
    if created_from:
        conds.append(Inquiry.created_at >= _start(created_from))
    if created_to:
        conds.append(Inquiry.created_at <= _end(created_to))
    if id is not None:
        conds.append(Inquiry.id == id)
    term = _like(q)
    if term:
        conds.append(
            or_(
                Inquiry.subject.ilike(term, escape="\\"),
                Inquiry.body.ilike(term, escape="\\"),
                Company.name.ilike(term, escape="\\"),
            )
        )
    base = Inquiry.__table__.outerjoin(Company, Company.id == Inquiry.company_id).outerjoin(
        Lead, Lead.id == Inquiry.lead_id
    )
    stmt = select(Inquiry, Company.name, Lead.title).select_from(base).where(*conds)
    count_stmt = select(func.count()).select_from(base).where(*conds)
    sort_column = {
        "created": Inquiry.created_at,
        "subject": func.lower(Inquiry.subject),
        "company": func.lower(Company.name),
    }[sort]
    rows, total, safe_page, safe_size = _run(
        db, stmt, count_stmt, [_order(sort_column, direction), Inquiry.id], page, page_size
    )
    items = [
        {
            "id": str(inquiry.id),
            "subject": inquiry.subject,
            "body": inquiry.body,
            "origin": inquiry.origin.value,
            "company_id": str(inquiry.company_id) if inquiry.company_id else None,
            "company_name": company_name,
            "lead_id": str(inquiry.lead_id) if inquiry.lead_id else None,
            "lead_title": lead_title,
            "created_at": _iso(inquiry.created_at),
            "archived_at": _iso(inquiry.archived_at),
        }
        for inquiry, company_name, lead_title in rows
    ]
    return ViewPage(page=safe_page, page_size=safe_size, total=total, items=items)


# --- Interactions -------------------------------------------------------------------------


@router.get("/interactions", response_model=ViewPage)
def interactions_view(
    member: Member,
    db: DbSession,
    q: str | None = None,
    id: uuid.UUID | None = None,  # noqa: A002 - public query parameter name
    kind: Annotated[list[InteractionKind] | None, Query()] = None,
    lead_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
    author_user_id: uuid.UUID | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    sort: Literal["created", "kind"] = "created",
    direction: Direction = "desc",
    page: PageNo = 1,
    page_size: PageSize = 25,
) -> ViewPage:
    org = member.organization.id
    author = aliased(User)
    conds: list[Any] = [Interaction.organization_id == org]
    if kind:
        conds.append(Interaction.kind.in_(kind))
    if lead_id is not None:
        conds.append(Interaction.lead_id == lead_id)
    if company_id is not None:
        conds.append(Lead.company_id == company_id)
    if author_user_id is not None:
        conds.append(Interaction.author_user_id == author_user_id)
    if created_from:
        conds.append(Interaction.created_at >= _start(created_from))
    if created_to:
        conds.append(Interaction.created_at <= _end(created_to))
    if id is not None:
        conds.append(Interaction.id == id)
    term = _like(q)
    if term:
        conds.append(
            or_(
                Interaction.body.ilike(term, escape="\\"),
                Lead.title.ilike(term, escape="\\"),
                Company.name.ilike(term, escape="\\"),
            )
        )
    base = (
        Interaction.__table__.join(Lead, Lead.id == Interaction.lead_id)
        .outerjoin(Company, Company.id == Lead.company_id)
        .outerjoin(author, author.id == Interaction.author_user_id)
    )
    stmt = (
        select(Interaction, Lead.title, Lead.company_id, Company.name, author.full_name)
        .select_from(base)
        .where(and_(*conds))
    )
    count_stmt = select(func.count()).select_from(base).where(and_(*conds))
    sort_column = {"created": Interaction.created_at, "kind": Interaction.kind}[sort]
    rows, total, safe_page, safe_size = _run(
        db, stmt, count_stmt, [_order(sort_column, direction), Interaction.id], page, page_size
    )
    items = [
        {
            "id": str(row.id),
            "kind": row.kind.value,
            "body": row.body,
            "origin": row.origin.value,
            "lead_id": str(row.lead_id),
            "lead_title": lead_title,
            "company_id": str(lead_company_id) if lead_company_id else None,
            "company_name": company_name,
            "author_user_id": str(row.author_user_id),
            "author_name": author_name,
            "created_at": _iso(row.created_at),
        }
        for row, lead_title, lead_company_id, company_name, author_name in rows
    ]
    return ViewPage(page=safe_page, page_size=safe_size, total=total, items=items)
