import hashlib
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import get_settings
from app.core.errors import AppError
from app.domains.billing.models import BillingWebhookEvent, SubscriptionPlan, SubscriptionStatus
from app.domains.billing.provider import (
    create_checkout_url,
    create_portal_url,
    ensure_customer,
    verified_event,
)
from app.domains.billing.service import (
    PLAN_ORDER,
    billing_attention,
    cancel_subscription,
    change_subscription,
    checkout_available,
    ensure_plans,
    entitlement_plan_code,
    feature_matrix,
    get_subscription,
    plan_for,
    reconcile_provider_event,
    resume_subscription,
    scheduled_cancellation,
    usage,
    usage_breakdown,
)
from app.domains.demo.guards import refuse_visitor_organization
from app.domains.identity.dependencies import CsrfAdmin, DbSession, Member

router = APIRouter(tags=["billing"])


class CheckoutBody(BaseModel):
    plan_code: str = Field(pattern=r"^(free|starter|pro|business)$")
    billing_interval: str = Field(default="monthly", pattern=r"^(monthly|yearly)$")


@router.get("/organizations/{organization_id}/billing/plans")
def plans(member: Member, db: DbSession) -> list[dict[str, object]]:
    ensure_plans(db)
    db.commit()
    rows = list(db.scalars(select(SubscriptionPlan).where(SubscriptionPlan.active.is_(True))).all())
    rows.sort(key=lambda item: PLAN_ORDER.get(item.code, 999))
    return [
        {
            "code": p.code,
            "name": p.name,
            "entitlements": p.entitlements,
            "features": feature_matrix(p.code),
        }
        for p in rows
    ]


@router.get("/organizations/{organization_id}/billing")
def status(member: Member, db: DbSession) -> dict[str, object]:
    row = get_subscription(db, member.organization.id)
    entitled = entitlement_plan_code(row)
    plan = plan_for(db, entitled)
    cancels = row.status in {
        SubscriptionStatus.active,
        SubscriptionStatus.trialing,
    } and scheduled_cancellation(db, row.organization_id)
    db.commit()
    breakdown = usage_breakdown(db, member.organization.id)
    return {
        "mode": get_settings().billing_provider,
        "pending_checkout": row.pending_plan_code is not None,
        "portal_available": row.provider == "stripe" and bool(row.provider_customer_id),
        "checkout_available": checkout_available(row),
        "attention": billing_attention(row, cancels),
        "subscription": {
            "plan_code": row.plan_code,
            "entitled_plan_code": entitled,
            "billing_interval": row.billing_interval,
            "status": row.status.value,
            "provider": row.provider,
            "cancels_at_period_end": cancels,
            "scheduled_plan_code": row.scheduled_plan_code,
            "scheduled_billing_interval": row.scheduled_billing_interval,
            "scheduled_change_at": row.scheduled_change_at,
            "current_period_start": row.current_period_start,
            "current_period_end": row.current_period_end,
            "usage_period_start": row.usage_period_start,
            "usage_period_end": row.usage_period_end,
        },
        "plan": plan.entitlements,
        "usage": usage(db, member.organization.id),
        "usage_breakdown": breakdown,
        "features": feature_matrix(entitled),
        "metering": {
            "period_policy": "UTC calendar month, independent of monthly or yearly billing",
            "resources": {
                "seats": "active memberships; invitation acceptance is the seat boundary",
                "ai_requests": (
                    "one logical Assistant or agent request; provider traces are operational only"
                ),
                "knowledge_storage_bytes": "non-archived pending, processing, and ready documents",
                "active_workflows": "active legacy and Automation Studio definitions",
            },
        },
    }


@router.post("/organizations/{organization_id}/billing/checkout")
def checkout(body: CheckoutBody, admin: CsrfAdmin, db: DbSession) -> dict[str, object]:
    refuse_visitor_organization(admin.organization)
    if get_settings().billing_provider == "stripe":
        if body.plan_code == "free":
            raise AppError(422, "billing_price_unavailable", "Choose a paid plan for checkout")
        row = get_subscription(db, admin.organization.id, lock=True)
        plan_for(db, body.plan_code)
        customer_id = row.provider_customer_id
        if customer_id is None:
            customer_id = ensure_customer(str(admin.organization.id))
            row.provider_customer_id = customer_id
            # Webhook reconciliation must see the customer binding before checkout can start.
            db.commit()
            get_subscription(db, admin.organization.id, lock=True)
        provider_url = create_checkout_url(
            body.plan_code,
            body.billing_interval,
            str(admin.organization.id),
            customer_id,
        )
        row.pending_plan_code = body.plan_code
        row.pending_billing_interval = body.billing_interval
        row.pending_checkout_at = datetime.now(UTC)
        db.commit()
        return {"mode": "stripe", "checkout_url": provider_url, "status": "pending"}
    row = change_subscription(
        db, admin.organization.id, admin.user.id, body.plan_code, body.billing_interval
    )
    return {
        "mode": "sandbox",
        "checkout_url": f"/settings?billing=updated&plan={row.plan_code}",
        "status": "scheduled" if row.scheduled_plan_code else row.status.value,
        "scheduled_plan_code": row.scheduled_plan_code,
        "scheduled_change_at": row.scheduled_change_at,
    }


@router.post("/organizations/{organization_id}/billing/cancel")
def cancel(admin: CsrfAdmin, db: DbSession) -> dict[str, object]:
    refuse_visitor_organization(admin.organization)
    row = cancel_subscription(db, admin.organization.id, admin.user.id)
    return {
        "mode": "sandbox",
        "status": row.status.value,
        "cancels_at_period_end": row.cancel_at_period_end,
        "scheduled_change_at": row.scheduled_change_at,
    }


@router.post("/organizations/{organization_id}/billing/resume")
def resume(admin: CsrfAdmin, db: DbSession) -> dict[str, object]:
    refuse_visitor_organization(admin.organization)
    row = resume_subscription(db, admin.organization.id, admin.user.id)
    return {
        "mode": "sandbox",
        "status": row.status.value,
        "cancels_at_period_end": row.cancel_at_period_end,
        "scheduled_change_at": row.scheduled_change_at,
    }


@router.post("/organizations/{organization_id}/billing/portal")
def portal(admin: CsrfAdmin, db: DbSession) -> dict[str, str]:
    refuse_visitor_organization(admin.organization)
    row = get_subscription(db, admin.organization.id)
    if row.provider != "stripe" or not row.provider_customer_id:
        raise AppError(
            503, "billing_portal_unavailable", "A self-service billing portal is unavailable"
        )
    return {"portal_url": create_portal_url(row.provider_customer_id)}


@router.post("/billing/webhooks/stripe")
async def stripe_webhook(request: Request, db: DbSession) -> dict[str, str]:
    body = await request.body()
    return await run_in_threadpool(
        _accept_stripe_event, db, body, request.headers.get("stripe-signature", "")
    )


def _accept_stripe_event(db: DbSession, body: bytes, signature: str) -> dict[str, str]:
    if get_settings().billing_provider != "stripe":
        raise AppError(503, "billing_provider_unavailable", "Stripe billing is disabled")
    payload = verified_event(body, signature)
    event_id = payload.get("id")
    if not isinstance(event_id, str) or not 1 <= len(event_id) <= 200:
        raise AppError(400, "invalid_webhook", "Webhook event id is required")
    digest = hashlib.sha256(body).hexdigest()
    receipt = db.scalar(
        insert(BillingWebhookEvent)
        .values(provider="stripe", event_id=event_id, payload_hash=digest)
        .on_conflict_do_nothing(index_elements=[BillingWebhookEvent.event_id])
        .returning(BillingWebhookEvent.id)
    )
    if receipt is None:
        previous_hash = db.scalar(
            select(BillingWebhookEvent.payload_hash).where(BillingWebhookEvent.event_id == event_id)
        )
        if previous_hash != digest:
            raise AppError(
                409, "webhook_event_conflict", "Webhook event differs from its recorded receipt"
            )
        return {"status": "already_processed", "event_id": event_id}
    reconcile_provider_event(db, payload)
    db.commit()
    return {"status": "accepted", "event_id": event_id}
