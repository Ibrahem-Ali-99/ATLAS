import uuid
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.errors import AppError
from app.domains.assistant import service as assistant_service
from app.domains.audit.models import AuditEvent
from app.domains.audit.service import record_event
from app.domains.automation.models import (
    AutomationStudioRun,
    StudioRunStatus,
    WorkflowKind,
    WorkflowRun,
    WorkflowStatus,
)
from app.domains.billing.service import meter_assistant_request
from app.domains.crm.models import Company, Contact, Inquiry, Lead
from app.domains.identity.dependencies import Admin, CsrfAdmin, CsrfMember, DbSession, Member
from app.domains.knowledge.models import Document, DocumentStatus
from app.domains.onboarding.models import AgentConfiguration, OrganizationSetup
from app.domains.provenance.origin import Origin
from app.integrations.language import get_chat_client, get_embedding_client

router = APIRouter(prefix="/organizations/{organization_id}", tags=["onboarding"])
_ALLOWED_GOALS = {
    "customers_sales",
    "customer_support",
    "repetitive_operations",
    "business_knowledge",
    "operational_issues",
    "business_performance",
}


class AgentBody(BaseModel):
    assistant_name: str = Field(min_length=1, max_length=120)
    purpose: str = Field(min_length=1, max_length=500)
    tone: str = Field(min_length=1, max_length=80)
    response_language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    business_instructions: str = Field(default="", max_length=4000)


class SetupBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    business_description: str | None = Field(default=None, max_length=1000)
    industry: str | None = Field(default=None, max_length=120)
    timezone: str = Field(default="UTC", max_length=80)
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    team_size_range: Literal["1-5", "6-20", "21-50", "51-200", "201+"] | None = None
    locale: str | None = Field(default=None, pattern=r"^[a-z]{2}(?:-[A-Z]{2})?$")
    default_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    goals: list[str] | None = Field(default=None, max_length=6)
    # None leaves the existing completion flag unchanged. False would previously
    # un-complete a finished workspace on every Settings preference save.
    completed: bool | None = None
    agent: AgentBody | None = None


class AssistantTestBody(BaseModel):
    question: str = Field(min_length=2, max_length=500)


@router.get("/onboarding/progress")
def onboarding_progress(member: Member, db: DbSession) -> dict[str, bool]:
    organization_id = member.organization.id
    active_crm = {
        name: select(model.id).where(
            model.organization_id == organization_id,
            model.origin.in_((Origin.operational, Origin.demo)),
            model.archived_at.is_(None),
        )
        for name, model in (
            ("company", Company),
            ("contact", Contact),
            ("lead", Lead),
            ("inquiry", Inquiry),
        )
    }
    checks = {
        "profile": select(OrganizationSetup.organization_id).where(
            OrganizationSetup.organization_id == organization_id,
            OrganizationSetup.completed.is_(True),
        ),
        **active_crm,
        "knowledge": select(Document.id).where(
            Document.organization_id == organization_id,
            Document.origin.in_((Origin.operational, Origin.demo)),
            Document.status == DocumentStatus.ready,
        ),
        "assistant": select(AuditEvent.id).where(
            AuditEvent.organization_id == organization_id,
            AuditEvent.action == "onboarding.assistant_grounded",
        ),
        # Either a stored follow-up workflow or a Studio run has completed.
        "workflow": select(WorkflowRun.id)
        .where(
            WorkflowRun.organization_id == organization_id,
            WorkflowRun.origin == Origin.operational,
            WorkflowRun.kind == WorkflowKind.follow_up,
            WorkflowRun.status == WorkflowStatus.completed,
            WorkflowRun.payload["workflow_definition_id"].astext.is_not(None),
            WorkflowRun.payload["outcome"].astext.is_distinct_from("skipped"),
        )
        .union(
            select(AutomationStudioRun.id).where(
                AutomationStudioRun.organization_id == organization_id,
                AutomationStudioRun.state == StudioRunStatus.succeeded,
            )
        ),
    }
    result = db.execute(select(*(query.exists().label(name) for name, query in checks.items())))
    return dict(result.mappings().one())


def _setup(db: DbSession, organization_id: uuid.UUID) -> OrganizationSetup:
    db.execute(
        insert(OrganizationSetup)
        .values(organization_id=organization_id)
        .on_conflict_do_nothing(index_elements=[OrganizationSetup.organization_id])
    )
    return db.scalars(
        select(OrganizationSetup)
        .where(OrganizationSetup.organization_id == organization_id)
        .with_for_update()
    ).one()


def _agent(db: DbSession, organization_id: uuid.UUID) -> AgentConfiguration:
    db.execute(
        insert(AgentConfiguration)
        .values(organization_id=organization_id)
        .on_conflict_do_nothing(index_elements=[AgentConfiguration.organization_id])
    )
    return db.scalars(
        select(AgentConfiguration)
        .where(AgentConfiguration.organization_id == organization_id)
        .with_for_update()
    ).one()


@router.get("/onboarding")
def get_onboarding(admin: Admin, db: DbSession) -> dict[str, object]:
    setup = db.scalar(
        select(OrganizationSetup).where(OrganizationSetup.organization_id == admin.organization.id)
    )
    agent = db.scalar(
        select(AgentConfiguration).where(
            AgentConfiguration.organization_id == admin.organization.id
        )
    )
    return {
        "organization": {"id": admin.organization.id, "name": admin.organization.name},
        "setup": {
            "business_description": setup.business_description if setup else None,
            "industry": setup.industry if setup else None,
            "timezone": setup.timezone if setup else "UTC",
            "language": setup.language if setup else "en",
            "team_size_range": setup.team_size_range if setup else None,
            "locale": setup.locale if setup else "en-US",
            "default_currency": setup.default_currency if setup else "USD",
            "goals": setup.goals if setup else [],
            "completed": setup.completed if setup else False,
        },
        "agent": {
            "assistant_name": agent.assistant_name if agent else "ATLAS Assistant",
            "purpose": agent.purpose
            if agent
            else "Help the team understand and act on customer information.",
            "tone": agent.tone if agent else "professional",
            "response_language": agent.response_language if agent else "en",
            "business_instructions": agent.business_instructions if agent else "",
        },
    }


@router.patch("/onboarding")
def update_onboarding(body: SetupBody, admin: CsrfAdmin, db: DbSession) -> dict[str, object]:
    try:
        ZoneInfo(body.timezone)
    except ZoneInfoNotFoundError as exc:
        raise AppError(422, "invalid_timezone", "Choose a valid IANA timezone") from exc
    name = body.name.strip()
    if not name:
        raise AppError(422, "invalid_organization_name", "Enter an organization name")
    if body.goals is not None and (
        not body.goals or any(goal not in _ALLOWED_GOALS for goal in body.goals)
    ):
        raise AppError(422, "invalid_business_goals", "Choose one or more supported business goals")
    setup = _setup(db, admin.organization.id)
    admin.organization.name = name
    setup.business_description, setup.industry = body.business_description, body.industry
    setup.timezone, setup.language = body.timezone, body.language
    if body.team_size_range is not None:
        setup.team_size_range = body.team_size_range
    if body.locale is not None:
        setup.locale = body.locale
    if body.default_currency is not None:
        setup.default_currency = body.default_currency
    if body.goals is not None:
        setup.goals = body.goals
    if body.completed:
        is_self_service_setup = bool(setup.industry or setup.team_size_range or setup.goals)
        if is_self_service_setup and (
            body.industry is None or body.team_size_range is None or body.goals is None
        ):
            raise AppError(
                422,
                "onboarding_prerequisites_required",
                "Complete the company profile and choose at least one business goal",
            )
        if not is_self_service_setup and (
            not setup.industry or not setup.team_size_range or not setup.goals
        ):
            # Keep legacy seeded workspaces resumable while requiring all new self-service
            # fields for accounts created through the provisioning flow.
            setup.completed = True
        elif not setup.industry or not setup.team_size_range or not setup.goals:
            raise AppError(
                422,
                "onboarding_prerequisites_required",
                "Complete the company profile and choose at least one business goal",
            )
        setup.completed = True
    elif body.completed is False:
        setup.completed = False
    record_event(
        db,
        admin.organization.id,
        "onboarding_updated",
        {"completed": body.completed},
        actor_id=admin.user.id,
    )
    if body.agent:
        _record_agent_configuration(body.agent, admin, db)
    db.commit()
    return get_onboarding(admin, db)


@router.patch("/agent-configuration")
def update_agent(body: AgentBody, admin: CsrfAdmin, db: DbSession) -> dict[str, object]:
    agent = _record_agent_configuration(body, admin, db)
    db.commit()
    return {
        "assistant_name": agent.assistant_name,
        "purpose": agent.purpose,
        "tone": agent.tone,
        "response_language": agent.response_language,
        "business_instructions": agent.business_instructions,
    }


def _record_agent_configuration(
    body: AgentBody, admin: CsrfAdmin, db: DbSession
) -> AgentConfiguration:
    agent = _agent(db, admin.organization.id)
    for key, value in body.model_dump().items():
        setattr(agent, key, value)
    record_event(
        db,
        admin.organization.id,
        "agent_configuration_updated",
        {"fields": list(body.model_fields)},
        actor_id=admin.user.id,
    )
    return agent


@router.post("/onboarding/assistant-test")
def assistant_test(body: AssistantTestBody, member: CsrfMember, db: DbSession) -> dict[str, object]:
    from app.domains.demo.service import enforce_demo_assistant

    enforce_demo_assistant(db, member.organization)
    meter_assistant_request(db, member.organization.id)
    chat = get_chat_client(db, member.organization.id)
    embedder = get_embedding_client(db, member.organization.id)
    conversation = assistant_service.create_conversation(
        db, member.organization.id, member.user.id, "Onboarding assistant test"
    )
    turn = assistant_service.prepare_turn(
        db, member.organization.id, member.user.id, conversation.id, body.question, embedder, chat
    )
    if not turn.needs_model:
        return {"message": turn.refusal or "No response available.", "sources": []}
    reply = assistant_service.complete_turn(db, turn, chat)
    if reply.message.sources:
        record_event(
            db,
            member.organization.id,
            "onboarding.assistant_grounded",
            {"conversation_id": str(conversation.id)},
            actor_id=member.user.id,
        )
        db.commit()
    return {
        "message": reply.message.content,
        "sources": [source.model_dump(mode="json") for source in reply.message.sources],
    }
