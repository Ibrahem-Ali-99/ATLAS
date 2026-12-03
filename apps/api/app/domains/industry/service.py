from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.audit.service import record_event
from app.domains.automation.models import WorkflowTask
from app.domains.crm.models import Inquiry, Lead, LeadStatus, Opportunity, PipelineStage
from app.domains.industry.catalog import IndustryPack, MetricSpec, get_pack
from app.domains.industry.fields import validate_field_value
from app.domains.industry.models import (
    CrmFieldDefinition,
    CrmFieldValue,
    IndustryApplicationEvent,
    OrganizationIndustryState,
)
from app.domains.intelligence.models import InsightDetectorConfig
from app.domains.intelligence.service import DEFAULT_SETTINGS


def preview_pack(db: Session, organization_id: uuid.UUID, pack_id: str) -> dict[str, Any]:
    pack = get_pack(pack_id)
    current = db.get(OrganizationIndustryState, organization_id)
    conflicts = _conflicts(db, organization_id, pack)
    return {
        "pack": pack.model_dump(),
        "current": _state_payload(current),
        "conflicts": conflicts,
        "idempotent": current is not None
        and current.pack_id == pack.id
        and current.pack_version == pack.version
        and not conflicts,
    }


def apply_pack(
    db: Session,
    organization_id: uuid.UUID,
    pack_id: str,
    actor_id: uuid.UUID | None,
    *,
    commit: bool = True,
) -> dict[str, Any]:
    pack = get_pack(pack_id)
    current = db.get(OrganizationIndustryState, organization_id)
    conflicts = _conflicts(db, organization_id, pack)
    if conflicts:
        _record_event(
            db,
            organization_id,
            actor_id,
            "apply",
            pack,
            "conflict",
            conflicts,
        )
        if commit:
            db.commit()
        raise AppError(
            409,
            "industry_pack_conflict",
            "Existing workspace configuration conflicts with this industry pack",
        )
    _ensure_pipeline(db, organization_id, pack)
    _ensure_fields(db, organization_id, pack)
    _ensure_detector_settings(db, organization_id, actor_id, pack)
    if current is None:
        current = OrganizationIndustryState(
            organization_id=organization_id,
            pack_id=pack.id,
            pack_version=pack.version,
            applied_by_user_id=actor_id,
            dashboard_metrics=[item.model_dump() for item in pack.dashboard_metrics],
        )
        db.add(current)
    elif current.pack_id == pack.id and current.pack_version == pack.version:
        pass
    else:
        current.pack_id = pack.id
        current.pack_version = pack.version
        current.applied_at = datetime.now(UTC)
        current.applied_by_user_id = actor_id
        current.dashboard_metrics = [item.model_dump() for item in pack.dashboard_metrics]
    _record_event(db, organization_id, actor_id, "apply", pack, "accepted", [])
    record_event(
        db,
        organization_id,
        "industry_pack_applied",
        {"pack_id": pack.id, "pack_version": pack.version},
        actor_id=actor_id,
    )
    if commit:
        db.commit()
        db.refresh(current)
    else:
        db.flush()
    return workspace_industry(db, organization_id)


def workspace_industry(db: Session, organization_id: uuid.UUID) -> dict[str, Any]:
    current = db.get(OrganizationIndustryState, organization_id)
    pack = get_pack(current.pack_id) if current is not None else get_pack("general-business")
    definitions = list(
        db.scalars(
            select(CrmFieldDefinition)
            .where(CrmFieldDefinition.organization_id == organization_id)
            .order_by(CrmFieldDefinition.entity_type, CrmFieldDefinition.display_order)
        )
    )
    events = list(
        db.scalars(
            select(IndustryApplicationEvent)
            .where(IndustryApplicationEvent.organization_id == organization_id)
            .order_by(IndustryApplicationEvent.created_at.desc())
            .limit(20)
        )
    )
    return {
        "pack": pack.model_dump(),
        "state": _state_payload(current),
        "fields": [_definition_payload(row) for row in definitions],
        "history": [
            {
                "id": str(row.id),
                "action": row.action,
                "pack_id": row.pack_id,
                "pack_version": row.pack_version,
                "outcome": row.outcome,
                "conflicts": row.conflicts,
                "created_at": row.created_at.isoformat(),
            }
            for row in events
        ],
        "metrics": dashboard_metrics(db, organization_id),
    }


def dashboard_metrics(db: Session, organization_id: uuid.UUID) -> dict[str, Any]:
    current = db.get(OrganizationIndustryState, organization_id)
    pack = get_pack(current.pack_id) if current is not None else get_pack("general-business")
    return {
        "pack_id": pack.id,
        "definitions": [item.model_dump() for item in pack.dashboard_metrics],
        "values": {
            item.key: _metric_value(db, organization_id, item) for item in pack.dashboard_metrics
        },
        "note": "Pipeline amounts are not revenue.",
    }


def list_field_definitions(
    db: Session, organization_id: uuid.UUID, entity_type: str | None = None
) -> list[CrmFieldDefinition]:
    query = select(CrmFieldDefinition).where(CrmFieldDefinition.organization_id == organization_id)
    if entity_type:
        query = query.where(CrmFieldDefinition.entity_type == entity_type)
    return list(db.scalars(query.order_by(CrmFieldDefinition.display_order)))


def field_values(
    db: Session, organization_id: uuid.UUID, entity_type: str, entity_id: uuid.UUID
) -> dict[str, Any]:
    rows = db.scalars(
        select(CrmFieldValue).where(
            CrmFieldValue.organization_id == organization_id,
            CrmFieldValue.entity_type == entity_type,
            CrmFieldValue.entity_id == entity_id,
        )
    )
    definitions = {row.id: row for row in list_field_definitions(db, organization_id, entity_type)}
    payload: dict[str, Any] = {}
    for row in rows:
        definition = definitions.get(row.definition_id)
        if definition is not None:
            payload[definition.key] = row.value
    return payload


def save_field_values(
    db: Session,
    organization_id: uuid.UUID,
    entity_type: str,
    entity_id: uuid.UUID,
    values: dict[str, Any],
) -> dict[str, Any]:
    definitions = {row.key: row for row in list_field_definitions(db, organization_id, entity_type)}
    unknown = set(values) - set(definitions)
    if unknown:
        raise AppError(422, "unknown_custom_field", "One or more field keys are not defined")
    validated = {key: validate_field_value(definitions[key], raw) for key, raw in values.items()}
    merged = {**field_values(db, organization_id, entity_type, entity_id), **validated}
    _assert_budget_bounds(merged)
    for key, stored in validated.items():
        definition = definitions[key]
        row = db.scalar(
            select(CrmFieldValue).where(
                CrmFieldValue.definition_id == definition.id,
                CrmFieldValue.entity_id == entity_id,
            )
        )
        if row is None:
            db.add(
                CrmFieldValue(
                    organization_id=organization_id,
                    definition_id=definition.id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    value=stored,
                )
            )
        else:
            row.value = stored
    db.commit()
    return field_values(db, organization_id, entity_type, entity_id)


def _conflicts(db: Session, organization_id: uuid.UUID, pack: IndustryPack) -> list[dict[str, str]]:
    conflicts: list[dict[str, str]] = []
    stages = list(
        db.scalars(select(PipelineStage).where(PipelineStage.organization_id == organization_id))
    )
    if stages:
        existing = {row.key for row in stages}
        intended = {item.key for item in pack.pipeline}
        if existing != intended:
            conflicts.append(
                {
                    "code": "pipeline_mismatch",
                    "message": (
                        "Existing pipeline stages differ from this pack and will not be replaced."
                    ),
                }
            )
    for spec in pack.fields:
        if spec.native:
            continue
        row = db.scalar(
            select(CrmFieldDefinition).where(
                CrmFieldDefinition.organization_id == organization_id,
                CrmFieldDefinition.entity_type == spec.entity_type,
                CrmFieldDefinition.key == spec.key,
            )
        )
        if row is not None and row.field_type != spec.field_type:
            conflicts.append(
                {
                    "code": "field_type_mismatch",
                    "message": f"{spec.key} already exists with a different type.",
                }
            )
    return conflicts


def _ensure_pipeline(db: Session, organization_id: uuid.UUID, pack: IndustryPack) -> None:
    existing = list(
        db.scalars(select(PipelineStage).where(PipelineStage.organization_id == organization_id))
    )
    if existing:
        return
    for spec in pack.pipeline:
        db.add(
            PipelineStage(
                organization_id=organization_id,
                key=spec.key,
                label=spec.label,
                position=spec.position,
                probability=spec.probability,
            )
        )


def _ensure_fields(db: Session, organization_id: uuid.UUID, pack: IndustryPack) -> None:
    for spec in pack.fields:
        if spec.native:
            continue
        row = db.scalar(
            select(CrmFieldDefinition).where(
                CrmFieldDefinition.organization_id == organization_id,
                CrmFieldDefinition.entity_type == spec.entity_type,
                CrmFieldDefinition.key == spec.key,
            )
        )
        if row is None:
            db.add(
                CrmFieldDefinition(
                    organization_id=organization_id,
                    entity_type=spec.entity_type,
                    key=spec.key,
                    label=spec.label,
                    field_type=spec.field_type,
                    required=spec.required,
                    options=spec.options,
                    display_order=spec.display_order,
                    pack_id=pack.id,
                    pack_version=pack.version,
                )
            )


def _ensure_detector_settings(
    db: Session, organization_id: uuid.UUID, actor_id: uuid.UUID | None, pack: IndustryPack
) -> None:
    if not pack.detector_settings:
        return
    row = db.scalar(
        select(InsightDetectorConfig).where(
            InsightDetectorConfig.organization_id == organization_id,
            InsightDetectorConfig.detector_id == "global",
        )
    )
    if row is not None:
        return
    settings = dict(DEFAULT_SETTINGS)
    settings.update(pack.detector_settings)
    db.add(
        InsightDetectorConfig(
            organization_id=organization_id,
            detector_id="global",
            settings=settings,
            updated_by=actor_id,
        )
    )


def _record_event(
    db: Session,
    organization_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    action: str,
    pack: IndustryPack,
    outcome: str,
    conflicts: list[dict[str, str]],
) -> None:
    db.add(
        IndustryApplicationEvent(
            organization_id=organization_id,
            actor_user_id=actor_id,
            action=action,
            pack_id=pack.id,
            pack_version=pack.version,
            outcome=outcome,
            conflicts=conflicts,
        )
    )


def _metric_value(db: Session, organization_id: uuid.UUID, spec: MetricSpec) -> Any:
    calculation = spec.calculation_type
    if calculation == "inquiry_count":
        return int(
            db.scalar(
                select(func.count())
                .select_from(Inquiry)
                .where(Inquiry.organization_id == organization_id)
            )
            or 0
        )
    if calculation == "qualified_lead_count":
        return int(
            db.scalar(
                select(func.count())
                .select_from(Lead)
                .where(
                    Lead.organization_id == organization_id,
                    Lead.archived_at.is_(None),
                    Lead.status == LeadStatus.qualified,
                )
            )
            or 0
        )
    if calculation == "open_stage_count":
        return _stage_count(db, organization_id, spec.stage_key or "")
    if calculation == "won_count":
        return _stage_count(db, organization_id, "won")
    if calculation == "open_pipeline_value":
        return [
            {"currency": currency, "amount": float(amount or 0)}
            for currency, amount in db.execute(
                select(Opportunity.currency, func.coalesce(func.sum(Opportunity.value), 0))
                .where(
                    Opportunity.organization_id == organization_id,
                    Opportunity.archived_at.is_(None),
                    Opportunity.stage.notin_(("won", "lost")),
                    Opportunity.value.is_not(None),
                )
                .group_by(Opportunity.currency)
            ).all()
        ]
    if calculation == "overdue_task_count":
        return int(
            db.scalar(
                select(func.count())
                .select_from(WorkflowTask)
                .where(
                    WorkflowTask.organization_id == organization_id,
                    WorkflowTask.status != "completed",
                    WorkflowTask.due_at.is_not(None),
                    WorkflowTask.due_at < datetime.now(UTC),
                )
            )
            or 0
        )
    if calculation == "onboarding_task_count":
        return int(
            db.scalar(
                select(func.count())
                .select_from(WorkflowTask)
                .where(
                    WorkflowTask.organization_id == organization_id,
                    WorkflowTask.status != "completed",
                    WorkflowTask.title.ilike("%onboarding%"),
                )
            )
            or 0
        )
    if calculation == "lead_opportunity_conversion":
        leads_total = int(
            db.scalar(
                select(func.count())
                .select_from(Lead)
                .where(Lead.organization_id == organization_id, Lead.archived_at.is_(None))
            )
            or 0
        )
        if leads_total == 0:
            return None
        leads_with_opportunity = int(
            db.scalar(
                select(func.count(func.distinct(Opportunity.lead_id))).where(
                    Opportunity.organization_id == organization_id,
                    Opportunity.lead_id.is_not(None),
                    Opportunity.archived_at.is_(None),
                )
            )
            or 0
        )
        return round(leads_with_opportunity / leads_total, 4)
    return None


def _assert_budget_bounds(values: dict[str, Any]) -> None:
    low = values.get("budget_min")
    high = values.get("budget_max")
    if isinstance(low, int | float) and isinstance(high, int | float) and low > high:
        raise AppError(
            422,
            "invalid_field_value",
            "Budget lower bound cannot exceed the upper bound",
        )


def _stage_count(db: Session, organization_id: uuid.UUID, stage: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(Opportunity)
            .where(
                Opportunity.organization_id == organization_id,
                Opportunity.archived_at.is_(None),
                Opportunity.stage == stage,
            )
        )
        or 0
    )


def _state_payload(current: OrganizationIndustryState | None) -> dict[str, Any] | None:
    if current is None:
        return None
    return {
        "pack_id": current.pack_id,
        "pack_version": current.pack_version,
        "applied_at": current.applied_at.isoformat(),
    }


def _definition_payload(row: CrmFieldDefinition) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "entity_type": row.entity_type,
        "key": row.key,
        "label": row.label,
        "field_type": row.field_type,
        "required": row.required,
        "options": row.options,
        "display_order": row.display_order,
        "pack_id": row.pack_id,
    }
