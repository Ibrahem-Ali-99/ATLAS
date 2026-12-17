"""Tenant-scoped persistence and validation API for the visual automation editor."""

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.domains.audit.service import record_event
from app.domains.automation import runtime
from app.domains.automation.models import (
    AutomationStudioRun,
    AutomationStudioStep,
    AutomationStudioVersion,
    AutomationStudioWorkflow,
    WorkflowDefinition,
)
from app.domains.automation.studio import (
    GraphDefinition,
    instantiate_template,
    registry_payload,
    validate_graph,
    validation_summary,
)
from app.domains.billing.service import enforce_workflow_definition_limit
from app.domains.identity.dependencies import Admin, CsrfAdmin, DbSession

router = APIRouter(
    prefix="/organizations/{organization_id}/automation-studio", tags=["automation-studio"]
)
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{2,79}$")


class StudioWorkflowBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(min_length=3, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    graph: GraphDefinition


class StudioDraftBody(BaseModel):
    graph: GraphDefinition
    expected_version: int = Field(ge=1)


class DuplicateBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(min_length=3, max_length=80)


class ManualRunBody(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)


class TemplateInstantiateBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(min_length=3, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    configuration: dict[str, Any] = Field(default_factory=dict)


def _issues(graph: GraphDefinition) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    issues = validate_graph(graph)
    summary = validation_summary(issues)
    return summary["issues"], summary


def _version_out(row: AutomationStudioVersion) -> dict[str, Any]:
    return {
        "id": row.id,
        "workflow_id": row.workflow_id,
        "version": row.version,
        "state": row.state,
        "graph_schema_version": row.graph_schema_version,
        "graph": row.definition,
        "validation": row.validation_summary,
        # Why this graph could not be activated, so authors see it before publishing.
        "activation_issues": [
            issue.model_dump(mode="json")
            for issue in runtime.validate_executable_graph(
                GraphDefinition.model_validate(row.definition)
            )
        ],
        "created_by": row.created_by,
        "created_at": row.created_at,
        "published_at": row.published_at,
    }


def _workflow_out(
    row: AutomationStudioWorkflow, version: AutomationStudioVersion | None = None
) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "slug": row.slug,
        "description": row.description,
        "status": row.status,
        "graph_schema_version": row.graph_schema_version,
        "draft_version": row.draft_version,
        "published_version": row.published_version,
        "optimistic_version": row.optimistic_version,
        "archived_at": row.archived_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "draft": _version_out(version) if version else None,
    }


def _run_out(
    run: AutomationStudioRun,
    steps: list[AutomationStudioStep] | None = None,
    version: AutomationStudioVersion | None = None,
) -> dict[str, Any]:
    return {
        "id": run.id,
        "workflow_id": run.workflow_id,
        "version_id": run.version_id,
        "trigger_type": run.trigger_type,
        "state": run.state.value if hasattr(run.state, "value") else run.state,
        "current_node_id": run.current_node_id,
        "authorization_principal": run.authorization_principal,
        "idempotency_key": run.idempotency_key,
        "causal_chain_id": run.causal_chain_id,
        "causal_depth": run.causal_depth,
        "attempt_count": run.attempt_count,
        "error_code": run.error_code,
        "error_message": run.error_message,
        "approval_id": run.approval_id,
        "cancellation_requested_at": run.cancellation_requested_at,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "version": version.version if version else None,
        "graph": version.definition if version else None,
        "steps": [_step_out(step) for step in (steps or [])],
    }


def _step_out(step: AutomationStudioStep) -> dict[str, Any]:
    return {
        "id": step.id,
        "run_id": step.run_id,
        "node_id": step.node_id,
        "node_type": step.node_type,
        "ordinal": step.ordinal,
        "state": step.state.value if hasattr(step.state, "value") else step.state,
        "attempts": step.attempts,
        "input": step.input,
        "output": step.output,
        "error_code": step.error_code,
        "error_message": step.error_message,
        "approval_id": step.approval_id,
        "started_at": step.started_at,
        "finished_at": step.finished_at,
    }


def _get_workflow(db: DbSession, admin: Admin, workflow_id: uuid.UUID) -> AutomationStudioWorkflow:
    row = db.scalar(
        select(AutomationStudioWorkflow).where(
            AutomationStudioWorkflow.id == workflow_id,
            AutomationStudioWorkflow.organization_id == admin.organization.id,
            AutomationStudioWorkflow.archived_at.is_(None),
        )
    )
    if row is None:
        raise AppError(404, "not_found", "Automation workflow not found")
    return row


def _draft(db: DbSession, row: AutomationStudioWorkflow) -> AutomationStudioVersion:
    version = db.scalar(
        select(AutomationStudioVersion).where(
            AutomationStudioVersion.workflow_id == row.id,
            AutomationStudioVersion.version == row.draft_version,
        )
    )
    if version is None:
        raise AppError(409, "draft_missing", "The current draft is unavailable")
    return version


@router.get("/registry")
def get_registry(_admin: Admin) -> dict[str, Any]:
    return registry_payload()


@router.post("/templates/{template_id}/instantiate", status_code=201)
def instantiate_studio_template(
    template_id: str, body: TemplateInstantiateBody, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    try:
        graph = instantiate_template(template_id, body.configuration)
    except ValueError as exc:
        raise AppError(422, "invalid_template_configuration", str(exc)) from exc
    return create_studio_workflow(
        StudioWorkflowBody(
            name=body.name,
            slug=body.slug,
            description=body.description,
            graph=graph,
        ),
        admin,
        db,
    )


@router.get("/workflows")
def list_studio_workflows(admin: Admin, db: DbSession) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AutomationStudioWorkflow)
        .where(
            AutomationStudioWorkflow.organization_id == admin.organization.id,
            AutomationStudioWorkflow.archived_at.is_(None),
        )
        .order_by(AutomationStudioWorkflow.updated_at.desc())
    ).all()
    latest = {
        run.workflow_id: {"id": run.id, "state": run.state, "created_at": run.created_at}
        for run in db.scalars(
            select(AutomationStudioRun)
            .where(AutomationStudioRun.organization_id == admin.organization.id)
            .distinct(AutomationStudioRun.workflow_id)
            .order_by(
                AutomationStudioRun.workflow_id,
                AutomationStudioRun.created_at.desc(),
                AutomationStudioRun.id.desc(),
            )
        )
    }
    return [_workflow_out(row, _draft(db, row)) | {"last_run": latest.get(row.id)} for row in rows]


@router.post("/workflows", status_code=201)
def create_studio_workflow(
    body: StudioWorkflowBody, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    if not _SLUG.fullmatch(body.slug):
        raise AppError(422, "invalid_workflow_slug", "Use lowercase letters, numbers, and hyphens")
    issues, summary = _issues(body.graph)
    row = AutomationStudioWorkflow(
        organization_id=admin.organization.id,
        created_by=admin.user.id,
        name=body.name,
        slug=body.slug,
        description=body.description,
        status="draft",
        graph_schema_version=body.graph.schema_version,
        draft_version=1,
        optimistic_version=1,
    )
    db.add(row)
    db.flush()
    version = AutomationStudioVersion(
        workflow_id=row.id,
        organization_id=admin.organization.id,
        version=1,
        state="draft",
        graph_schema_version=body.graph.schema_version,
        definition=body.graph.model_dump(mode="json"),
        validation_summary=summary,
        created_by=admin.user.id,
    )
    db.add(version)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "workflow_name_conflict", "Use a different workflow slug") from exc
    record_event(
        db,
        admin.organization.id,
        "automation_studio_workflow_created",
        {"workflow_id": str(row.id)},
        actor_id=admin.user.id,
    )
    db.commit()
    db.refresh(row)
    db.refresh(version)
    return _workflow_out(row, version) | {"issues": issues}


@router.get("/workflows/{workflow_id}")
def get_studio_workflow(workflow_id: uuid.UUID, admin: Admin, db: DbSession) -> dict[str, Any]:
    row = _get_workflow(db, admin, workflow_id)
    return _workflow_out(row, _draft(db, row))


@router.patch("/workflows/{workflow_id}/draft")
def save_studio_draft(
    workflow_id: uuid.UUID, body: StudioDraftBody, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    row = _get_workflow(db, admin, workflow_id)
    if row.optimistic_version != body.expected_version:
        raise AppError(409, "stale_workflow", "This draft changed elsewhere. Reload before saving.")
    issues, summary = _issues(body.graph)
    next_version = row.draft_version + 1
    version = AutomationStudioVersion(
        workflow_id=row.id,
        organization_id=admin.organization.id,
        version=next_version,
        state="draft",
        graph_schema_version=body.graph.schema_version,
        definition=body.graph.model_dump(mode="json"),
        validation_summary=summary,
        created_by=admin.user.id,
    )
    row.draft_version = next_version
    row.optimistic_version += 1
    # An active or disabled workflow keeps running its published version while edited.
    if row.published_version is None:
        row.status = "draft"
    db.add(version)
    record_event(
        db,
        admin.organization.id,
        "automation_studio_draft_saved",
        {"workflow_id": str(row.id), "version": next_version},
        actor_id=admin.user.id,
    )
    db.commit()
    db.refresh(row)
    db.refresh(version)
    return _workflow_out(row, version) | {"issues": issues}


@router.post("/workflows/{workflow_id}/validate")
def validate_studio_workflow(workflow_id: uuid.UUID, admin: Admin, db: DbSession) -> dict[str, Any]:
    row = _get_workflow(db, admin, workflow_id)
    draft = _draft(db, row)
    graph = GraphDefinition.model_validate(draft.definition)
    executable_issues = runtime.validate_executable_graph(graph)
    return {
        "workflow_id": row.id,
        "version": draft.version,
        "validation": draft.validation_summary,
        "executable": {
            "errors": len(executable_issues),
            "warnings": 0,
            "issues": [issue.model_dump() for issue in executable_issues],
        },
    }


@router.get("/workflows/{workflow_id}/versions")
def list_studio_versions(
    workflow_id: uuid.UUID, admin: Admin, db: DbSession
) -> list[dict[str, Any]]:
    row = _get_workflow(db, admin, workflow_id)
    versions = db.scalars(
        select(AutomationStudioVersion)
        .where(
            AutomationStudioVersion.workflow_id == row.id,
            AutomationStudioVersion.organization_id == admin.organization.id,
        )
        .order_by(AutomationStudioVersion.version.desc())
    ).all()
    return [_version_out(version) for version in versions]


@router.post("/workflows/{workflow_id}/publish")
def publish_studio_workflow(
    workflow_id: uuid.UUID, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    row = _get_workflow(db, admin, workflow_id)
    draft = _draft(db, row)
    if draft.validation_summary.get("errors", 0):
        raise AppError(422, "invalid_graph", "Resolve graph errors before publishing")
    if draft.version == row.published_version:
        raise AppError(409, "nothing_to_publish", "There are no unpublished changes")
    draft.state = "published"
    draft.published_at = datetime.now(UTC)
    row.published_version = draft.version
    row.status = "published"
    row.optimistic_version += 1
    db.commit()
    db.refresh(row)
    db.refresh(draft)
    return _workflow_out(row, draft) | {
        "execution_mode": "design_only",
        "message": (
            "Published as an immutable design version. Activate only after executable validation."
        ),
    }


@router.post("/workflows/{workflow_id}/activate")
def activate_studio_workflow(
    workflow_id: uuid.UUID, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    current = _get_workflow(db, admin, workflow_id)
    row = db.scalar(
        select(AutomationStudioWorkflow)
        .where(AutomationStudioWorkflow.id == current.id)
        .with_for_update()
    )
    if row is None:
        raise AppError(404, "workflow_not_found", "Workflow not found")
    if row.published_version is None:
        raise AppError(409, "published_version_required", "Publish a version before activation")
    version = db.scalar(
        select(AutomationStudioVersion).where(
            AutomationStudioVersion.workflow_id == row.id,
            AutomationStudioVersion.version == row.published_version,
            AutomationStudioVersion.organization_id == admin.organization.id,
        )
    )
    if version is None:
        raise AppError(409, "published_version_missing", "The published version is unavailable")
    graph = GraphDefinition.model_validate(version.definition)
    issues = runtime.validate_executable_graph(graph)
    issues += runtime.record_reference_issues(db, admin.organization.id, graph)
    if issues:
        raise AppError(
            422,
            "invalid_executable_graph",
            "Resolve executable validation errors before activation",
        )
    enforce_workflow_definition_limit(db, admin.organization.id)
    version.state = "executable"
    row.status = "active"
    row.optimistic_version += 1
    db.commit()
    db.refresh(row)
    return _workflow_out(row, version) | {"execution_mode": "active"}


@router.post("/workflows/{workflow_id}/deactivate")
def deactivate_studio_workflow(
    workflow_id: uuid.UUID, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    row = _get_workflow(db, admin, workflow_id)
    row.status = "disabled"
    row.optimistic_version += 1
    db.commit()
    db.refresh(row)
    return _workflow_out(row, _draft(db, row)) | {"execution_mode": "disabled"}


@router.post("/workflows/{workflow_id}/runs", status_code=201)
def run_studio_workflow(
    workflow_id: uuid.UUID, body: ManualRunBody, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    key = (
        body.idempotency_key
        or __import__("hashlib")
        .sha256(f"manual:{workflow_id}:{admin.user.id}:{body.input}".encode())
        .hexdigest()
    )
    run = runtime.create_run(
        db,
        admin.organization.id,
        workflow_id,
        actor_user_id=admin.user.id,
        trigger_type="manual_trigger",
        trigger_input=body.input,
        idempotency_key=key,
        authorization_principal="manual_user",
        execute=True,
    )
    return _run_out(
        run,
        runtime.step_rows(db, admin.organization.id, run.id),
        db.get(AutomationStudioVersion, run.version_id),
    )


@router.get("/workflows/{workflow_id}/runs")
def list_studio_runs(
    workflow_id: uuid.UUID,
    admin: Admin,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    state: str | None = Query(default=None, max_length=24),
    trigger_type: str | None = Query(default=None, max_length=40),
) -> dict[str, Any]:
    _get_workflow(db, admin, workflow_id)
    rows, total = runtime.list_runs(
        db,
        admin.organization.id,
        workflow_id,
        page=page,
        page_size=page_size,
        state=state,
        trigger_type=trigger_type,
    )
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [
            _run_out(
                run,
                runtime.step_rows(db, admin.organization.id, run.id),
                db.get(AutomationStudioVersion, run.version_id),
            )
            for run in rows
        ],
    }


@router.get("/workflows/{workflow_id}/runs/{run_id}")
def get_studio_run(
    workflow_id: uuid.UUID, run_id: uuid.UUID, admin: Admin, db: DbSession
) -> dict[str, Any]:
    _get_workflow(db, admin, workflow_id)
    run = runtime.get_run(db, admin.organization.id, run_id)
    if run.workflow_id != workflow_id:
        raise AppError(404, "not_found", "Automation run not found")
    return _run_out(
        run,
        runtime.step_rows(db, admin.organization.id, run.id),
        db.get(AutomationStudioVersion, run.version_id),
    )


@router.post("/workflows/{workflow_id}/runs/{run_id}/cancel")
def cancel_studio_run(
    workflow_id: uuid.UUID, run_id: uuid.UUID, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    _get_workflow(db, admin, workflow_id)
    run = runtime.cancel_run(db, admin.organization.id, run_id, admin.user.id)
    if run.workflow_id != workflow_id:
        raise AppError(404, "not_found", "Automation run not found")
    return _run_out(
        run,
        runtime.step_rows(db, admin.organization.id, run.id),
        db.get(AutomationStudioVersion, run.version_id),
    )


@router.post("/workflows/{workflow_id}/runs/{run_id}/retry")
def retry_studio_run(
    workflow_id: uuid.UUID, run_id: uuid.UUID, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    _get_workflow(db, admin, workflow_id)
    run = runtime.retry_run(db, admin.organization.id, run_id)
    if run.workflow_id != workflow_id:
        raise AppError(404, "not_found", "Automation run not found")
    return _run_out(
        run,
        runtime.step_rows(db, admin.organization.id, run.id),
        db.get(AutomationStudioVersion, run.version_id),
    )


@router.post("/workflows/{workflow_id}/duplicate", status_code=201)
def duplicate_studio_workflow(
    workflow_id: uuid.UUID, body: DuplicateBody, admin: CsrfAdmin, db: DbSession
) -> dict[str, Any]:
    source = _get_workflow(db, admin, workflow_id)
    if not _SLUG.fullmatch(body.slug):
        raise AppError(422, "invalid_workflow_slug", "Use lowercase letters, numbers, and hyphens")
    source_version = _draft(db, source)
    row = AutomationStudioWorkflow(
        organization_id=admin.organization.id,
        created_by=admin.user.id,
        name=body.name,
        slug=body.slug,
        description=source.description,
        status="draft",
        graph_schema_version=source.graph_schema_version,
        draft_version=1,
        optimistic_version=1,
    )
    db.add(row)
    db.flush()
    version = AutomationStudioVersion(
        workflow_id=row.id,
        organization_id=admin.organization.id,
        version=1,
        state="draft",
        graph_schema_version=source_version.graph_schema_version,
        definition=source_version.definition,
        validation_summary=source_version.validation_summary,
        created_by=admin.user.id,
    )
    db.add(version)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "workflow_name_conflict", "Use a different workflow slug") from exc
    db.commit()
    db.refresh(row)
    db.refresh(version)
    return _workflow_out(row, version)


@router.delete("/workflows/{workflow_id}", status_code=204)
def archive_studio_workflow(workflow_id: uuid.UUID, admin: CsrfAdmin, db: DbSession) -> None:
    row = _get_workflow(db, admin, workflow_id)
    row.status = "archived"
    row.archived_at = datetime.now(UTC)
    db.commit()


@router.get("/legacy")
def list_legacy_compatibility(admin: Admin, db: DbSession) -> list[dict[str, Any]]:
    """Expose legacy definitions for safe, read-only migration planning."""
    rows = db.scalars(
        select(WorkflowDefinition).where(
            WorkflowDefinition.organization_id == admin.organization.id,
            WorkflowDefinition.archived_at.is_(None),
        )
    ).all()
    return [
        {
            "id": row.id,
            "name": row.name,
            "slug": row.slug,
            "version": row.version,
            "conversion_status": "legacy_read_only",
        }
        for row in rows
    ]
