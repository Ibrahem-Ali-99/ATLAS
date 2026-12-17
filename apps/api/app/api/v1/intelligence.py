import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select

from app.core.errors import AppError
from app.domains.analytics.service import report_csv, snapshot
from app.domains.crm import service as crm
from app.domains.demo.access import organization_is_visitor
from app.domains.evaluation.service import list_evaluations, start_evaluation
from app.domains.identity.dependencies import CsrfAdmin, CsrfMember, DbSession, Member
from app.domains.identity.models import Membership, MembershipRole
from app.domains.intelligence import service as intelligence
from app.domains.intelligence.models import InsightCategory, InsightSeverity, InsightState
from app.domains.intelligence.schemas import (
    DetectionRunOut,
    DetectorCoverageOut,
    InsightConfigIn,
    InsightConfigOut,
    InsightDetail,
    InsightEventOut,
    InsightLastRun,
    InsightOut,
    InsightPage,
    InvestigationOut,
    ProposalOut,
)
from app.domains.ml.inference import latest_model, latest_prediction, score_lead, start_training
from app.domains.ml.models import LeadPrediction, ModelVersion
from app.domains.monitoring.service import diagnostics, trace_run
from app.domains.provenance.origin import DataScope

router = APIRouter(prefix="/organizations/{organization_id}", tags=["intelligence"])
SYNTHETIC_NOTICE = (
    "Synthetic-data demonstration. This score does not measure real conversion "
    "and does not authorize a CRM change or an external action."
)


class PredictionOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    label: str
    probability: float
    confidence: float | None
    contributions: list[dict[str, Any]]
    synthetic: bool
    model_version: str
    notice: str
    explanation: str


@router.get("/analytics")
def get_analytics(
    member: Member,
    db: DbSession,
    scope: DataScope = DataScope.operational,
    period: str = "30d",
    start_date: date | None = None,
    end_date: date | None = None,
    owner_user_id: uuid.UUID | None = None,
    channel: str | None = None,
) -> dict[str, Any]:
    days, start_date, end_date = _analytics_window(period, start_date, end_date)
    _analytics_filters(db, member.organization.id, owner_user_id, channel)
    return snapshot(
        db,
        member.organization.id,
        scope,
        days=days,
        start_date=start_date,
        end_date=end_date,
        owner_user_id=owner_user_id,
        channel=channel,
        include_studio=member.membership.role == MembershipRole.admin,
    )


@router.get("/analytics/export")
def export_analytics(
    member: Member,
    db: DbSession,
    report: str = "opportunities",
    scope: DataScope = DataScope.operational,
    period: str = "30d",
    start_date: date | None = None,
    end_date: date | None = None,
    owner_user_id: uuid.UUID | None = None,
    channel: str | None = None,
) -> Response:
    reports = {
        "leads",
        "opportunities",
        "conversations",
        "tasks",
        "appointments",
        "campaigns",
        "workflows",
        "approvals",
        "executions",
    }
    if report not in reports:
        raise AppError(422, "invalid_analytics_report", "Unsupported analytics report")
    _days, start_date, end_date = _analytics_window(period, start_date, end_date)
    _analytics_filters(db, member.organization.id, owner_user_id, channel)
    assert start_date is not None and end_date is not None
    filename, text = report_csv(
        db,
        member.organization.id,
        scope,
        report,
        datetime.combine(start_date, datetime.min.time(), UTC),
        datetime.combine(end_date, datetime.max.time(), UTC),
        owner_user_id,
        channel,
        include_studio=member.membership.role == MembershipRole.admin,
    )
    return Response(
        content=text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _analytics_window(
    period: str, start_date: date | None, end_date: date | None
) -> tuple[int, date | None, date | None]:
    if period not in {"7d", "30d", "90d", "custom"}:
        raise AppError(422, "invalid_analytics_period", "Unsupported analytics period")
    if period == "custom":
        if start_date is None or end_date is None or not 0 <= (end_date - start_date).days <= 365:
            raise AppError(
                422, "invalid_analytics_dates", "Choose an ordered date range of up to 366 days"
            )
        return (end_date - start_date).days + 1, start_date, end_date
    days = int(period[:-1])
    today = datetime.now(UTC).date()
    return days, today - timedelta(days=days - 1), today


def _analytics_filters(
    db: DbSession,
    organization_id: uuid.UUID,
    owner_user_id: uuid.UUID | None,
    channel: str | None,
) -> None:
    if channel is not None and channel not in {"email", "whatsapp", "webchat", "website", "sms"}:
        raise AppError(422, "invalid_analytics_channel", "Unsupported conversation channel")
    if (
        owner_user_id is not None
        and db.scalar(
            select(Membership.id).where(
                Membership.organization_id == organization_id,
                Membership.user_id == owner_user_id,
            )
        )
        is None
    ):
        raise AppError(404, "owner_not_found", "Opportunity owner is not in this organization")


@router.get("/ml/model")
def get_model(member: Member, db: DbSession) -> dict[str, Any]:
    version = latest_model(db)
    if version is None:
        raise AppError(404, "model_unavailable", "No trained lead model is available")
    return {
        "version": version.version,
        "algorithm": version.algorithm,
        "dataset_version": version.dataset_version,
        "synthetic": version.synthetic,
        "metrics": version.metrics,
        "notice": SYNTHETIC_NOTICE,
    }


@router.post("/ml/train", status_code=202)
def train_model(member: CsrfAdmin) -> JSONResponse:
    return JSONResponse(status_code=202, content={"status": start_training()})


@router.post("/leads/{lead_id}/predictions", response_model=PredictionOut, status_code=201)
def create_prediction(lead_id: uuid.UUID, member: CsrfMember, db: DbSession) -> PredictionOut:
    lead = crm.get_lead(db, member.organization.id, lead_id)
    prediction = score_lead(db, member.organization.id, lead)
    version = latest_model(db)
    return _prediction_out(prediction, version)


@router.get("/leads/{lead_id}/predictions", response_model=PredictionOut)
def get_prediction(lead_id: uuid.UUID, member: Member, db: DbSession) -> PredictionOut:
    crm.get_lead(db, member.organization.id, lead_id)
    prediction = latest_prediction(db, member.organization.id, lead_id)
    if prediction is None:
        raise AppError(404, "not_found", "Resource not found")
    version = latest_model(db)
    return _prediction_out(prediction, version)


@router.post("/evaluations", status_code=202)
def create_evaluation(member: CsrfAdmin, db: DbSession) -> JSONResponse:
    if organization_is_visitor(db, member.organization.id):
        raise AppError(404, "not_found", "Resource not found")
    return JSONResponse(
        status_code=202, content={"status": start_evaluation(member.organization.id)}
    )


@router.get("/evaluations")
def get_evaluations(member: Member, db: DbSession) -> dict[str, Any]:
    if organization_is_visitor(db, member.organization.id):
        raise AppError(404, "not_found", "Resource not found")
    rows = list_evaluations(db, member.organization.id)
    return {
        "notice": "Results are deterministic checks. They are not live-model accuracy.",
        "items": [
            {
                "id": row.id,
                "dataset_version": row.dataset_version,
                "method": row.method,
                "model_configuration": row.model_configuration,
                "status": row.status,
                "executed_count": row.executed_count,
                "passed_count": row.passed_count,
                "results": row.results,
                "created_at": row.created_at,
            }
            for row in rows
        ],
    }


@router.get("/diagnostics")
def get_diagnostics(
    member: Member, db: DbSession, scope: DataScope = DataScope.operational
) -> dict[str, Any]:
    role = member.membership.role
    role_name = role.value if isinstance(role, MembershipRole) else str(role)
    administrator = role_name == MembershipRole.admin.value
    return diagnostics(
        db,
        member.organization.id,
        scope,
        include_platform=administrator and not organization_is_visitor(db, member.organization.id),
        include_studio=administrator,
    )


@router.get("/diagnostics/runs/{run_id}")
def get_diagnostic_run(run_id: uuid.UUID, member: Member, db: DbSession) -> dict[str, Any]:
    return trace_run(db, member.organization.id, run_id)


def _prediction_out(prediction: LeadPrediction, version: ModelVersion | None) -> PredictionOut:
    algorithm = "" if version is None else version.algorithm
    if algorithm == "decision_tree":
        explanation = "Each step is a split on the served decision tree."
    elif algorithm == "logistic_regression":
        explanation = "Each step is a coefficient from the served logistic model."
    else:
        explanation = "Feature influence is unavailable for this model."
    return PredictionOut(
        id=prediction.id,
        lead_id=prediction.lead_id,
        label=prediction.label,
        probability=prediction.probability,
        confidence=prediction.confidence,
        contributions=list(prediction.contributions),
        synthetic=True,
        model_version="" if version is None else version.version,
        notice=SYNTHETIC_NOTICE,
        explanation=explanation,
    )


@router.get("/insights", response_model=InsightPage)
def list_insights(
    member: Member,
    db: DbSession,
    category: Annotated[list[InsightCategory] | None, Query()] = None,
    severity: Annotated[list[InsightSeverity] | None, Query()] = None,
    state: Annotated[list[InsightState] | None, Query()] = None,
    detector_id: Annotated[list[str] | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
    sort: str = "priority",
    page: int = 1,
    page_size: int = 20,
) -> InsightPage:
    if sort not in {"priority", "recent", "oldest"}:
        raise AppError(422, "invalid_insight_sort", "Unsupported insight sort")
    states = state or [InsightState.active]
    rows, total = intelligence.list_insights(
        db,
        member.organization.id,
        page=page,
        page_size=page_size,
        category=category,
        severity=severity,
        state=states,
        detector_id=detector_id,
        sort=sort,
        query=q,
    )
    facets = intelligence.insight_facets(
        db,
        member.organization.id,
        category=category,
        severity=severity,
        state=states,
        detector_id=detector_id,
        query=q,
    )
    last_run = intelligence.last_detection_run(db, member.organization.id)
    safe_page = max(1, page)
    safe_size = min(max(1, page_size), 100)
    return InsightPage(
        page=safe_page,
        page_size=safe_size,
        total=total,
        items=[InsightOut.model_validate(row) for row in rows],
        facets=facets,
        last_run=None if last_run is None else InsightLastRun.model_validate(last_run),
    )


@router.get("/insights/coverage", response_model=DetectorCoverageOut)
def get_insight_coverage(member: Member, db: DbSession) -> DetectorCoverageOut:
    return DetectorCoverageOut.model_validate(
        intelligence.detector_coverage(db, member.organization.id)
    )


@router.get("/insights/{insight_id}", response_model=InsightDetail)
def get_insight(insight_id: uuid.UUID, member: Member, db: DbSession) -> InsightDetail:
    row = intelligence.get_insight(db, member.organization.id, insight_id)
    described = intelligence.describe_insight(db, member.organization.id, row)
    return InsightDetail(
        **InsightOut.model_validate(row).model_dump(),
        lifecycle_events=[InsightEventOut.model_validate(item) for item in described["events"]],
        rule=described["rule"],
        severity_basis=described["severity_basis"],
        entities=described["entities"],
        recurrence_count=described["recurrence_count"],
    )


@router.post("/insights/refresh", response_model=DetectionRunOut, status_code=202)
def refresh_insights(member: CsrfMember, db: DbSession) -> DetectionRunOut:
    return DetectionRunOut.model_validate(
        intelligence.run_detection(db, member.organization.id, trigger="manual")
    )


@router.post("/insights/{insight_id}/acknowledge", response_model=InsightOut)
def acknowledge_insight(insight_id: uuid.UUID, member: CsrfMember, db: DbSession) -> InsightOut:
    return InsightOut.model_validate(
        intelligence.transition(
            db, member.organization.id, insight_id, member.user.id, InsightState.acknowledged
        )
    )


@router.post("/insights/{insight_id}/dismiss", response_model=InsightOut)
def dismiss_insight(insight_id: uuid.UUID, member: CsrfMember, db: DbSession) -> InsightOut:
    return InsightOut.model_validate(
        intelligence.transition(
            db, member.organization.id, insight_id, member.user.id, InsightState.dismissed
        )
    )


@router.post("/insights/{insight_id}/investigate", response_model=InvestigationOut)
def investigate_insight(
    insight_id: uuid.UUID, member: CsrfMember, db: DbSession
) -> InvestigationOut:
    return InvestigationOut.model_validate(
        intelligence.current_investigation(db, member.organization.id, insight_id, member.user.id)
    )


@router.post("/insights/{insight_id}/proposal", response_model=ProposalOut)
def prepare_insight_proposal(
    insight_id: uuid.UUID, member: CsrfMember, db: DbSession
) -> ProposalOut:
    return ProposalOut.model_validate(
        intelligence.prepare_proposal(db, member.organization.id, insight_id, member.user.id)
    )


@router.get("/insight-detectors", response_model=list[dict[str, Any]])
def list_insight_detectors(member: Member, db: DbSession) -> list[dict[str, Any]]:
    del member
    del db
    return intelligence.detector_catalog()


@router.get("/insight-config", response_model=InsightConfigOut)
def get_insight_config(member: Member, db: DbSession) -> InsightConfigOut:
    return InsightConfigOut.model_validate(
        intelligence.config(
            db, member.organization.id, editable=member.membership.role == MembershipRole.admin
        )
    )


@router.patch("/insight-config", response_model=InsightConfigOut)
def update_insight_config(
    body: InsightConfigIn, member: CsrfAdmin, db: DbSession
) -> InsightConfigOut:
    return InsightConfigOut.model_validate(
        intelligence.save_config(
            db, member.organization.id, member.user.id, body.model_dump(exclude_none=True)
        )
    )
