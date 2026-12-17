import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.approvals.models import ActionType, ApprovalStatus


class DecisionIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    run_id: uuid.UUID | None
    automation_run_id: uuid.UUID | None = None
    requested_by: uuid.UUID
    action_type: ActionType
    position: int
    payload: dict[str, Any]
    payload_hash: str
    status: ApprovalStatus
    expires_at: datetime
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    executed_at: datetime | None
    execution_result: dict[str, Any] | None
    execution_error: str | None
    created_at: datetime
    updated_at: datetime


class ApprovalPage(BaseModel):
    page: int
    page_size: int
    total: int
    items: list[ApprovalOut]


class ContextRecord(BaseModel):
    """A record an approval refers to, as it exists now. ``state`` says whether it still can be
    opened: ``archived`` and ``unavailable`` records are reported, never silently dropped."""

    role: str
    type: str
    id: uuid.UUID
    label: str
    detail: str | None = None
    state: Literal["available", "archived", "unavailable"]
    status: str | None = None


class ProposalField(BaseModel):
    key: str
    label: str
    value: str
    kind: Literal["text", "longtext", "datetime", "status"] = "text"


class FieldChange(BaseModel):
    """A proposed value beside the value the record holds now. ATLAS keeps no proposal-time
    snapshot of the record, so ``current`` is always labelled as current."""

    field: str
    label: str
    proposed: str
    current: str | None = None
    changed: bool | None = None


class Drift(BaseModel):
    field: str
    label: str
    at_proposal: str
    current: str | None
    changed: bool


class Blocker(BaseModel):
    code: str
    message: str


class Consequence(BaseModel):
    kind: Literal["internal_write", "external_message", "external_booking"]
    irreversible: bool
    summary: str


class ApprovalOrigin(BaseModel):
    kind: Literal["studio", "assistant", "inbox", "calendar", "agent"]
    label: str
    detail: str | None = None


class ExecutionInfo(BaseModel):
    kind: Literal["internal", "external"]
    attempts: int | None = None
    intent_status: str | None = None
    error_code: str | None = None
    error_reason: str | None = None
    executed_at: datetime | None = None
    result_records: list[ContextRecord] = []
    recovery_available: bool = False
    guidance: str | None = None


class ApprovalContext(BaseModel):
    operation: str
    operation_key: str
    effective_status: str
    state_label: str
    expired: bool
    consequence: Consequence
    origin: ApprovalOrigin
    requested_by_name: str | None = None
    decided_by_name: str | None = None
    records: list[ContextRecord]
    fields: list[ProposalField]
    changes: list[FieldChange]
    drift: list[Drift]
    blockers: list[Blocker]
    execution: ExecutionInfo
    can_decide: bool
    can_execute: bool
    justification: str | None = None
    snapshot_note: str


class ApprovalDetail(ApprovalOut):
    context: ApprovalContext


class ApprovalFacets(BaseModel):
    status: dict[str, int]
    origin: dict[str, int]
    operation: dict[str, int]


class ApprovalListPage(BaseModel):
    page: int
    page_size: int
    total: int
    items: list[ApprovalDetail]
    facets: ApprovalFacets
