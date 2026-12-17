import enum
import uuid
from datetime import date, datetime

from pydantic import BaseModel


class ExecutionSource(enum.StrEnum):
    agent_run = "agent_run"
    action_request = "action_request"
    studio_run = "studio_run"
    workflow_run = "workflow_run"


class ExecutionState(enum.StrEnum):
    """Shared vocabulary. Each source's own status is kept in ``source_state``."""

    queued = "queued"
    running = "running"
    awaiting_approval = "awaiting_approval"
    # Approved, but the operation has not been executed yet.
    awaiting_execution = "awaiting_execution"
    retry_scheduled = "retry_scheduled"
    succeeded = "succeeded"
    failed = "failed"
    # The outcome is unknown; neither success nor failure.
    needs_attention = "needs_attention"
    rejected = "rejected"
    expired = "expired"
    cancelled = "cancelled"
    # Handed to an external workflow engine; completion is not confirmed.
    delegated = "delegated"
    not_configured = "not_configured"


class RecordRef(BaseModel):
    type: str
    id: uuid.UUID


class ExecutionOut(BaseModel):
    source: ExecutionSource
    id: uuid.UUID
    title: str
    trigger: str
    state: ExecutionState
    source_state: str
    started_at: datetime
    finished_at: datetime | None
    duration_seconds: float | None
    current_step: str | None
    steps_done: int | None
    steps_total: int | None
    attempts: int
    approval_ids: list[uuid.UUID]
    failure_code: str | None
    failure_message: str | None
    records: list[RecordRef]
    recovery: list[str]
    workflow_id: uuid.UUID | None
    version: int | None


class SourceOutcomes(BaseModel):
    source: ExecutionSource
    total: int
    succeeded: int
    failed: int
    needs_attention: int
    waiting: int


class DayOutcomes(BaseModel):
    day: date
    succeeded: int = 0
    failed: int = 0
    needs_attention: int = 0
    other: int = 0


class ExecutionDurations(BaseModel):
    """Elapsed time of succeeded and failed runs, including any wait for approval."""

    sample: int
    median_seconds: float | None
    average_seconds: float | None


class ExecutionSummary(BaseModel):
    studio_included: bool
    total: int
    by_state: dict[str, int]
    by_source: list[SourceOutcomes]
    # succeeded / (succeeded + failed); None when no run has either outcome.
    success_rate: float | None
    completed_sample: int
    durations: ExecutionDurations
    trend: list[DayOutcomes]


class ExecutionPage(BaseModel):
    items: list[ExecutionOut]
    total: int
    page: int
    page_size: int
    # Counts for the same source, workflow and time filters, before the state filter.
    state_counts: dict[str, int]
