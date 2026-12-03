import uuid

from fastapi import APIRouter, Query

from app.domains.identity.dependencies import DbSession
from app.domains.platform.dependencies import CsrfPlatformOperator, PlatformOperatorUser
from app.domains.platform.schemas import (
    PlatformActionRequest,
    PlatformEventOut,
    PlatformHealthOut,
    PlatformMeOut,
    PlatformOrganizationDetail,
    PlatformOrganizationPage,
    PlatformOrganizationRow,
    PlatformOverviewOut,
)
from app.domains.platform.service import (
    health,
    list_events,
    list_organizations,
    organization_detail,
    overview,
    set_lifecycle,
)

router = APIRouter(prefix="/platform", tags=["platform"])


@router.get("/me", response_model=PlatformMeOut)
def platform_me(operator: PlatformOperatorUser) -> PlatformMeOut:
    return PlatformMeOut(operator=True, user_id=operator.id, email=operator.email)


@router.get("/overview", response_model=PlatformOverviewOut)
def platform_overview(operator: PlatformOperatorUser, db: DbSession) -> PlatformOverviewOut:
    return PlatformOverviewOut.model_validate(overview(db))


@router.get("/organizations", response_model=PlatformOrganizationPage)
def platform_organizations(
    operator: PlatformOperatorUser,
    db: DbSession,
    q: str = "",
    lifecycle_status: str | None = None,
    plan_code: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PlatformOrganizationPage:
    items, total = list_organizations(
        db,
        query=q,
        lifecycle_status=lifecycle_status,
        plan_code=plan_code,
        limit=limit,
        offset=offset,
    )
    return PlatformOrganizationPage(
        items=[PlatformOrganizationRow.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/organizations/{organization_id}", response_model=PlatformOrganizationDetail)
def platform_organization(
    organization_id: uuid.UUID, operator: PlatformOperatorUser, db: DbSession
) -> PlatformOrganizationDetail:
    return PlatformOrganizationDetail.model_validate(organization_detail(db, organization_id))


@router.post("/organizations/{organization_id}/suspend", response_model=PlatformOrganizationDetail)
def platform_suspend(
    organization_id: uuid.UUID,
    body: PlatformActionRequest,
    operator: CsrfPlatformOperator,
    db: DbSession,
) -> PlatformOrganizationDetail:
    return PlatformOrganizationDetail.model_validate(
        set_lifecycle(db, organization_id, actor_id=operator.id, suspend=True, reason=body.reason)
    )


@router.post("/organizations/{organization_id}/restore", response_model=PlatformOrganizationDetail)
def platform_restore(
    organization_id: uuid.UUID,
    body: PlatformActionRequest,
    operator: CsrfPlatformOperator,
    db: DbSession,
) -> PlatformOrganizationDetail:
    return PlatformOrganizationDetail.model_validate(
        set_lifecycle(db, organization_id, actor_id=operator.id, suspend=False, reason=body.reason)
    )


@router.get("/events", response_model=list[PlatformEventOut])
def platform_events(
    operator: PlatformOperatorUser,
    db: DbSession,
    organization_id: uuid.UUID | None = None,
) -> list[PlatformEventOut]:
    return [
        PlatformEventOut.model_validate(item)
        for item in list_events(db, organization_id=organization_id)
    ]


@router.get("/health", response_model=PlatformHealthOut)
def platform_health(operator: PlatformOperatorUser, db: DbSession) -> PlatformHealthOut:
    from app.domains.platform.schemas import PlatformHealthComponent

    return PlatformHealthOut(
        components=[PlatformHealthComponent.model_validate(item) for item in health(db)]
    )
