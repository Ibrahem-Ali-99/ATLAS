import uuid
from typing import Annotated

from fastapi import APIRouter, Query

from app.core.errors import AppError
from app.domains.approvals import service
from app.domains.approvals.context import build_contexts
from app.domains.approvals.models import Approval
from app.domains.approvals.schemas import (
    ApprovalDetail,
    ApprovalFacets,
    ApprovalListPage,
    ApprovalOut,
    DecisionIn,
)
from app.domains.identity.dependencies import CsrfAdmin, DbSession, Member
from app.domains.identity.models import MembershipRole

router = APIRouter(prefix="/organizations/{organization_id}", tags=["approvals"])

STATUSES = {
    "pending",
    "approved",
    "rejected",
    "executing",
    "executed",
    "failed",
    "expired",
    "needs_attention",
}
ORIGINS = {"studio", "assistant", "inbox", "calendar", "agent"}
SORTS = {"newest", "oldest", "expiring"}


def detail(db: DbSession, approval: Approval, *, is_admin: bool) -> ApprovalDetail:
    context = build_contexts(db, approval.organization_id, [approval], is_admin=is_admin)
    return ApprovalDetail(
        **ApprovalOut.model_validate(approval).model_dump(), context=context[approval.id]
    )


def _checked(values: list[str] | None, allowed: set[str], name: str) -> tuple[str, ...]:
    chosen = tuple(dict.fromkeys(values or []))
    unknown = [value for value in chosen if value not in allowed]
    if unknown:
        raise AppError(422, "invalid_filter", f"Unknown {name}: {unknown[0]}")
    return chosen


@router.get("/approvals", response_model=ApprovalListPage)
def list_approvals(
    member: Member,
    db: DbSession,
    status: Annotated[list[str] | None, Query()] = None,
    origin: Annotated[list[str] | None, Query()] = None,
    operation: Annotated[list[str] | None, Query()] = None,
    q: Annotated[str, Query(max_length=120)] = "",
    sort: str = "newest",
    run_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApprovalListPage:
    if sort not in SORTS:
        raise AppError(422, "invalid_filter", f"Unknown sort: {sort}")
    query = service.ApprovalQuery(
        statuses=_checked(status, STATUSES, "status"),
        origins=_checked(origin, ORIGINS, "origin"),
        operations=tuple(dict.fromkeys(operation or [])),
        q=q,
        sort=sort,
        run_id=run_id,
        page=page,
        page_size=page_size,
    )
    items, total, facets = service.search_approvals(db, member.organization.id, query)
    is_admin = member.membership.role == MembershipRole.admin
    contexts = build_contexts(db, member.organization.id, items, is_admin=is_admin)
    return ApprovalListPage(
        page=page,
        page_size=page_size,
        total=total,
        items=[
            ApprovalDetail(
                **ApprovalOut.model_validate(item).model_dump(), context=contexts[item.id]
            )
            for item in items
        ],
        facets=ApprovalFacets(**facets),
    )


@router.get("/approvals/{approval_id}", response_model=ApprovalDetail)
def get_approval(approval_id: uuid.UUID, member: Member, db: DbSession) -> ApprovalDetail:
    approval = service.get_approval(db, member.organization.id, approval_id)
    return detail(db, approval, is_admin=member.membership.role == MembershipRole.admin)


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalDetail)
def approve(
    approval_id: uuid.UUID,
    member: CsrfAdmin,
    db: DbSession,
    body: DecisionIn | None = None,
) -> ApprovalDetail:
    approval = service.decide(
        db,
        member.organization.id,
        approval_id,
        member.user.id,
        approved=True,
        note=None if body is None else body.note,
    )
    return detail(db, approval, is_admin=True)


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalDetail)
def reject(
    approval_id: uuid.UUID,
    member: CsrfAdmin,
    db: DbSession,
    body: DecisionIn | None = None,
) -> ApprovalDetail:
    approval = service.decide(
        db,
        member.organization.id,
        approval_id,
        member.user.id,
        approved=False,
        note=None if body is None else body.note,
    )
    return detail(db, approval, is_admin=True)
