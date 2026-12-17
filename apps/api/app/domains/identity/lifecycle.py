import uuid
from datetime import UTC, datetime

from fastapi import Request
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.identity.models import Organization

WORKSPACE_ACTIVE = "active"
WORKSPACE_SUSPENDED = "suspended"
_ALLOWED_SUSPENDED_WRITES = ("/leave", "/billing/cancel", "/billing/resume")


def is_workspace_active(organization: Organization) -> bool:
    return organization.lifecycle_status == WORKSPACE_ACTIVE


def workspace_is_active(db: Session, organization_id: uuid.UUID) -> bool:
    organization = db.get(Organization, organization_id)
    return organization is not None and is_workspace_active(organization)


def active_organizations() -> Select[uuid.UUID]:
    return select(Organization.id).where(Organization.lifecycle_status == WORKSPACE_ACTIVE)


def refuse_inactive_workspace(organization: Organization) -> None:
    if not is_workspace_active(organization):
        raise AppError(
            403,
            "workspace_suspended",
            "This workspace is suspended. Billing and account recovery remain available.",
        )


def refuse_suspended_mutation(organization: Organization, request: Request) -> None:
    if is_workspace_active(organization):
        return
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    path = request.url.path.rstrip("/")
    if any(path.endswith(suffix) for suffix in _ALLOWED_SUSPENDED_WRITES):
        return
    refuse_inactive_workspace(organization)


def suspend_workspace(organization: Organization, reason: str) -> dict[str, object]:
    before = organization.lifecycle_status
    organization.lifecycle_status = WORKSPACE_SUSPENDED
    organization.suspended_at = datetime.now(UTC)
    organization.suspension_reason = reason.strip()
    return {"before": before, "after": organization.lifecycle_status}


def restore_workspace(organization: Organization, reason: str) -> dict[str, object]:
    before = organization.lifecycle_status
    organization.lifecycle_status = WORKSPACE_ACTIVE
    organization.suspended_at = None
    organization.suspension_reason = reason.strip() or None
    return {"before": before, "after": organization.lifecycle_status}
