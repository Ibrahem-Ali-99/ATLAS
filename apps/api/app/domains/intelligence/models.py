import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class InsightCategory(enum.StrEnum):
    sales = "sales"
    customer = "customer"
    operations = "operations"


class InsightSeverity(enum.StrEnum):
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class InsightState(enum.StrEnum):
    active = "active"
    acknowledged = "acknowledged"
    dismissed = "dismissed"
    resolved = "resolved"


class InsightEventType(enum.StrEnum):
    detected = "detected"
    refreshed = "refreshed"
    acknowledged = "acknowledged"
    dismissed = "dismissed"
    resolved = "resolved"
    recurred = "recurred"
    proposal_prepared = "proposal_prepared"
    investigation_started = "investigation_started"


class DetectionRunStatus(enum.StrEnum):
    running = "running"
    completed = "completed"
    failed = "failed"


class Insight(Base):
    __tablename__ = "intelligence_insights"
    __table_args__ = (
        Index("ix_intelligence_insights_org_state", "organization_id", "lifecycle_state"),
        Index("ix_intelligence_insights_org_severity", "organization_id", "severity"),
        Index("ix_intelligence_insights_org_detector", "organization_id", "detector_id"),
        UniqueConstraint(
            "organization_id", "deduplication_key", name="uq_intelligence_insight_dedup"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    detector_id: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[InsightCategory] = mapped_column(String(24), nullable=False)
    severity: Mapped[InsightSeverity] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    affected_entities: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    detector_version: Mapped[str] = mapped_column(String(32), nullable=False)
    first_detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    lifecycle_state: Mapped[InsightState] = mapped_column(String(16), nullable=False)
    deduplication_key: Mapped[str] = mapped_column(String(300), nullable=False)
    suggested_investigation: Mapped[str] = mapped_column(String(500), nullable=False)
    proposal_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dismissed_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class InsightLifecycleEvent(Base):
    __tablename__ = "intelligence_insight_events"
    __table_args__ = (Index("ix_intelligence_insight_events_insight", "insight_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    insight_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("intelligence_insights.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[InsightEventType] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class InsightDetectorConfig(Base):
    __tablename__ = "intelligence_detector_configs"
    __table_args__ = (
        UniqueConstraint("organization_id", "detector_id", name="uq_intelligence_detector_config"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    detector_id: Mapped[str] = mapped_column(String(80), nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(nullable=False, default=True, server_default="true")
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class InsightDetectionRun(Base):
    __tablename__ = "intelligence_detection_runs"
    __table_args__ = (
        Index("ix_intelligence_detection_runs_org_started", "organization_id", "started_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[DetectionRunStatus] = mapped_column(String(16), nullable=False)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    evaluated_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_insights: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_insights: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resolved_insights: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
