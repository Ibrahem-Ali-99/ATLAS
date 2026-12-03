import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.domains.approvals.models import Approval, ApprovalStatus
from app.domains.audit.models import AuditEvent
from app.domains.automation.models import (
    AutomationStudioWorkflow,
    WorkflowDefinition,
    WorkflowRun,
    WorkflowStatus,
)
from app.domains.billing.service import entitlement_plan_code, get_subscription, usage
from app.domains.identity.lifecycle import (
    WORKSPACE_ACTIVE,
    WORKSPACE_SUSPENDED,
    restore_workspace,
    suspend_workspace,
)
from app.domains.identity.models import Membership, Organization, User
from app.domains.observability.models import WorkerHeartbeat
from app.domains.platform.models import PlatformAdminEvent, PlatformOperator

SANDBOX_RECURRING_NOTE = (
    "Sandbox plan counts are not commercial revenue. Recurring value is not reported as MRR or ARR."
)


def configured_operator_emails() -> set[str]:
    return {
        item.strip().lower()
        for item in get_settings().platform_operator_emails.split(",")
        if item.strip()
    }


def record_platform_event(
    db: Session,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    organization_id: uuid.UUID | None,
    reason: str,
    before_state: dict[str, object],
    after_state: dict[str, object],
    outcome: str = "accepted",
) -> PlatformAdminEvent:
    event = PlatformAdminEvent(
        actor_id=actor_id,
        action=action,
        organization_id=organization_id,
        reason=reason,
        before_state=before_state,
        after_state=after_state,
        outcome=outcome,
    )
    db.add(event)
    db.flush()
    return event


def grant_platform_operator(
    db: Session,
    user: User,
    *,
    reason: str,
    actor_id: uuid.UUID | None = None,
) -> PlatformOperator:
    row = db.get(PlatformOperator, user.id)
    if row is None:
        row = PlatformOperator(user_id=user.id, granted_by_user_id=actor_id, reason=reason)
        db.add(row)
    else:
        row.revoked_at = None
        row.reason = reason
        row.granted_at = datetime.now(UTC)
        row.granted_by_user_id = actor_id
    record_platform_event(
        db,
        actor_id=actor_id,
        action="platform_operator_granted",
        organization_id=None,
        reason=reason,
        before_state={},
        after_state={"user_id": str(user.id)},
    )
    db.flush()
    return row


def revoke_platform_operator(
    db: Session, user: User, *, reason: str, actor_id: uuid.UUID | None = None
) -> None:
    row = db.get(PlatformOperator, user.id)
    if row is None or row.revoked_at is not None:
        return
    row.revoked_at = datetime.now(UTC)
    record_platform_event(
        db,
        actor_id=actor_id,
        action="platform_operator_revoked",
        organization_id=None,
        reason=reason,
        before_state={"user_id": str(user.id)},
        after_state={"revoked": True},
    )


def is_platform_operator(db: Session, user: User) -> bool:
    row = db.get(PlatformOperator, user.id)
    if row is not None and row.revoked_at is None:
        return True
    if user.email not in configured_operator_emails():
        return False
    grant_platform_operator(db, user, reason="Configured platform operator email", actor_id=user.id)
    db.commit()
    return True


def require_reason(reason: str) -> str:
    cleaned = reason.strip()
    if len(cleaned) < 8:
        raise AppError(
            400, "reason_required", "Consequential platform actions require a documented reason"
        )
    return cleaned


def overview(db: Session) -> dict[str, object]:
    from app.domains.billing.service import ensure_plans

    ensure_plans(db)
    registered = db.scalar(select(func.count(User.id))) or 0
    verified = (
        db.scalar(select(func.count(User.id)).where(User.email_verified_at.is_not(None))) or 0
    )
    organizations = db.scalar(select(func.count(Organization.id))) or 0
    active = (
        db.scalar(
            select(func.count(Organization.id)).where(
                Organization.lifecycle_status == WORKSPACE_ACTIVE
            )
        )
        or 0
    )
    suspended = (
        db.scalar(
            select(func.count(Organization.id)).where(
                Organization.lifecycle_status == WORKSPACE_SUSPENDED
            )
        )
        or 0
    )
    memberships = db.scalar(select(func.count(Membership.id))) or 0
    distribution: dict[str, int] = {}
    entitled: dict[str, int] = {}
    metered = 0
    for organization in db.scalars(select(Organization)).all():
        subscription = get_subscription(db, organization.id)
        distribution[subscription.plan_code] = distribution.get(subscription.plan_code, 0) + 1
        entitled_code = entitlement_plan_code(subscription)
        entitled[entitled_code] = entitled.get(entitled_code, 0) + 1
        metered += int(usage(db, organization.id).get("ai_requests", 0))
    since = datetime.now(UTC) - timedelta(days=7)
    active_workflows = (
        db.scalar(
            select(func.count(WorkflowDefinition.id)).where(
                WorkflowDefinition.active.is_(True), WorkflowDefinition.archived_at.is_(None)
            )
        )
        or 0
    ) + (
        db.scalar(
            select(func.count(AutomationStudioWorkflow.id)).where(
                AutomationStudioWorkflow.status == "active",
                AutomationStudioWorkflow.archived_at.is_(None),
            )
        )
        or 0
    )
    recent_runs = (
        db.scalar(select(func.count(WorkflowRun.id)).where(WorkflowRun.created_at >= since)) or 0
    )
    failed_runs = (
        db.scalar(
            select(func.count(WorkflowRun.id)).where(WorkflowRun.status == WorkflowStatus.failed)
        )
        or 0
    )
    pending_approvals = (
        db.scalar(select(func.count(Approval.id)).where(Approval.status == ApprovalStatus.pending))
        or 0
    )
    return {
        "registered_accounts": int(registered),
        "verified_accounts": int(verified),
        "organization_count": int(organizations),
        "active_organizations": int(active),
        "suspended_organizations": int(suspended),
        "membership_count": int(memberships),
        "subscription_distribution": distribution,
        "entitled_plan_distribution": entitled,
        "active_workflow_definitions": int(active_workflows),
        "recent_workflow_runs": int(recent_runs),
        "failed_workflow_runs": int(failed_runs),
        "pending_approvals": int(pending_approvals),
        "metered_ai_requests": int(metered),
        "sandbox_recurring_value_note": SANDBOX_RECURRING_NOTE,
    }


def _row_for(db: Session, organization: Organization) -> dict[str, object]:
    subscription = get_subscription(db, organization.id)
    used = usage(db, organization.id)
    last_activity = db.scalar(
        select(func.max(AuditEvent.created_at)).where(AuditEvent.organization_id == organization.id)
    )
    return {
        "id": organization.id,
        "name": organization.name,
        "slug": organization.slug,
        "created_at": organization.created_at,
        "lifecycle_status": organization.lifecycle_status,
        "plan_code": subscription.plan_code,
        "entitled_plan_code": entitlement_plan_code(subscription),
        "seats": used.get("seats", 0),
        "usage": used,
        "last_admin_activity_at": last_activity,
    }


def list_organizations(
    db: Session,
    *,
    query: str = "",
    lifecycle_status: str | None = None,
    plan_code: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[dict[str, object]], int]:
    statement = select(Organization)
    if query.strip():
        term = f"%{query.strip().lower()}%"
        statement = statement.where(
            or_(func.lower(Organization.name).like(term), func.lower(Organization.slug).like(term))
        )
    if lifecycle_status:
        statement = statement.where(Organization.lifecycle_status == lifecycle_status)
    rows = list(db.scalars(statement.order_by(Organization.created_at.desc())).all())
    items: list[dict[str, object]] = []
    for organization in rows:
        item = _row_for(db, organization)
        if plan_code and item["plan_code"] != plan_code and item["entitled_plan_code"] != plan_code:
            continue
        items.append(item)
    total = len(items)
    return items[offset : offset + limit], total


def organization_detail(db: Session, organization_id: uuid.UUID) -> dict[str, object]:
    organization = db.get(Organization, organization_id)
    if organization is None:
        raise AppError(404, "not_found", "Resource not found")
    subscription = get_subscription(db, organization.id)
    used = usage(db, organization.id)
    restrictions: list[str] = []
    if organization.lifecycle_status == WORKSPACE_SUSPENDED:
        restrictions.append("Workspace writes, invitations, and background execution are blocked.")
    for key, consumed in used.items():
        limit = int(subscription_limit(db, organization.id, key))
        if consumed >= limit:
            restrictions.append(
                f"{key.replace('_', ' ')} allowance is exhausted ({consumed}/{limit})."
            )
    if subscription.scheduled_plan_code:
        restrictions.append(
            f"A change to {subscription.scheduled_plan_code} is scheduled at period end."
        )
    if subscription.cancel_at_period_end:
        restrictions.append("Cancellation is scheduled for the current billing period end.")
    settings = get_settings()
    billing_state = (
        "sandbox-restricted" if settings.billing_provider != "stripe" else "provider-configured"
    )
    inference_state = "disabled" if not settings.public_inference_enabled else "configured"
    delivery_state = "disabled" if not settings.email_live_enabled else "configured"
    diagnostics = [
        f"Live billing is {billing_state}.",
        f"Public inference is {inference_state}.",
        f"Live email delivery is {delivery_state}.",
    ]
    return {
        **_row_for(db, organization),
        "suspension_reason": organization.suspension_reason,
        "suspended_at": organization.suspended_at,
        "subscription": {
            "plan_code": subscription.plan_code,
            "entitled_plan_code": entitlement_plan_code(subscription),
            "status": subscription.status.value
            if hasattr(subscription.status, "value")
            else str(subscription.status),
            "billing_interval": subscription.billing_interval,
            "cancels_at_period_end": subscription.cancel_at_period_end,
            "scheduled_plan_code": subscription.scheduled_plan_code,
            "current_period_start": subscription.current_period_start,
            "current_period_end": subscription.current_period_end,
            "usage_period_start": subscription.usage_period_start,
            "usage_period_end": subscription.usage_period_end,
            "provider": subscription.provider,
            "attention": None,
        },
        "restrictions": restrictions,
        "diagnostics": diagnostics,
    }


def subscription_limit(db: Session, organization_id: uuid.UUID, key: str) -> int:
    from app.domains.billing.service import plan_for

    subscription = get_subscription(db, organization_id)
    plan = plan_for(db, entitlement_plan_code(subscription))
    return int(plan.entitlements.get(key, 0))


def set_lifecycle(
    db: Session,
    organization_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
    suspend: bool,
    reason: str,
) -> dict[str, object]:
    documented = require_reason(reason)
    organization = db.get(Organization, organization_id)
    if organization is None:
        raise AppError(404, "not_found", "Resource not found")
    plan_code = get_subscription(db, organization.id).plan_code
    if suspend:
        if organization.lifecycle_status == WORKSPACE_SUSPENDED:
            raise AppError(
                409, "workspace_already_suspended", "This workspace is already suspended"
            )
        change = suspend_workspace(organization, documented)
        action = "workspace_suspended"
    else:
        if organization.lifecycle_status == WORKSPACE_ACTIVE:
            raise AppError(409, "workspace_already_active", "This workspace is already active")
        change = restore_workspace(organization, documented)
        action = "workspace_restored"
    record_platform_event(
        db,
        actor_id=actor_id,
        action=action,
        organization_id=organization.id,
        reason=documented,
        before_state={"lifecycle_status": change["before"], "plan_code": plan_code},
        after_state={"lifecycle_status": change["after"], "plan_code": plan_code},
    )
    db.commit()
    db.refresh(organization)
    return organization_detail(db, organization.id)


def list_events(
    db: Session, *, organization_id: uuid.UUID | None = None
) -> list[PlatformAdminEvent]:
    statement = select(PlatformAdminEvent).order_by(PlatformAdminEvent.created_at.desc()).limit(100)
    if organization_id is not None:
        statement = statement.where(PlatformAdminEvent.organization_id == organization_id)
    return list(db.scalars(statement).all())


def health(db: Session) -> list[dict[str, str]]:
    settings = get_settings()
    components: list[dict[str, str]] = []
    try:
        db.execute(select(1))
        components.append(
            {"name": "database", "state": "healthy", "detail": "The API can read PostgreSQL."}
        )
    except Exception:
        components.append(
            {
                "name": "database",
                "state": "unavailable",
                "detail": "The API cannot read PostgreSQL.",
            }
        )
    heartbeat = db.scalar(
        select(WorkerHeartbeat).order_by(WorkerHeartbeat.heartbeat_at.desc()).limit(1)
    )
    if heartbeat is None:
        components.append(
            {
                "name": "automation_worker",
                "state": "unknown",
                "detail": "No worker heartbeat has been recorded yet.",
            }
        )
    else:
        age = datetime.now(UTC) - heartbeat.heartbeat_at
        state = "healthy" if age < timedelta(minutes=5) else "degraded"
        components.append(
            {
                "name": "automation_worker",
                "state": state,
                "detail": f"Last heartbeat {int(age.total_seconds())}s ago ({heartbeat.status}).",
            }
        )
    components.append(
        {
            "name": "public_inference",
            "state": "disabled" if not settings.public_inference_enabled else "unknown",
            "detail": "Public inference stays off until separately authorized.",
        }
    )
    components.append(
        {
            "name": "live_billing",
            "state": "disabled" if settings.billing_provider != "stripe" else "unknown",
            "detail": "Paid billing is not enabled for this qualification.",
        }
    )
    components.append(
        {
            "name": "live_delivery",
            "state": "disabled" if not settings.email_live_enabled else "unknown",
            "detail": "Live email and WhatsApp delivery remain disabled.",
        }
    )
    components.append({"name": "api", "state": "healthy", "detail": "The API process is serving."})
    return components
