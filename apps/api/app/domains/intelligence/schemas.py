import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domains.intelligence.models import (
    DetectionRunStatus,
    InsightCategory,
    InsightEventType,
    InsightSeverity,
    InsightState,
)


class InsightOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    detector_id: str
    category: InsightCategory
    severity: InsightSeverity
    title: str
    description: str
    evidence: list[dict[str, Any]]
    affected_entities: list[dict[str, Any]]
    metrics: dict[str, Any]
    currency: str | None
    detector_version: str
    first_detected_at: datetime
    last_observed_at: datetime
    lifecycle_state: InsightState
    deduplication_key: str
    suggested_investigation: str
    proposal_type: str | None
    acknowledged_by: uuid.UUID | None
    acknowledged_at: datetime | None
    dismissed_by: uuid.UUID | None
    dismissed_at: datetime | None
    resolution_reason: str | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class InsightPage(BaseModel):
    page: int
    page_size: int
    total: int
    items: list[InsightOut]


class InsightEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: InsightEventType
    actor_user_id: uuid.UUID | None
    detail: dict[str, Any]
    created_at: datetime


class InsightDetail(InsightOut):
    lifecycle_events: list[InsightEventOut]


class InsightConfigIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    follow_up_inactivity_days: int | None = Field(default=None, ge=0, le=365)
    stalled_opportunity_days: int | None = Field(default=None, ge=1, le=730)
    inquiry_response_hours: int | None = Field(default=None, ge=1, le=720)
    approval_wait_hours: int | None = Field(default=None, ge=1, le=720)
    pipeline_concentration_threshold: float | None = Field(default=None, ge=0.1, le=1)
    minimum_severity: InsightSeverity | None = None


class InsightConfigOut(BaseModel):
    settings: dict[str, Any]
    detector_ids: list[str]


class InvestigationOut(BaseModel):
    insight_id: uuid.UUID
    question: str
    current_state: dict[str, Any]
    evidence: list[dict[str, Any]]


class ProposalOut(BaseModel):
    insight_id: uuid.UUID
    supported: bool
    kind: str | None = None
    title: str | None = None
    summary: str
    payload: dict[str, Any] = Field(default_factory=dict)


class DetectionRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    status: DetectionRunStatus
    trigger: str
    evaluated_records: int
    created_insights: int
    updated_insights: int
    resolved_insights: int
    error_message: str | None
    started_at: datetime
    finished_at: datetime | None
