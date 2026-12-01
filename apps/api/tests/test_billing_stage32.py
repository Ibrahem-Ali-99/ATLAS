from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.automation.models import AutomationStudioWorkflow, WorkflowDefinition
from app.domains.billing.models import SubscriptionPlan, UsageLedgerEntry
from app.domains.billing.service import (
    PLAN_DEFINITIONS,
    enforce_workflow_definition_limit,
    feature_matrix,
    get_subscription,
    meter_assistant_request,
    reserve_usage,
    settle_usage,
    usage,
)
from app.domains.identity.invitation_service import accept_invitation, create_invitation
from app.domains.identity.models import MembershipRole
from app.domains.knowledge.models import Document, DocumentStatus
from tests.factories import PASSWORD, make_membership, make_organization, make_user


def _workspace(db: Session, slug: str) -> tuple[object, object]:
    organization = make_organization(db, f"Stage 3.2 {slug}", slug)
    user = make_user(db, f"{slug}@example.com")
    make_membership(db, user, organization, MembershipRole.admin)
    return organization, user


def _limit_plan(db: Session, organization_id: object, **limits: int) -> None:
    subscription = get_subscription(db, organization_id)  # type: ignore[arg-type]
    plan = db.scalar(
        select(SubscriptionPlan).where(SubscriptionPlan.code == subscription.plan_code)
    )
    assert plan is not None
    plan.entitlements = {**PLAN_DEFINITIONS[subscription.plan_code], **limits}
    db.commit()


def test_logical_request_ledger_is_idempotent_and_ignores_provider_traces(db: Session) -> None:
    organization, _user = _workspace(db, "ledger")
    first = meter_assistant_request(db, organization.id, logical_operation_id="assistant-1")  # type: ignore[attr-defined]
    duplicate = meter_assistant_request(db, organization.id, logical_operation_id="assistant-1")  # type: ignore[attr-defined]

    assert first.id == duplicate.id
    assert usage(db, organization.id)["ai_requests"] == 1  # type: ignore[attr-defined]
    db.add(
        UsageLedgerEntry(
            organization_id=organization.id,  # type: ignore[attr-defined]
            resource_type="ai_requests",
            quantity=1,
            event_key="provider-trace-only",
            period_start=first.period_start,
            period_end=first.period_end,
            state="released",
            source="provider.retry",
        )
    )
    db.commit()
    assert usage(db, organization.id)["ai_requests"] == 1  # type: ignore[attr-defined]


def test_released_reservation_does_not_consume_and_cannot_be_replayed(db: Session) -> None:
    organization, _user = _workspace(db, "release")
    entry = reserve_usage(
        db,
        organization.id,  # type: ignore[attr-defined]
        "ai_requests",
        event_key="assistant-release-1",
        source="test",
    )
    settle_usage(db, entry, completed=False)
    db.commit()
    assert usage(db, organization.id)["ai_requests"] == 0  # type: ignore[attr-defined]
    with pytest.raises(AppError, match="released"):
        reserve_usage(
            db,
            organization.id,  # type: ignore[attr-defined]
            "ai_requests",
            event_key="assistant-release-1",
            source="test-retry",
        )


def test_final_available_request_is_enforced_after_idempotent_retry(db: Session) -> None:
    organization, _user = _workspace(db, "quota")
    _limit_plan(db, organization.id, ai_requests=1)  # type: ignore[attr-defined]
    meter_assistant_request(db, organization.id, logical_operation_id="assistant-final")  # type: ignore[attr-defined]
    meter_assistant_request(db, organization.id, logical_operation_id="assistant-final")  # type: ignore[attr-defined]
    with pytest.raises(AppError) as denied:
        meter_assistant_request(db, organization.id, logical_operation_id="assistant-over")  # type: ignore[attr-defined]
    assert denied.value.code == "entitlement_limit_reached"


def test_feature_matrix_keeps_core_features_and_restrictions_separate() -> None:
    matrix = feature_matrix("business")
    assert matrix["crm"] is True
    assert matrix["assistant"] is True
    assert matrix["automation_studio"] is True
    assert matrix["public_inference"] is False
    assert matrix["live_external_operations"] is False


def test_active_workflow_usage_unifies_legacy_and_studio_definitions(db: Session) -> None:
    organization, user = _workspace(db, "workflows")
    _limit_plan(db, organization.id, active_workflows=2)  # type: ignore[attr-defined]
    db.add(
        WorkflowDefinition(
            organization_id=organization.id,  # type: ignore[attr-defined]
            slug="legacy-active",
            name="Legacy active",
            active=True,
            definition={},
            created_by=user.id,  # type: ignore[attr-defined]
        )
    )
    db.add(
        AutomationStudioWorkflow(
            organization_id=organization.id,  # type: ignore[attr-defined]
            slug="studio-active",
            name="Studio active",
            status="active",
            created_by=user.id,  # type: ignore[attr-defined]
        )
    )
    db.commit()
    assert usage(db, organization.id)["active_workflows"] == 2  # type: ignore[attr-defined]
    with pytest.raises(AppError) as denied:
        enforce_workflow_definition_limit(db, organization.id)  # type: ignore[arg-type]
    assert denied.value.code == "entitlement_limit_reached"


def test_storage_policy_excludes_archived_and_failed_documents(db: Session) -> None:
    organization, user = _workspace(db, "storage")
    now = datetime.now(UTC)
    db.add_all(
        [
            Document(
                organization_id=organization.id,  # type: ignore[attr-defined]
                uploaded_by=user.id,  # type: ignore[attr-defined]
                title="Ready",
                filename="ready.txt",
                media_type="text/plain",
                byte_size=10,
                storage_path="",
                status=DocumentStatus.ready,
            ),
            Document(
                organization_id=organization.id,  # type: ignore[attr-defined]
                uploaded_by=user.id,  # type: ignore[attr-defined]
                title="Archived",
                filename="archived.txt",
                media_type="text/plain",
                byte_size=20,
                storage_path="",
                status=DocumentStatus.ready,
                archived_at=now,
            ),
            Document(
                organization_id=organization.id,  # type: ignore[attr-defined]
                uploaded_by=user.id,  # type: ignore[attr-defined]
                title="Failed",
                filename="failed.txt",
                media_type="text/plain",
                byte_size=30,
                storage_path="",
                status=DocumentStatus.failed,
            ),
        ]
    )
    db.commit()
    assert usage(db, organization.id)["knowledge_storage_bytes"] == 10  # type: ignore[attr-defined]


def test_seat_is_consumed_on_acceptance_not_invitation_creation(db: Session) -> None:
    organization, admin = _workspace(db, "seats")
    _limit_plan(db, organization.id, seats=2)  # type: ignore[attr-defined]
    invitation, token = create_invitation(
        db,
        organization.id,  # type: ignore[attr-defined]
        admin.id,  # type: ignore[attr-defined]
        "first-seat@example.com",
    )
    assert invitation.accepted_at is None
    accepted, _ = accept_invitation(db, token, full_name="First Seat", password=PASSWORD)
    assert accepted.email == "first-seat@example.com"
    second, second_token = create_invitation(
        db,
        organization.id,  # type: ignore[attr-defined]
        admin.id,  # type: ignore[attr-defined]
        "second-seat@example.com",
    )
    assert second.accepted_at is None
    with pytest.raises(AppError) as denied:
        accept_invitation(db, second_token, full_name="Second Seat", password=PASSWORD)
    assert denied.value.code == "entitlement_limit_reached"


def test_sandbox_downgrade_and_cancellation_are_non_destructive(
    client, db: Session, monkeypatch
) -> None:
    from app.core.config import get_settings
    from tests.helpers import login
    from tests.test_crm import _csrf

    monkeypatch.setattr(get_settings(), "billing_provider", "sandbox")
    organization, admin = _workspace(db, "lifecycle")
    session = login(client, admin.email, PASSWORD)
    headers = _csrf(session)
    path = f"/api/v1/organizations/{organization.id}/billing"
    upgraded = client.post(f"{path}/checkout", json={"plan_code": "business"}, headers=headers)
    assert upgraded.status_code == 200, upgraded.text
    assert client.get(path).json()["subscription"]["entitled_plan_code"] == "business"
    downgraded = client.post(f"{path}/checkout", json={"plan_code": "free"}, headers=headers)
    assert downgraded.status_code == 200, downgraded.text
    body = client.get(path).json()
    assert body["subscription"]["entitled_plan_code"] == "business"
    assert body["subscription"]["scheduled_plan_code"] == "free"
    canceled = client.post(f"{path}/cancel", headers=headers)
    assert canceled.status_code == 200, canceled.text
    resumed = client.post(f"{path}/resume", headers=headers)
    assert resumed.status_code == 200, resumed.text
    final = client.get(path).json()
    assert final["subscription"]["cancels_at_period_end"] is False
    assert final["subscription"]["entitled_plan_code"] == "business"
