import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.domains.audit.models import AuditEvent
from app.domains.audit.service import record_event
from app.domains.automation.models import (
    AutomationStudioWorkflow,
    WorkflowDefinition,
    WorkflowRun,
    WorkflowStatus,
)
from app.domains.billing import provider
from app.domains.billing.models import (
    OrganizationSubscription,
    SubscriptionPlan,
    SubscriptionStatus,
    UsageLedgerEntry,
)
from app.domains.identity.models import Membership
from app.domains.knowledge.models import Document
from app.domains.observability.models import OperationTrace

PLAN_DEFINITIONS = {
    "free": {
        "name": "Free",
        "seats": 2,
        "ai_requests": 100,
        "knowledge_storage_bytes": 1_000_000_000,
        "active_workflows": 2,
    },
    "starter": {
        "name": "Starter",
        "seats": 5,
        "ai_requests": 1_000,
        "knowledge_storage_bytes": 10_000_000_000,
        "active_workflows": 10,
    },
    "pro": {
        "name": "Pro",
        "seats": 20,
        "ai_requests": 5_000,
        "knowledge_storage_bytes": 100_000_000_000,
        "active_workflows": 50,
    },
    "business": {
        "name": "Business",
        "seats": 100,
        "ai_requests": 25_000,
        "knowledge_storage_bytes": 1_000_000_000_000,
        "active_workflows": 200,
    },
}

PLAN_ORDER = {"free": 0, "starter": 1, "pro": 2, "business": 3}

# Feature access is deliberately conservative. Core product capabilities remain
# available on every configured plan; quotas and environment safeguards are
# enforced separately and cannot be bypassed by a paid sandbox subscription.
FEATURE_ACCESS = {
    "crm": {code: True for code in PLAN_DEFINITIONS},
    "knowledge": {code: True for code in PLAN_DEFINITIONS},
    "assistant": {code: True for code in PLAN_DEFINITIONS},
    "intelligence_center": {code: True for code in PLAN_DEFINITIONS},
    "automation_studio": {code: True for code in PLAN_DEFINITIONS},
    "automation_templates": {code: True for code in PLAN_DEFINITIONS},
    "analytics_exports": {code: True for code in PLAN_DEFINITIONS},
    "workspace_administration": {code: True for code in PLAN_DEFINITIONS},
    "integration_configuration": {code: True for code in PLAN_DEFINITIONS},
    "live_external_operations": {code: False for code in PLAN_DEFINITIONS},
    "public_inference": {code: False for code in PLAN_DEFINITIONS},
}

METERED_RESOURCES = {
    "seats": "active organization memberships; pending invitations do not reserve a seat",
    "ai_requests": "one completed or reserved logical Assistant/agent request",
    "knowledge_storage_bytes": "non-archived documents in pending, processing, or ready state",
    "active_workflows": "active legacy or Automation Studio workflow definitions",
}

USAGE_STATES = {"reserved", "completed", "released"}
MAX_CONCURRENT_WORKFLOW_EXECUTIONS = 1_000

# A delayed renewal webhook can arrive after the recorded period ends. Keep the
# paid Stripe plan for this long, then use Free limits until Stripe confirms the
# next period. Sandbox periods are not expired locally.
STRIPE_RENEWAL_GRACE = timedelta(hours=2)

_CHECKOUT_EVENTS = {
    "checkout.session.completed",
    "checkout.session.async_payment_succeeded",
}
_SUBSCRIPTION_EVENTS = {
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
}
_INVOICE_EVENTS = {
    "invoice.paid",
    "invoice.payment_failed",
}


def ensure_plans(db: Session) -> None:
    existing = set(db.scalars(select(SubscriptionPlan.code)))
    missing = [
        {"code": code, "name": definition["name"], "entitlements": definition}
        for code, definition in PLAN_DEFINITIONS.items()
        if code not in existing
    ]
    if missing:
        db.execute(
            insert(SubscriptionPlan)
            .values(missing)
            .on_conflict_do_nothing(index_elements=[SubscriptionPlan.code])
        )


def plan_for(db: Session, code: str) -> SubscriptionPlan:
    ensure_plans(db)
    row = db.scalar(
        select(SubscriptionPlan).where(
            SubscriptionPlan.code == code, SubscriptionPlan.active.is_(True)
        )
    )
    if row is None:
        raise AppError(400, "invalid_plan", "That subscription plan is unavailable")
    return row


def get_subscription(
    db: Session, organization_id: uuid.UUID, *, lock: bool = False
) -> OrganizationSubscription:
    query = select(OrganizationSubscription).where(
        OrganizationSubscription.organization_id == organization_id
    )
    if lock:
        query = query.with_for_update()
    row = db.scalar(query)
    if row is not None:
        _apply_due_sandbox_change(row)
        _ensure_usage_period(row)
        return row
    now = datetime.now(UTC)
    usage_start, usage_end = _usage_period_bounds(now)
    db.execute(
        insert(OrganizationSubscription)
        .values(
            organization_id=organization_id,
            plan_code="free",
            billing_interval="monthly",
            status=SubscriptionStatus.active,
            provider="sandbox",
            current_period_start=now,
            current_period_end=now + timedelta(days=30),
            usage_period_start=usage_start,
            usage_period_end=usage_end,
        )
        .on_conflict_do_nothing(index_elements=[OrganizationSubscription.organization_id])
    )
    row = db.scalars(query).one()
    _apply_due_sandbox_change(row)
    _ensure_usage_period(row)
    return row


def _usage_period_bounds(at: datetime) -> tuple[datetime, datetime]:
    """Return the UTC calendar-month product allowance window."""

    start = datetime(at.year, at.month, 1, tzinfo=UTC)
    if at.month == 12:
        end = datetime(at.year + 1, 1, 1, tzinfo=UTC)
    else:
        end = datetime(at.year, at.month + 1, 1, tzinfo=UTC)
    return start, end


def _billing_period_end(start: datetime, interval: str) -> datetime:
    return start + (timedelta(days=365) if interval == "yearly" else timedelta(days=30))


def _ensure_usage_period(row: OrganizationSubscription) -> None:
    now = datetime.now(UTC)
    if (
        row.usage_period_start is None
        or row.usage_period_end is None
        or row.usage_period_end <= now
    ):
        row.usage_period_start, row.usage_period_end = _usage_period_bounds(now)


def _apply_due_sandbox_change(row: OrganizationSubscription) -> None:
    if row.provider != "sandbox" or row.scheduled_change_at is None:
        return
    if row.current_period_end is None or row.current_period_end > datetime.now(UTC):
        return
    if row.cancel_at_period_end:
        row.plan_code = "free"
        row.billing_interval = "monthly"
        row.status = SubscriptionStatus.active
        row.cancel_at_period_end = False
    elif row.scheduled_plan_code is not None:
        row.plan_code = row.scheduled_plan_code
        row.billing_interval = row.scheduled_billing_interval or row.billing_interval
        row.status = SubscriptionStatus.active
    row.scheduled_plan_code = None
    row.scheduled_billing_interval = None
    row.scheduled_change_at = None
    now = datetime.now(UTC)
    row.current_period_start = now
    row.current_period_end = _billing_period_end(now, row.billing_interval)
    row.usage_period_start, row.usage_period_end = _usage_period_bounds(now)


def entitlement_plan_code(row: OrganizationSubscription) -> str:
    # Trialing, past due, canceled, and expired are not confirmed payment.
    if row.status != SubscriptionStatus.active:
        return "free"
    period_end = row.current_period_end
    if (
        row.provider == "stripe"
        and period_end is not None
        and period_end <= datetime.now(UTC) - STRIPE_RENEWAL_GRACE
    ):
        return "free"
    return row.plan_code


def scheduled_cancellation(db: Session, organization_id: uuid.UUID) -> bool:
    row = db.scalar(
        select(OrganizationSubscription.cancel_at_period_end).where(
            OrganizationSubscription.organization_id == organization_id
        )
    )
    if row is True:
        return True
    details = db.scalar(
        select(AuditEvent.details)
        .where(
            AuditEvent.organization_id == organization_id,
            AuditEvent.action == "stripe_subscription_reconciled",
        )
        .order_by(AuditEvent.created_at.desc())
        .limit(1)
    )
    return isinstance(details, dict) and details.get("cancels_at_period_end") is True


def billing_attention(row: OrganizationSubscription, cancels_at_period_end: bool) -> str | None:
    if row.pending_plan_code:
        return "checkout_pending"
    if row.status == SubscriptionStatus.past_due:
        return "payment_failed"
    if row.status == SubscriptionStatus.canceled:
        return "canceled"
    if row.status == SubscriptionStatus.expired:
        return "expired"
    if row.status == SubscriptionStatus.trialing:
        return "payment_unconfirmed"
    if cancels_at_period_end:
        return "cancels_at_period_end"
    if entitlement_plan_code(row) != row.plan_code:
        return "period_lapsed"
    return None


def checkout_available(row: OrganizationSubscription) -> bool:
    if row.pending_plan_code:
        return False
    if get_settings().billing_provider != "stripe":
        return True
    if row.provider != "stripe" or not row.provider_subscription_id:
        return True
    if row.status in {SubscriptionStatus.past_due, SubscriptionStatus.trialing}:
        return False
    if row.status in {SubscriptionStatus.canceled, SubscriptionStatus.expired}:
        return True
    return entitlement_plan_code(row) == "free" and row.plan_code != "free"


def usage(db: Session, organization_id: uuid.UUID) -> dict[str, int]:
    subscription = get_subscription(db, organization_id)
    period_start = subscription.usage_period_start or _usage_period_bounds(datetime.now(UTC))[0]
    period_end = subscription.usage_period_end or _usage_period_bounds(datetime.now(UTC))[1]
    legacy_period_start = subscription.current_period_start or period_start
    legacy_period_end = subscription.current_period_end or period_end
    seats = (
        db.scalar(
            select(func.count(Membership.id)).where(Membership.organization_id == organization_id)
        )
        or 0
    )
    storage = (
        db.scalar(
            select(func.coalesce(func.sum(Document.byte_size), 0)).where(
                Document.organization_id == organization_id,
                Document.archived_at.is_(None),
                Document.status != "failed",
            )
        )
        or 0
    )
    ledger_ai = (
        db.scalar(
            select(func.coalesce(func.sum(UsageLedgerEntry.quantity), 0)).where(
                UsageLedgerEntry.organization_id == organization_id,
                UsageLedgerEntry.resource_type == "ai_requests",
                UsageLedgerEntry.state.in_(["reserved", "completed"]),
                UsageLedgerEntry.period_start == period_start,
                UsageLedgerEntry.period_end == period_end,
            )
        )
        or 0
    )
    # Transitional records are retained for historical auditability. New
    # Assistant and agent requests use the ledger and never add a second
    # commercial trace. Legacy agent traces marked as ledger-metered are
    # excluded to prevent the historical double-counting pattern.
    legacy_ai = (
        db.scalar(
            select(func.count(OperationTrace.id)).where(
                OperationTrace.organization_id == organization_id,
                OperationTrace.operation.in_(
                    ["agent_run", "assistant", "metered_assistant_request"]
                ),
                OperationTrace.started_at >= legacy_period_start,
                OperationTrace.started_at < legacy_period_end,
                OperationTrace.detail["commercial_metered"].as_boolean().is_not(False),
            )
        )
        or 0
    )
    legacy_workflows = (
        db.scalar(
            select(func.count(WorkflowDefinition.id)).where(
                WorkflowDefinition.organization_id == organization_id,
                WorkflowDefinition.active.is_(True),
                WorkflowDefinition.archived_at.is_(None),
            )
        )
        or 0
    )
    studio_workflows = (
        db.scalar(
            select(func.count(AutomationStudioWorkflow.id)).where(
                AutomationStudioWorkflow.organization_id == organization_id,
                AutomationStudioWorkflow.status == "active",
                AutomationStudioWorkflow.archived_at.is_(None),
            )
        )
        or 0
    )
    return {
        "seats": int(seats),
        "ai_requests": int(ledger_ai) + int(legacy_ai),
        "knowledge_storage_bytes": int(storage),
        "active_workflows": int(legacy_workflows) + int(studio_workflows),
    }


def enforce_limit(db: Session, organization_id: uuid.UUID, key: str, additional: int = 1) -> None:
    if key not in PLAN_DEFINITIONS["free"]:
        raise AppError(400, "invalid_entitlement", "That resource is not a billable entitlement")
    if additional < 0:
        raise AppError(400, "invalid_entitlement_quantity", "The requested quantity is invalid")
    subscription = get_subscription(db, organization_id, lock=True)
    plan = plan_for(db, entitlement_plan_code(subscription))
    current = usage(db, organization_id).get(key, 0)
    if current + additional > int(plan.entitlements.get(key, 0)):
        raise AppError(
            402,
            "entitlement_limit_reached",
            f"Your plan allows {int(plan.entitlements.get(key, 0))} {key.replace('_', ' ')}; "
            f"{current} are currently used and this operation needs {additional} more",
        )


def enforce_workflow_definition_limit(db: Session, organization_id: uuid.UUID) -> None:
    subscription = get_subscription(db, organization_id, lock=True)
    plan_code = entitlement_plan_code(subscription)
    plan = plan_for(db, plan_code)
    entitlements = plan.entitlements if isinstance(plan.entitlements, dict) else {}
    raw_limit = entitlements.get("active_workflows")
    if isinstance(raw_limit, int) and not isinstance(raw_limit, bool):
        allowed = raw_limit
    elif isinstance(raw_limit, float):
        allowed = int(raw_limit)
    elif isinstance(raw_limit, str) and raw_limit.strip().isdigit():
        allowed = int(raw_limit.strip())
    else:
        allowed = 0
    if allowed < 1:
        plan_default = PLAN_DEFINITIONS.get(plan_code, PLAN_DEFINITIONS["free"])["active_workflows"]
        allowed = plan_default if isinstance(plan_default, int) else 2
    current = usage(db, organization_id).get("active_workflows", 0)
    if current + 1 > allowed:
        raise AppError(
            402,
            "entitlement_limit_reached",
            f"Your plan allows {allowed} active workflows; {current} are active. "
            "Deactivate another workflow or upgrade the subscription before activating this one.",
        )


def enforce_workflow_execution_safeguard(db: Session, organization_id: uuid.UUID) -> None:
    """Keep runtime execution bounded without treating runs as active definitions."""

    legacy = (
        db.scalar(
            select(func.count(WorkflowRun.id)).where(
                WorkflowRun.organization_id == organization_id,
                WorkflowRun.status.in_(
                    [WorkflowStatus.pending, WorkflowStatus.dispatching, WorkflowStatus.accepted]
                ),
            )
        )
        or 0
    )
    studio = (
        db.scalar(
            select(func.count()).where(
                AutomationStudioWorkflow.organization_id == organization_id,
                AutomationStudioWorkflow.status == "active",
            )
        )
        or 0
    )
    if int(legacy) + int(studio) >= MAX_CONCURRENT_WORKFLOW_EXECUTIONS:
        raise AppError(
            429,
            "workflow_execution_limit",
            "The workspace runtime safeguard is temporarily limiting new workflow work",
        )


def reserve_usage(
    db: Session,
    organization_id: uuid.UUID,
    resource_type: str,
    quantity: int = 1,
    *,
    event_key: str,
    source: str,
    logical_operation_id: str | None = None,
    provenance: dict[str, object] | None = None,
) -> UsageLedgerEntry:
    """Reserve quota atomically and idempotently within the current usage month."""

    if resource_type not in METERED_RESOURCES:
        raise AppError(400, "invalid_entitlement", "That resource is not metered")
    if quantity <= 0:
        raise AppError(400, "invalid_entitlement_quantity", "The requested quantity is invalid")
    subscription = get_subscription(db, organization_id, lock=True)
    period_start = subscription.usage_period_start
    period_end = subscription.usage_period_end
    if period_start is None or period_end is None:
        _ensure_usage_period(subscription)
        period_start, period_end = subscription.usage_period_start, subscription.usage_period_end
    assert period_start is not None and period_end is not None
    existing = db.scalar(
        select(UsageLedgerEntry).where(UsageLedgerEntry.event_key == event_key).with_for_update()
    )
    if existing is not None:
        if existing.state == "released":
            raise AppError(
                409,
                "usage_event_released",
                "This logical operation was already released; retry with a new operation id",
            )
        return existing
    plan = plan_for(db, entitlement_plan_code(subscription))
    current = usage(db, organization_id).get(resource_type, 0)
    if current + quantity > int(plan.entitlements.get(resource_type, 0)):
        raise AppError(
            402,
            "entitlement_limit_reached",
            f"Your plan allows {int(plan.entitlements.get(resource_type, 0))} "
            f"{resource_type.replace('_', ' ')}; {current} are currently used and this "
            f"operation needs {quantity} more",
        )
    entry = UsageLedgerEntry(
        organization_id=organization_id,
        resource_type=resource_type,
        quantity=quantity,
        event_key=event_key,
        logical_operation_id=logical_operation_id,
        period_start=period_start,
        period_end=period_end,
        state="reserved",
        source=source,
        provenance=provenance or {},
    )
    db.add(entry)
    db.flush()
    return entry


def settle_usage(db: Session, entry: UsageLedgerEntry, *, completed: bool) -> UsageLedgerEntry:
    if entry.state in {"completed", "released"}:
        return entry
    entry.state = "completed" if completed else "released"
    entry.settled_at = datetime.now(UTC)
    db.flush()
    return entry


def meter_assistant_request(
    db: Session, organization_id: uuid.UUID, *, logical_operation_id: str | None = None
) -> UsageLedgerEntry:
    operation_id = logical_operation_id or uuid.uuid4().hex
    entry = reserve_usage(
        db,
        organization_id,
        "ai_requests",
        event_key=f"ai-request:{operation_id}",
        logical_operation_id=operation_id,
        source="assistant.logical_request",
    )
    settle_usage(db, entry, completed=True)
    db.commit()
    db.refresh(entry)
    return entry


def change_subscription(
    db: Session, organization_id: uuid.UUID, actor_id: uuid.UUID, plan_code: str, interval: str
) -> OrganizationSubscription:
    if get_settings().billing_provider != "sandbox":
        raise AppError(
            409, "provider_managed_subscription", "The payment provider manages this subscription"
        )
    if interval not in {"monthly", "yearly"}:
        raise AppError(400, "invalid_billing_interval", "Choose monthly or yearly billing")
    plan_for(db, plan_code)
    row = get_subscription(db, organization_id, lock=True)
    if row.provider != "sandbox":
        raise AppError(
            409, "provider_managed_subscription", "The payment provider manages this subscription"
        )
    if (
        row.plan_code == plan_code
        and row.billing_interval == interval
        and not row.scheduled_plan_code
    ):
        db.commit()
        return row
    current_rank = PLAN_ORDER.get(row.plan_code, 0)
    requested_rank = PLAN_ORDER[plan_code]
    if requested_rank < current_rank or (
        requested_rank == current_rank and row.billing_interval != interval
    ):
        row.scheduled_plan_code = plan_code
        row.scheduled_billing_interval = interval
        row.scheduled_change_at = row.current_period_end or (datetime.now(UTC) + timedelta(days=30))
        row.cancel_at_period_end = False
        action = "subscription_change_scheduled"
    else:
        row.plan_code, row.billing_interval, row.status = (
            plan_code,
            interval,
            SubscriptionStatus.active,
        )
        row.cancel_at_period_end = False
        row.scheduled_plan_code = None
        row.scheduled_billing_interval = None
        row.scheduled_change_at = None
        row.pending_plan_code = None
        row.pending_billing_interval = None
        row.pending_checkout_at = None
        if row.current_period_start is None:
            now = datetime.now(UTC)
            row.current_period_start = now
            row.current_period_end = _billing_period_end(now, interval)
        action = "subscription_changed"
    record_event(
        db,
        organization_id,
        action,
        {
            "plan": plan_code,
            "interval": interval,
            "provider": row.provider,
            "effective_at": row.scheduled_change_at.isoformat()
            if row.scheduled_change_at is not None
            else None,
        },
        actor_id=actor_id,
    )
    db.commit()
    db.refresh(row)
    return row


def cancel_subscription(
    db: Session, organization_id: uuid.UUID, actor_id: uuid.UUID
) -> OrganizationSubscription:
    if get_settings().billing_provider != "sandbox":
        raise AppError(
            409,
            "provider_managed_subscription",
            "Stripe cancellation is managed in the customer portal",
        )
    row = get_subscription(db, organization_id, lock=True)
    if row.plan_code == "free":
        return row
    row.cancel_at_period_end = True
    row.scheduled_plan_code = "free"
    row.scheduled_billing_interval = "monthly"
    row.scheduled_change_at = row.current_period_end or (datetime.now(UTC) + timedelta(days=30))
    record_event(
        db,
        organization_id,
        "subscription_cancellation_scheduled",
        {
            "effective_at": row.scheduled_change_at.isoformat()
            if row.scheduled_change_at is not None
            else None
        },
        actor_id=actor_id,
    )
    db.commit()
    db.refresh(row)
    return row


def resume_subscription(
    db: Session, organization_id: uuid.UUID, actor_id: uuid.UUID
) -> OrganizationSubscription:
    if get_settings().billing_provider != "sandbox":
        raise AppError(
            409,
            "provider_managed_subscription",
            "Stripe cancellation is managed in the customer portal",
        )
    row = get_subscription(db, organization_id, lock=True)
    row.cancel_at_period_end = False
    if row.scheduled_plan_code == "free":
        row.scheduled_plan_code = None
        row.scheduled_billing_interval = None
        row.scheduled_change_at = None
    record_event(db, organization_id, "subscription_cancellation_reversed", {}, actor_id=actor_id)
    db.commit()
    db.refresh(row)
    return row


def feature_matrix(plan_code: str) -> dict[str, bool]:
    return {
        feature: bool(access.get(plan_code, False)) for feature, access in FEATURE_ACCESS.items()
    }


def has_feature(db: Session, organization_id: uuid.UUID, feature: str) -> bool:
    subscription = get_subscription(db, organization_id)
    plan_code = entitlement_plan_code(subscription)
    return bool(FEATURE_ACCESS.get(feature, {}).get(plan_code, False))


def usage_breakdown(db: Session, organization_id: uuid.UUID) -> dict[str, dict[str, int]]:
    subscription = get_subscription(db, organization_id)
    limits = plan_for(db, entitlement_plan_code(subscription)).entitlements
    current = usage(db, organization_id)
    reserved: dict[str, int] = {}
    for resource in METERED_RESOURCES:
        reserved[resource] = int(
            db.scalar(
                select(func.coalesce(func.sum(UsageLedgerEntry.quantity), 0)).where(
                    UsageLedgerEntry.organization_id == organization_id,
                    UsageLedgerEntry.resource_type == resource,
                    UsageLedgerEntry.state == "reserved",
                    UsageLedgerEntry.period_start == subscription.usage_period_start,
                    UsageLedgerEntry.period_end == subscription.usage_period_end,
                )
            )
            or 0
        )
    return {
        resource: {
            "consumed": int(current.get(resource, 0)),
            "reserved": reserved[resource],
            "limit": int(limits.get(resource, 0)),
            "remaining": max(0, int(limits.get(resource, 0)) - int(current.get(resource, 0))),
        }
        for resource in METERED_RESOURCES
    }


def reconcile_provider_event(db: Session, payload: dict[str, object]) -> None:
    event_type = payload.get("type")
    if not isinstance(event_type, str) or event_type not in (
        _CHECKOUT_EVENTS | _SUBSCRIPTION_EVENTS | _INVOICE_EVENTS
    ):
        return
    data = payload.get("data")
    obj = data.get("object") if isinstance(data, dict) else None
    if not isinstance(obj, dict):
        return
    # Checkout can finish before Stripe collects payment. Leave the current plan
    # in place until a later event retrieves an active subscription.
    if event_type in _CHECKOUT_EVENTS and obj.get("payment_status") not in (
        "paid",
        "no_payment_required",
    ):
        return
    subscription_id = _provider_subscription_id(event_type, obj)
    customer_id = _stripe_id(obj.get("customer"))
    if subscription_id is None or customer_id is None:
        return
    row = db.scalar(
        select(OrganizationSubscription)
        .where(OrganizationSubscription.provider_customer_id == customer_id)
        .with_for_update()
    )
    if row is None:
        return
    event_id = payload.get("id")
    event_created = payload.get("created")
    if (
        type(event_created) is int
        and row.last_provider_event_created_at is not None
        and event_created < row.last_provider_event_created_at
    ):
        return
    reference = obj.get("client_reference_id")
    if event_type in _CHECKOUT_EVENTS and reference != str(row.organization_id):
        return
    # The event names the subscription. The live Stripe subscription decides the
    # plan, period, and status, so an older event cannot restore a replaced one.
    current = provider.retrieve_subscription(subscription_id)
    if current.get("customer") != customer_id or current.get("livemode") is not False:
        raise AppError(
            409, "billing_subscription_mismatch", "Stripe subscription ownership differs"
        )
    metadata = current.get("metadata")
    same_subscription = row.provider_subscription_id == subscription_id
    if not same_subscription:
        if not isinstance(metadata, dict) or metadata.get("atlas_organization") != str(
            row.organization_id
        ):
            return
        if row.provider_subscription_id and row.status not in {
            SubscriptionStatus.canceled,
            SubscriptionStatus.expired,
        }:
            return
        if current.get("status") != "active":
            return

    provider_status = str(current.get("status", ""))
    status = {
        "active": SubscriptionStatus.active,
        "trialing": SubscriptionStatus.trialing,
        "past_due": SubscriptionStatus.past_due,
        "unpaid": SubscriptionStatus.past_due,
        "paused": SubscriptionStatus.past_due,
        "canceled": SubscriptionStatus.canceled,
        "incomplete": SubscriptionStatus.expired,
        "incomplete_expired": SubscriptionStatus.expired,
    }.get(provider_status)
    if status is None:
        raise AppError(
            502, "billing_status_unknown", "The payment provider returned an unknown status"
        )
    items = current.get("items")
    lines = items.get("data") if isinstance(items, dict) else None
    if not isinstance(lines, list) or len(lines) != 1 or not isinstance(lines[0], dict):
        raise AppError(409, "billing_price_unavailable", "This subscription must have one plan")
    item = lines[0]
    price = item.get("price")
    price_id = price.get("id") if isinstance(price, dict) else None
    selections = [key for key, value in provider.price_map().items() if value == price_id]
    if len(selections) != 1:
        raise AppError(
            409, "billing_price_unavailable", "The Stripe price is not mapped to one plan"
        )
    code, sep, interval = selections[0].partition(":")
    if not sep or interval not in {"monthly", "yearly"}:
        raise AppError(409, "billing_price_unavailable", "The Stripe billing interval is invalid")
    plan_for(db, code)
    period_start = item.get("current_period_start", current.get("current_period_start"))
    period_end = item.get("current_period_end", current.get("current_period_end"))
    if type(period_start) is not int or type(period_end) is not int or period_start >= period_end:
        raise AppError(
            409, "billing_period_unavailable", "The payment provider returned an invalid period"
        )
    cancels = _cancels_at_period_end(current)
    previous_cancel = scheduled_cancellation(db, row.organization_id)
    snapshot = (
        row.plan_code,
        row.billing_interval,
        row.status,
        row.provider_subscription_id,
        previous_cancel,
    )
    row.plan_code = code
    row.billing_interval = interval
    row.status = status
    row.provider = "stripe"
    row.provider_subscription_id = subscription_id
    row.current_period_start = datetime.fromtimestamp(period_start, UTC)
    row.current_period_end = datetime.fromtimestamp(period_end, UTC)
    row.cancel_at_period_end = cancels
    row.pending_plan_code = None
    row.pending_billing_interval = None
    row.pending_checkout_at = None
    if type(event_created) is int:
        row.last_provider_event_created_at = event_created
    if isinstance(event_id, str):
        row.last_provider_event_id = event_id
    # Provider period changes start a fresh monthly product allowance window;
    # annual billing still receives monthly usage periods.
    row.usage_period_start, row.usage_period_end = _usage_period_bounds(row.current_period_start)
    if snapshot != (code, interval, status, subscription_id, cancels):
        record_event(
            db,
            row.organization_id,
            "stripe_subscription_reconciled",
            {
                "plan": code,
                "interval": interval,
                "status": status.value,
                "cancels_at_period_end": cancels,
            },
        )


def _provider_subscription_id(event_type: str, obj: dict[str, object]) -> str | None:
    if event_type in _CHECKOUT_EVENTS:
        return _stripe_id(obj.get("subscription"))
    if event_type in _INVOICE_EVENTS:
        direct = _stripe_id(obj.get("subscription"))
        if direct is not None:
            return direct
        parent = obj.get("parent")
        if not isinstance(parent, dict):
            return None
        details = parent.get("subscription_details")
        if not isinstance(details, dict):
            return None
        return _stripe_id(details.get("subscription"))
    if event_type in _SUBSCRIPTION_EVENTS:
        return _stripe_id(obj.get("id"))
    return None


def _stripe_id(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    if isinstance(value, dict):
        nested = value.get("id")
        if isinstance(nested, str) and nested:
            return nested
    return None


def _cancels_at_period_end(current: dict[str, object]) -> bool:
    if current.get("cancel_at_period_end") is True:
        return True
    cancel_at = current.get("cancel_at")
    return type(cancel_at) is int and cancel_at > 0
