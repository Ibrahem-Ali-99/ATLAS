from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.errors import AppError
from app.domains.automation.models import AutomationStudioWorkflow, WorkflowDefinition
from app.domains.billing.service import (
    PLAN_DEFINITIONS,
    enforce_limit,
    enforce_workflow_definition_limit,
    get_subscription,
    meter_assistant_request,
    usage,
)
from app.domains.identity.invitation_service import accept_invitation, create_invitation
from app.domains.identity.models import Membership, MembershipRole
from app.domains.knowledge.models import Document, DocumentStatus
from tests.factories import PASSWORD, make_membership, make_organization, make_user


def _limit_plan(organization_id: object, **limits: int) -> None:
    session = SessionLocal()
    try:
        from app.domains.billing.models import SubscriptionPlan
        from app.domains.billing.service import ensure_plans

        ensure_plans(session)
        subscription = get_subscription(session, organization_id)  # type: ignore[arg-type]
        plan = session.scalar(
            select(SubscriptionPlan).where(SubscriptionPlan.code == subscription.plan_code)
        )
        assert plan is not None
        plan.entitlements = {**PLAN_DEFINITIONS[subscription.plan_code], **limits}
        session.commit()
    finally:
        session.close()


def _parallel(first, second, timeout: float = 15.0):
    barrier = Barrier(2, timeout=timeout)
    outcomes: list[object] = [None, None]

    def run(index: int, work) -> None:
        barrier.wait(timeout)
        try:
            outcomes[index] = work()
        except Exception as exc:  # noqa: BLE001
            outcomes[index] = exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(run, 0, first)
        two = pool.submit(run, 1, second)
        one.result(timeout=timeout)
        two.result(timeout=timeout)
    return outcomes


def test_concurrent_distinct_requests_cannot_exceed_final_allowance(db: Session) -> None:
    organization = make_organization(db, "Concurrent AI", "concurrent-ai")
    user = make_user(db, "concurrent-ai@example.com")
    make_membership(db, user, organization, MembershipRole.admin)
    _limit_plan(organization.id, ai_requests=1)

    def consume(operation_id: str):
        session = SessionLocal()
        try:
            return meter_assistant_request(
                session, organization.id, logical_operation_id=operation_id
            )
        finally:
            session.close()

    outcomes = _parallel(lambda: consume("ai-a"), lambda: consume("ai-b"))
    errors = [item for item in outcomes if isinstance(item, AppError)]
    successes = [item for item in outcomes if not isinstance(item, Exception)]
    assert len(successes) == 1
    assert len(errors) == 1
    assert errors[0].code == "entitlement_limit_reached"
    check = SessionLocal()
    try:
        assert usage(check, organization.id)["ai_requests"] == 1
    finally:
        check.close()


def test_concurrent_duplicate_operation_identity_consumes_once(db: Session) -> None:
    organization = make_organization(db, "Concurrent Dup", "concurrent-dup")
    user = make_user(db, "concurrent-dup@example.com")
    make_membership(db, user, organization, MembershipRole.admin)
    _limit_plan(organization.id, ai_requests=5)

    def consume():
        session = SessionLocal()
        try:
            return meter_assistant_request(
                session, organization.id, logical_operation_id="same-logical-request"
            )
        finally:
            session.close()

    outcomes = _parallel(consume, consume)
    assert not any(isinstance(item, Exception) for item in outcomes)
    ids = {item.id for item in outcomes}
    assert len(ids) == 1
    check = SessionLocal()
    try:
        assert usage(check, organization.id)["ai_requests"] == 1
    finally:
        check.close()


def test_concurrent_invitation_acceptance_respects_seat_limit(db: Session) -> None:
    organization = make_organization(db, "Concurrent Seats", "concurrent-seats")
    admin = make_user(db, "concurrent-seats-admin@example.com")
    make_membership(db, admin, organization, MembershipRole.admin)
    _limit_plan(organization.id, seats=2)
    first, first_token = create_invitation(db, organization.id, admin.id, "seat-one@example.com")
    second, second_token = create_invitation(db, organization.id, admin.id, "seat-two@example.com")
    assert first.id != second.id

    def accept(token: str, name: str):
        session = SessionLocal()
        try:
            return accept_invitation(session, token, full_name=name, password=PASSWORD)
        finally:
            session.close()

    outcomes = _parallel(
        lambda: accept(first_token, "Seat One"),
        lambda: accept(second_token, "Seat Two"),
    )
    errors = [item for item in outcomes if isinstance(item, AppError)]
    successes = [item for item in outcomes if not isinstance(item, Exception)]
    assert len(successes) == 1
    assert len(errors) == 1
    assert errors[0].code == "entitlement_limit_reached"
    check = SessionLocal()
    try:
        seats = check.scalar(
            select(func.count(Membership.id)).where(Membership.organization_id == organization.id)
        )
        assert seats == 2
    finally:
        check.close()


def test_concurrent_workflow_activation_shares_quota(db: Session) -> None:
    organization = make_organization(db, "Concurrent Flows", "concurrent-flows")
    user = make_user(db, "concurrent-flows@example.com")
    make_membership(db, user, organization, MembershipRole.admin)
    _limit_plan(organization.id, active_workflows=1)
    legacy = WorkflowDefinition(
        organization_id=organization.id,
        slug="legacy-pending",
        name="Legacy pending",
        active=False,
        definition={},
        created_by=user.id,
    )
    studio = AutomationStudioWorkflow(
        organization_id=organization.id,
        slug="studio-pending",
        name="Studio pending",
        status="draft",
        created_by=user.id,
    )
    db.add_all([legacy, studio])
    db.commit()
    db.refresh(legacy)
    db.refresh(studio)

    def activate_legacy():
        session = SessionLocal()
        try:
            row = session.get(WorkflowDefinition, legacy.id)
            assert row is not None
            enforce_workflow_definition_limit(session, organization.id)
            row.active = True
            session.commit()
            return "legacy"
        finally:
            session.close()

    def activate_studio():
        session = SessionLocal()
        try:
            row = session.get(AutomationStudioWorkflow, studio.id)
            assert row is not None
            enforce_workflow_definition_limit(session, organization.id)
            row.status = "active"
            session.commit()
            return "studio"
        finally:
            session.close()

    outcomes = _parallel(activate_legacy, activate_studio)
    errors = [item for item in outcomes if isinstance(item, AppError)]
    successes = [item for item in outcomes if not isinstance(item, Exception)]
    assert len(successes) == 1
    assert len(errors) == 1
    check = SessionLocal()
    try:
        assert usage(check, organization.id)["active_workflows"] == 1
    finally:
        check.close()


def test_concurrent_storage_allocation_cannot_exceed_limit(db: Session) -> None:
    organization = make_organization(db, "Concurrent Storage", "concurrent-storage")
    user = make_user(db, "concurrent-storage@example.com")
    make_membership(db, user, organization, MembershipRole.admin)
    _limit_plan(organization.id, knowledge_storage_bytes=50)

    def allocate(title: str):
        session = SessionLocal()
        try:
            enforce_limit(session, organization.id, "knowledge_storage_bytes", 40)
            session.add(
                Document(
                    organization_id=organization.id,
                    uploaded_by=user.id,
                    title=title,
                    filename=f"{title}.txt",
                    media_type="text/plain",
                    byte_size=40,
                    storage_path="",
                    status=DocumentStatus.ready,
                )
            )
            session.commit()
            return title
        finally:
            session.close()

    outcomes = _parallel(lambda: allocate("one"), lambda: allocate("two"))
    errors = [item for item in outcomes if isinstance(item, AppError)]
    successes = [item for item in outcomes if not isinstance(item, Exception)]
    assert len(successes) == 1
    assert len(errors) == 1
    check = SessionLocal()
    try:
        assert usage(check, organization.id)["knowledge_storage_bytes"] == 40
    finally:
        check.close()


def test_subscription_change_and_metering_remain_within_effective_limit(db: Session) -> None:
    from app.domains.billing.service import change_subscription

    organization = make_organization(db, "Concurrent Transition", "concurrent-transition")
    user = make_user(db, "concurrent-transition@example.com")
    make_membership(db, user, organization, MembershipRole.admin)
    _limit_plan(organization.id, ai_requests=1)

    def meter():
        session = SessionLocal()
        try:
            return meter_assistant_request(
                session, organization.id, logical_operation_id="during-change"
            )
        finally:
            session.close()

    def upgrade():
        session = SessionLocal()
        try:
            return change_subscription(session, organization.id, user.id, "business", "monthly")
        finally:
            session.close()

    outcomes = _parallel(meter, upgrade)
    assert not any(
        isinstance(item, Exception) and not isinstance(item, AppError) for item in outcomes
    )
    check = SessionLocal()
    try:
        subscription = get_subscription(check, organization.id)
        consumed = usage(check, organization.id)["ai_requests"]
        from app.domains.billing.service import entitlement_plan_code, plan_for

        entitled = plan_for(check, entitlement_plan_code(subscription))
        assert consumed <= int(entitled.entitlements["ai_requests"])
        assert subscription.plan_code in {"free", "business"}
    finally:
        check.close()
