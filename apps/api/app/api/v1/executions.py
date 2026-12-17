import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Query

from app.domains.executions import service
from app.domains.executions.schemas import ExecutionPage, ExecutionSource, ExecutionState
from app.domains.identity.dependencies import DbSession, Member
from app.domains.identity.models import MembershipRole

router = APIRouter(prefix="/organizations/{organization_id}", tags=["executions"])


def _utc(moment: datetime | None) -> datetime | None:
    if moment is None or moment.tzinfo is not None:
        return moment
    return moment.replace(tzinfo=UTC)


@router.get("/executions", response_model=ExecutionPage)
def list_executions(
    member: Member,
    db: DbSession,
    source: ExecutionSource | None = None,
    state: ExecutionState | None = None,
    needs_action: bool = False,
    workflow_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    started_after: datetime | None = None,
    started_before: datetime | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ExecutionPage:
    filters = service.ExecutionFilter(
        source=source,
        state=state,
        needs_action=needs_action,
        workflow_id=workflow_id,
        run_id=run_id,
        started_after=_utc(started_after),
        started_before=_utc(started_before),
        include_studio=member.membership.role == MembershipRole.admin,
    )
    return service.list_executions(
        db, member.organization.id, filters, page=page, page_size=page_size
    )
