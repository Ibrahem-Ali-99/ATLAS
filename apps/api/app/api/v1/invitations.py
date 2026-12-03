import uuid
from urllib.parse import urlencode

from fastapi import APIRouter
from sqlalchemy import select

from app.core.config import get_settings
from app.domains.demo.guards import refuse_visitor_organization
from app.domains.identity.dependencies import Admin, CsrfAdmin, DbSession
from app.domains.identity.invitation_models import OrganizationInvitation
from app.domains.identity.invitation_service import (
    accept_invitation,
    create_invitation,
    resend_invitation,
    revoke_invitation,
)
from app.domains.identity.schemas import (
    InvitationAccept,
    InvitationCreate,
    InvitationCreated,
    InvitationStatusOut,
    user_out,
)
from app.integrations.email import OutboundEmail, send_email

router = APIRouter(tags=["identity"])


def _invitation_response(invitation: OrganizationInvitation, token: str) -> InvitationCreated:
    settings = get_settings()
    if settings.cors_origin_list:
        link = (
            f"{settings.cors_origin_list[0].rstrip('/')}/invite/accept#"
            f"{urlencode({'token': token})}"
        )
        try:
            send_email(
                OutboundEmail(
                    recipient=invitation.email,
                    subject="You have been invited to an ATLAS workspace",
                    body=f"Accept your ATLAS invitation within seven days:\n\n{link}",
                    idempotency_key=uuid.uuid4().hex,
                )
            )
        except Exception:
            pass
    return InvitationCreated(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role.value,
        expires_at=invitation.expires_at,
        token=token if settings.environment == "test" else None,
    )


@router.get(
    "/organizations/{organization_id}/invitations", response_model=list[InvitationStatusOut]
)
def list_pending(admin: Admin, db: DbSession) -> list[InvitationStatusOut]:
    refuse_visitor_organization(admin.organization)
    rows = db.scalars(
        select(OrganizationInvitation)
        .where(OrganizationInvitation.organization_id == admin.organization.id)
        .order_by(OrganizationInvitation.created_at.desc())
    ).all()
    return [InvitationStatusOut.model_validate(row) for row in rows]


@router.post(
    "/organizations/{organization_id}/invitations",
    response_model=InvitationCreated,
    status_code=201,
)
def create(body: InvitationCreate, admin: CsrfAdmin, db: DbSession) -> InvitationCreated:
    refuse_visitor_organization(admin.organization)
    invitation, token = create_invitation(db, admin.organization.id, admin.user.id, str(body.email))
    return _invitation_response(invitation, token)


@router.post(
    "/organizations/{organization_id}/invitations/{invitation_id}/resend",
    response_model=InvitationCreated,
)
def resend(invitation_id: uuid.UUID, admin: CsrfAdmin, db: DbSession) -> InvitationCreated:
    refuse_visitor_organization(admin.organization)
    invitation, token = resend_invitation(db, admin.organization.id, admin.user.id, invitation_id)
    return _invitation_response(invitation, token)


@router.post(
    "/organizations/{organization_id}/invitations/{invitation_id}/revoke",
    response_model=InvitationStatusOut,
)
def revoke(invitation_id: uuid.UUID, admin: CsrfAdmin, db: DbSession) -> InvitationStatusOut:
    refuse_visitor_organization(admin.organization)
    invitation = revoke_invitation(db, admin.organization.id, admin.user.id, invitation_id)
    return InvitationStatusOut.model_validate(invitation)


@router.post("/invitations/accept", response_model=dict[str, object], status_code=201)
def accept(body: InvitationAccept, db: DbSession) -> dict[str, object]:
    user, organization = accept_invitation(
        db, body.token, full_name=body.full_name, password=body.password
    )
    return {
        "user": user_out(user),
        "organization_id": organization.id,
        "organization_name": organization.name,
    }
