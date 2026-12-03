import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class PlatformActionRequest(BaseModel):
    reason: str = Field(min_length=8, max_length=500)


class PlatformMeOut(BaseModel):
    operator: bool
    user_id: uuid.UUID
    email: str


class PlatformOverviewOut(BaseModel):
    registered_accounts: int
    verified_accounts: int
    organization_count: int
    active_organizations: int
    suspended_organizations: int
    membership_count: int
    subscription_distribution: dict[str, int]
    entitled_plan_distribution: dict[str, int]
    active_workflow_definitions: int
    recent_workflow_runs: int
    failed_workflow_runs: int
    pending_approvals: int
    metered_ai_requests: int
    sandbox_recurring_value_note: str


class PlatformOrganizationRow(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    created_at: datetime
    lifecycle_status: str
    plan_code: str
    entitled_plan_code: str
    seats: int
    usage: dict[str, int]
    last_admin_activity_at: datetime | None


class PlatformOrganizationPage(BaseModel):
    items: list[PlatformOrganizationRow]
    total: int
    limit: int
    offset: int


class PlatformOrganizationDetail(PlatformOrganizationRow):
    suspension_reason: str | None
    suspended_at: datetime | None
    subscription: dict[str, Any]
    restrictions: list[str]
    diagnostics: list[str]


class PlatformHealthComponent(BaseModel):
    name: str
    state: Literal["healthy", "degraded", "unavailable", "disabled", "unknown"]
    detail: str


class PlatformHealthOut(BaseModel):
    components: list[PlatformHealthComponent]


class PlatformEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    organization_id: uuid.UUID | None
    reason: str
    before_state: dict[str, Any]
    after_state: dict[str, Any]
    outcome: str
    created_at: datetime
