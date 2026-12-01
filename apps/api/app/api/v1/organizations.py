import re
import secrets
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Header
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.domains.audit.service import record_event
from app.domains.billing.service import ensure_plans, get_subscription
from app.domains.demo.access import is_visitor_email
from app.domains.identity.dependencies import (
    Admin,
    CsrfAdmin,
    CsrfMember,
    CsrfSession,
    CurrentUser,
    DbSession,
    Member,
)
from app.domains.identity.models import (
    Membership,
    MembershipRole,
    Organization,
    OrganizationProvisioningRequest,
    User,
)
from app.domains.identity.schemas import (
    OrganizationAccessResponse,
    OrganizationCreateRequest,
    OrganizationCreateResponse,
    OrganizationListResponse,
    OrganizationOut,
    OrganizationUpdate,
    RoleUpdate,
    TeamMemberOut,
    membership_out,
    organization_out,
)
from app.domains.identity.service import (
    leave_organization,
    list_memberships,
    list_team,
    remove_membership,
    update_membership_role,
)
from app.domains.onboarding.models import AgentConfiguration, OrganizationSetup

router = APIRouter(prefix="/organizations")


def _slugify(name: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")
    return (value or "workspace")[:68].strip("-") or "workspace"


def _onboarding_payload(setup: OrganizationSetup) -> dict[str, object]:
    return {
        "business_description": setup.business_description,
        "industry": setup.industry,
        "timezone": setup.timezone,
        "language": setup.language,
        "team_size_range": setup.team_size_range,
        "locale": setup.locale,
        "default_currency": setup.default_currency,
        "goals": setup.goals,
        "completed": setup.completed,
    }


@router.post("", response_model=OrganizationCreateResponse, status_code=201)
def create_organization(
    body: OrganizationCreateRequest,
    user: CurrentUser,
    _csrf: CsrfSession,
    db: DbSession,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> OrganizationCreateResponse:
    if user.email_verified_at is None:
        raise AppError(
            403, "email_verification_required", "Verify your email before creating a workspace"
        )
    if is_visitor_email(user.email):
        raise AppError(403, "visitor_restricted", "Visitor sessions cannot create organizations")
    key = (idempotency_key or "").strip()
    if not key or len(key) > 128:
        raise AppError(400, "idempotency_key_required", "A valid Idempotency-Key is required")
    existing_request = db.scalar(
        select(OrganizationProvisioningRequest)
        .where(
            OrganizationProvisioningRequest.user_id == user.id,
            OrganizationProvisioningRequest.idempotency_key == key,
        )
        .with_for_update()
    )
    if existing_request is not None:
        organization = db.get(Organization, existing_request.organization_id)
        membership = db.scalar(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.organization_id == existing_request.organization_id,
            )
        )
        setup = db.scalar(
            select(OrganizationSetup).where(
                OrganizationSetup.organization_id == existing_request.organization_id
            )
        )
        if organization is not None and membership is not None and setup is not None:
            return OrganizationCreateResponse(
                organization=organization_out(organization, membership.role),
                membership=membership_out(organization, membership.role, membership.id),
                onboarding=_onboarding_payload(setup),
            )
    try:
        ZoneInfo(body.timezone)
    except ZoneInfoNotFoundError as exc:
        raise AppError(422, "invalid_timezone", "Choose a valid IANA timezone") from exc
    slug = _slugify(body.name)
    if db.scalar(select(Organization.id).where(Organization.slug == slug)) is not None:
        slug = f"{slug[:60].rstrip('-')}-{secrets.token_hex(4)}"
    organization = Organization(name=body.name.strip(), slug=slug)
    db.add(organization)
    db.flush()
    membership = Membership(
        user_id=user.id, organization_id=organization.id, role=MembershipRole.admin
    )
    setup = OrganizationSetup(
        organization_id=organization.id,
        business_description=body.business_description,
        industry=body.industry.strip(),
        timezone=body.timezone,
        language=body.locale.split("-", 1)[0],
        team_size_range=body.team_size_range,
        locale=body.locale,
        default_currency=body.default_currency,
        goals=list(dict.fromkeys(body.goals)),
        completed=True,
    )
    db.add_all(
        [
            membership,
            setup,
            AgentConfiguration(organization_id=organization.id),
            OrganizationProvisioningRequest(
                user_id=user.id,
                organization_id=organization.id,
                idempotency_key=key,
            ),
        ]
    )
    ensure_plans(db)
    get_subscription(db, organization.id)
    record_event(
        db,
        organization.id,
        "workspace_created",
        {"industry": body.industry, "team_size_range": body.team_size_range},
        actor_id=user.id,
    )
    record_event(db, organization.id, "account_registered", {}, actor_id=user.id)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing_request = db.scalar(
            select(OrganizationProvisioningRequest).where(
                OrganizationProvisioningRequest.user_id == user.id,
                OrganizationProvisioningRequest.idempotency_key == key,
            )
        )
        if existing_request is not None:
            organization = db.get(Organization, existing_request.organization_id)
            membership = db.scalar(
                select(Membership).where(
                    Membership.user_id == user.id,
                    Membership.organization_id == existing_request.organization_id,
                )
            )
            setup = db.scalar(
                select(OrganizationSetup).where(
                    OrganizationSetup.organization_id == existing_request.organization_id
                )
            )
            if organization is not None and membership is not None and setup is not None:
                return OrganizationCreateResponse(
                    organization=organization_out(organization, membership.role),
                    membership=membership_out(organization, membership.role, membership.id),
                    onboarding=_onboarding_payload(setup),
                )
        raise AppError(
            409, "workspace_provisioning_conflict", "The workspace could not be created safely"
        ) from exc
    db.refresh(organization)
    db.refresh(membership)
    return OrganizationCreateResponse(
        organization=organization_out(organization, membership.role),
        membership=membership_out(organization, membership.role, membership.id),
        onboarding=_onboarding_payload(setup),
    )


@router.get("", response_model=OrganizationListResponse)
def list_organizations(user: CurrentUser, db: DbSession) -> OrganizationListResponse:
    organizations = [
        organization_out(organization, membership.role)
        for organization, membership in list_memberships(db, user.id)
    ]
    return OrganizationListResponse(organizations=organizations)


@router.get("/{organization_id}", response_model=OrganizationOut)
def get_organization(context: Member) -> OrganizationOut:
    return organization_out(context.organization, context.membership.role)


@router.get("/{organization_id}/workspace", response_model=OrganizationAccessResponse)
def workspace(context: Member) -> OrganizationAccessResponse:
    return OrganizationAccessResponse(
        organization_id=context.organization.id,
        role=context.membership.role,
        access="member",
    )


@router.get("/{organization_id}/admin", response_model=OrganizationAccessResponse)
def admin_access(context: Admin) -> OrganizationAccessResponse:
    return OrganizationAccessResponse(
        organization_id=context.organization.id,
        role=context.membership.role,
        access="admin",
    )


@router.patch("/{organization_id}", response_model=OrganizationOut)
def update_organization(
    body: OrganizationUpdate, admin: CsrfAdmin, db: DbSession
) -> OrganizationOut:
    admin.organization.name = body.name.strip()
    record_event(
        db,
        admin.organization.id,
        "organization_updated",
        {"fields": ["name"]},
        actor_id=admin.user.id,
    )
    db.commit()
    return organization_out(admin.organization, admin.membership.role)


@router.get("/{organization_id}/members", response_model=list[TeamMemberOut])
def members(admin: Member, db: DbSession) -> list[TeamMemberOut]:
    return [
        TeamMemberOut(
            membership_id=m.id,
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=m.role,
            joined_at=m.created_at,
            is_active=u.is_active,
        )
        for m, u in list_team(db, admin.organization.id)
    ]


@router.patch("/{organization_id}/members/{membership_id}", response_model=TeamMemberOut)
def change_role(
    membership_id: uuid.UUID, body: RoleUpdate, admin: CsrfAdmin, db: DbSession
) -> TeamMemberOut:
    member = update_membership_role(db, admin.organization.id, membership_id, body.role)
    user = db.get(User, member.user_id)
    if user is None:
        raise AppError(404, "member_not_found", "Member not found")
    record_event(
        db,
        admin.organization.id,
        "membership_role_changed",
        {"membership_id": str(member.id), "role": body.role.value},
        actor_id=admin.user.id,
    )
    db.commit()
    return TeamMemberOut(
        membership_id=member.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=member.role,
        joined_at=member.created_at,
        is_active=user.is_active,
    )


@router.delete("/{organization_id}/members/{membership_id}", status_code=204)
def remove_member(membership_id: uuid.UUID, admin: CsrfAdmin, db: DbSession) -> None:
    remove_membership(db, admin.organization.id, membership_id)
    record_event(
        db,
        admin.organization.id,
        "membership_removed",
        {"membership_id": str(membership_id)},
        actor_id=admin.user.id,
    )
    db.commit()


@router.post("/{organization_id}/leave", status_code=204)
def leave(member: CsrfMember, db: DbSession) -> None:
    leave_organization(db, member.organization.id, member.user.id)
    record_event(
        db,
        member.organization.id,
        "membership_left",
        {"membership_id": str(member.membership.id)},
        actor_id=member.user.id,
    )
    db.commit()
