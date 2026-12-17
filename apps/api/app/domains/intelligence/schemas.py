import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field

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

    @computed_field  # type: ignore[prop-decorator]
    @property
    def affected_record_count(self) -> int:
        """Business records the finding refers to. Owners are people, not affected records."""

        return sum(
            1 for item in self.affected_entities if item.get("id") and item.get("type") != "owner"
        )


class InsightLastRun(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    coverage: list[dict[str, Any]] = Field(default_factory=list)


class InsightPage(BaseModel):
    page: int
    page_size: int
    total: int
    items: list[InsightOut]
    facets: dict[str, dict[str, int]] = Field(default_factory=dict)
    last_run: InsightLastRun | None = None


class InsightEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: InsightEventType
    actor_user_id: uuid.UUID | None
    detail: dict[str, Any]
    created_at: datetime


class InsightDetail(InsightOut):
    lifecycle_events: list[InsightEventOut]
    rule: dict[str, Any] | None = None
    severity_basis: dict[str, Any] | None = None
    entities: list[dict[str, Any]] = Field(default_factory=list)
    recurrence_count: int = 0


class InsightConfigIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    follow_up_inactivity_days: int | None = Field(default=None, ge=0, le=365)
    stalled_opportunity_days: int | None = Field(default=None, ge=1, le=365)
    inquiry_response_hours: int | None = Field(default=None, ge=1, le=720)
    approval_wait_hours: int | None = Field(default=None, ge=1, le=720)
    pipeline_concentration_threshold: float | None = Field(default=None, ge=0.1, le=1)
    minimum_severity: InsightSeverity | None = None


class InsightConfigOut(BaseModel):
    settings: dict[str, Any]
    detector_ids: list[str]
    fields: list[dict[str, Any]] = Field(default_factory=list)
    detectors: list[dict[str, Any]] = Field(default_factory=list)
    editable: bool = False
    required_role: str = "admin"
    effect: str = ""


class DetectorCoverageOut(BaseModel):
    record_limit: int
    partial: bool
    last_run_at: datetime | None
    last_run_trigger: str | None
    detectors: list[dict[str, Any]]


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
    coverage: list[dict[str, Any]] = Field(default_factory=list)
