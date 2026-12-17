"""Business metric contract for leads and opportunities.

Every surface that reports lead or opportunity counts reads these definitions, so the same
label means the same thing in Overview, Analytics, the Intelligence Center and the Assistant.

Lead status groups. Each status belongs to exactly one group, so the groups always add up to
the total:

- active: ``new``, ``contacted`` and ``qualified``. The lead is still being worked.
- won: ``won``. Terminal.
- lost: ``lost``. Terminal.
- unqualified: ``unqualified``. The lead was disqualified; it is neither active nor won or lost.

Other definitions:

- total leads: every non-archived lead in the requested provenance scope.
- converted leads: non-archived leads that have at least one non-archived opportunity. This is
  a point-in-time count, not a period cohort. The period cohort rate stays in
  ``sales.lead_to_opportunity``.
- open opportunities: non-archived opportunities whose stage is not ``won`` or ``lost``,
  evaluated with the same period and owner filters as the other sales figures.

Date ranges and provenance scopes are applied by the caller through ``filters``; the
definitions above never change with them.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.orm import Session

from app.domains.automation.models import WorkflowTask
from app.domains.crm.models import Lead, LeadStatus, Opportunity

ACTIVE_LEAD_STATUSES: tuple[LeadStatus, ...] = (
    LeadStatus.new,
    LeadStatus.contacted,
    LeadStatus.qualified,
)
WON_LEAD_STATUSES: tuple[LeadStatus, ...] = (LeadStatus.won,)
LOST_LEAD_STATUSES: tuple[LeadStatus, ...] = (LeadStatus.lost,)
UNQUALIFIED_LEAD_STATUSES: tuple[LeadStatus, ...] = (LeadStatus.unqualified,)
TERMINAL_OPPORTUNITY_STAGES: frozenset[str] = frozenset({"won", "lost"})

LEAD_METRIC_DEFINITIONS: dict[str, str] = {
    "total": "Every non-archived lead in the selected provenance scope.",
    "active": "Leads with status new, contacted or qualified.",
    "won": "Leads with status won.",
    "lost": "Leads with status lost.",
    "unqualified": "Leads with status unqualified. They are neither active, won nor lost.",
    "converted": "Leads that have at least one non-archived opportunity.",
    "unassigned_active": "Active leads with no owner.",
}


def lead_metrics(db: Session, filters: Sequence[ColumnElement[bool]]) -> dict[str, Any]:
    """Count leads by the contract above. ``filters`` must already scope the organization."""

    rows = db.execute(select(Lead.status, func.count()).where(*filters).group_by(Lead.status)).all()
    by_status = {LeadStatus(status): int(count) for status, count in rows}

    def total_of(statuses: tuple[LeadStatus, ...]) -> int:
        return sum(by_status.get(status, 0) for status in statuses)

    converted = int(
        db.scalar(
            select(func.count(func.distinct(Opportunity.lead_id))).where(
                Opportunity.archived_at.is_(None),
                Opportunity.lead_id.in_(select(Lead.id).where(*filters)),
            )
        )
        or 0
    )
    unassigned = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(*filters, Lead.status.in_(ACTIVE_LEAD_STATUSES), Lead.owner_user_id.is_(None))
    )
    return {
        "total": sum(by_status.values()),
        "unassigned_active": int(unassigned or 0),
        "active": total_of(ACTIVE_LEAD_STATUSES),
        "won": total_of(WON_LEAD_STATUSES),
        "lost": total_of(LOST_LEAD_STATUSES),
        "unqualified": total_of(UNQUALIFIED_LEAD_STATUSES),
        "converted": converted,
        "definitions": LEAD_METRIC_DEFINITIONS,
    }


def probability_fraction(value: float | None) -> float | None:
    """Opportunity probability as a fraction, or None when it cannot be interpreted.

    The API stores 0 to 1. Imported and generated records use 0 to 100. A value above 1
    cannot be a fraction, so it is read as a percentage. Stored values are never rewritten.
    """

    if value is None or not 0 <= value <= 100:
        return None
    return float(value) if value <= 1 else float(value) / 100


def _probability_sql() -> ColumnElement[float]:
    column = Opportunity.probability
    return case(
        (column.between(0, 1), column), (column.between(1, 100), column / 100.0), else_=None
    )


def open_opportunity_condition() -> ColumnElement[bool]:
    """SQL condition for opportunities that are still open."""

    return func.lower(Opportunity.stage).not_in(TERMINAL_OPPORTUNITY_STAGES)


TASK_DEFINITIONS: dict[str, str] = {
    "overdue": (
        "Tasks whose status is anything other than completed and whose due time is in the "
        "past. Tasks without a due time are never overdue. The count does not depend on the "
        "task's link to an opportunity, lead or contact."
    ),
}


def pipeline_snapshot(db: Session, filters: Sequence[ColumnElement[bool]]) -> dict[str, Any]:
    """The pipeline as it is now, per stage and currency. ``filters`` must scope the organization.

    Amounts of different currencies are never added together. Weighted value covers only open
    opportunities that have both an amount and a readable probability.
    """

    probability = _probability_sql()
    weighted = Opportunity.value * probability
    rows = db.execute(
        select(
            Opportunity.stage,
            Opportunity.currency,
            func.count(),
            func.count(Opportunity.value),
            func.sum(Opportunity.value),
            func.count(weighted),
            func.sum(weighted),
        )
        .where(*filters)
        .group_by(Opportunity.stage, Opportunity.currency)
        .order_by(Opportunity.stage, Opportunity.currency)
    ).all()
    by_stage: list[dict[str, Any]] = []
    currencies: dict[str, dict[str, Any]] = {}
    for stage, currency, count, valued, total, weighted_count, weighted_total in rows:
        terminal = stage.casefold() in TERMINAL_OPPORTUNITY_STAGES
        by_stage.append(
            {
                "stage": stage,
                "currency": currency,
                "count": int(count),
                "value": float(total or 0) if valued else None,
                "terminal": terminal,
            }
        )
        if terminal:
            continue
        row = currencies.setdefault(
            currency,
            {
                "currency": currency,
                "count": 0,
                "valued_count": 0,
                "value": None,
                "weighted_count": 0,
                "weighted_value": None,
            },
        )
        row["count"] += int(count)
        row["valued_count"] += int(valued)
        row["weighted_count"] += int(weighted_count)
        if valued:
            row["value"] = (row["value"] or 0.0) + float(total or 0)
        if weighted_count:
            row["weighted_value"] = round(
                (row["weighted_value"] or 0.0) + float(weighted_total or 0), 2
            )
    return {"open": [currencies[key] for key in sorted(currencies)], "by_stage": by_stage}


def overdue_task_conditions(now: datetime) -> list[ColumnElement[bool]]:
    """SQL conditions for an overdue task. Callers add the organization scope.

    Analytics, the CRM task view, the Overview and the Assistant all use this definition.
    The Intelligence Center applies it before splitting tasks between its two detectors, so
    each overdue task is covered by exactly one of them (after the configured grace period).
    """

    return [
        WorkflowTask.status != "completed",
        WorkflowTask.due_at.is_not(None),
        WorkflowTask.due_at < now,
    ]
