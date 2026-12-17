"""Deterministic severity rules for Intelligence findings.

Every rule is a small, inspectable function of recorded facts. Severity never comes from a
model, a score, a monetary amount or a prediction. Each function returns a
:class:`SeverityDecision` that is stored with the finding, so the interface can show which
inputs were used, why that level was chosen, and what would move it.

Shared principles:

* Duration is measured against the workspace's configured threshold where the detector has
  one (stalled opportunities, inquiries, approvals), so a stricter or looser workspace
  threshold scales the bands instead of silently shifting every finding to a different level.
* Context signals (task priority, late pipeline stage, qualified lead) raise a finding by at
  most one level and can never raise it to ``critical`` on their own. ``critical`` is
  reserved for an objective magnitude: a long duration, or an operational failure that has
  exhausted its retries and needs a person.
* Currency amounts are never compared. Opportunity value does not influence severity.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domains.intelligence.models import InsightSeverity

ORDER: tuple[InsightSeverity, ...] = (
    InsightSeverity.low,
    InsightSeverity.medium,
    InsightSeverity.high,
    InsightSeverity.critical,
)
LATE_STAGES: frozenset[str] = frozenset({"proposal", "negotiation"})
ELEVATED_PRIORITIES: frozenset[str] = frozenset({"high", "urgent"})
RETRY_EXHAUSTED_ATTEMPTS = 3


@dataclass(frozen=True)
class SeverityDecision:
    severity: InsightSeverity
    rule: str
    inputs: dict[str, Any]
    summary: str
    base: InsightSeverity
    adjustments: list[str] = field(default_factory=list)
    escalates_when: str = ""
    deescalates_when: str = ""

    def as_basis(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "severity": self.severity.value,
            "base_severity": self.base.value,
            "inputs": self.inputs,
            "adjustments": self.adjustments,
            "summary": self.summary,
            "escalates_when": self.escalates_when,
            "deescalates_when": self.deescalates_when,
        }


def _clamp(index: int) -> InsightSeverity:
    return ORDER[max(0, min(index, len(ORDER) - 1))]


def _band(value: float, edges: tuple[float, float, float]) -> InsightSeverity:
    """``low`` below the first edge, then medium, high and critical at each edge."""

    if value >= edges[2]:
        return InsightSeverity.critical
    if value >= edges[1]:
        return InsightSeverity.high
    if value >= edges[0]:
        return InsightSeverity.medium
    return InsightSeverity.low


def _fmt(value: float) -> str:
    return f"{value:g}"


def _band_text(edges: tuple[float, float, float], unit: str) -> str:
    return (
        f"low below {_fmt(edges[0])} {unit}, medium from {_fmt(edges[0])}, "
        f"high from {_fmt(edges[1])}, critical from {_fmt(edges[2])}"
    )


def _next_edge(value: float, edges: tuple[float, float, float], unit: str) -> str:
    for edge, name in zip(edges, ("medium", "high", "critical"), strict=True):
        if value < edge:
            return f"Reaches {name} at {_fmt(edge)} {unit}."
    return "Already at the highest duration band."


def _bump(
    base: InsightSeverity, *, applies: bool, cap: InsightSeverity, reason: str
) -> tuple[InsightSeverity, list[str]]:
    """Raise by one level when a context signal applies, never past ``cap``."""

    if not applies:
        return base, []
    if ORDER.index(base) >= ORDER.index(cap):
        return base, [f"{reason}: no change (a context signal never raises past {cap.value})."]
    raised = _clamp(ORDER.index(base) + 1)
    return raised, [f"{reason}: raised one level to {raised.value}."]


OVERDUE_FOLLOW_UP_EDGES = (2.0, 7.0, 14.0)
OVERDUE_TASK_EDGES = (3.0, 7.0, 14.0)
STALLED_RATIO_EDGES = (1.5, 2.5, 4.0)
INQUIRY_RATIO_EDGES = (1.5, 3.0, 6.0)
APPROVAL_RATIO_EDGES = (1.5, 3.0, 6.0)
LEAD_AGE_EDGES = (3.0, 7.0, 14.0)
CONCENTRATION_EDGES = (0.5, 0.75, 1.01)


def overdue_follow_up(days_overdue: float, priority: str | None) -> SeverityDecision:
    base = _band(days_overdue, OVERDUE_FOLLOW_UP_EDGES)
    severity, notes = _bump(
        base,
        applies=(priority or "").lower() in ELEVATED_PRIORITIES,
        cap=InsightSeverity.high,
        reason=f"Task priority is {priority}",
    )
    return SeverityDecision(
        severity=severity,
        rule="follow_up_days_overdue",
        inputs={"days_overdue": days_overdue, "task_priority": priority},
        summary=(
            f"The follow-up task is {_fmt(days_overdue)} day(s) overdue "
            f"({base.value} band: {_band_text(OVERDUE_FOLLOW_UP_EDGES, 'days')})."
        ),
        base=base,
        adjustments=notes,
        escalates_when=(
            _next_edge(days_overdue, OVERDUE_FOLLOW_UP_EDGES, "days overdue")
            + " High or urgent task priority adds one level, never to critical."
        ),
        deescalates_when=(
            "Completing the task, or closing or archiving the opportunity, resolves it."
        ),
    )


def overdue_task(days_overdue: float, priority: str | None) -> SeverityDecision:
    base = _band(days_overdue, OVERDUE_TASK_EDGES)
    capped = InsightSeverity.high if ORDER.index(base) > ORDER.index(InsightSeverity.high) else base
    adjustments: list[str] = []
    if capped != base:
        adjustments.append("Tasks without an open opportunity are capped at high.")
    severity, notes = _bump(
        capped,
        applies=(priority or "").lower() in ELEVATED_PRIORITIES,
        cap=InsightSeverity.high,
        reason=f"Task priority is {priority}",
    )
    return SeverityDecision(
        severity=severity,
        rule="task_days_overdue",
        inputs={"days_overdue": days_overdue, "task_priority": priority},
        summary=(
            f"The task is {_fmt(days_overdue)} day(s) overdue "
            f"({base.value} band: {_band_text(OVERDUE_TASK_EDGES, 'days')})."
        ),
        base=base,
        adjustments=[*adjustments, *notes],
        escalates_when=(
            _next_edge(days_overdue, OVERDUE_TASK_EDGES, "days overdue")
            + " Capped at high: an incomplete task alone is not a critical business failure."
        ),
        deescalates_when="Completing the task resolves it.",
    )


def stalled_opportunity(inactive_days: float, threshold_days: int, stage: str) -> SeverityDecision:
    ratio = inactive_days / threshold_days if threshold_days else 0.0
    base = _band(ratio, STALLED_RATIO_EDGES)
    severity, notes = _bump(
        base,
        applies=stage.casefold() in LATE_STAGES,
        cap=InsightSeverity.high,
        reason=f"The opportunity is in the late stage '{stage}'",
    )
    return SeverityDecision(
        severity=severity,
        rule="stalled_threshold_multiple",
        inputs={
            "inactive_days": inactive_days,
            "threshold_days": threshold_days,
            "threshold_multiple": round(ratio, 2),
            "stage": stage,
        },
        summary=(
            f"No recorded activity for {_fmt(inactive_days)} day(s), {ratio:.1f}x the "
            f"{threshold_days}-day threshold ({base.value} band: "
            f"{_band_text(STALLED_RATIO_EDGES, 'x the threshold')})."
        ),
        base=base,
        adjustments=notes,
        escalates_when=(
            _next_edge(ratio, STALLED_RATIO_EDGES, "x the threshold")
            + " A late pipeline stage adds one level, never to critical."
        ),
        deescalates_when=(
            "Any recorded opportunity update or interaction resets inactivity; raising the "
            "threshold lowers the multiple."
        ),
    )


def unassigned_lead(age_days: float, status: str) -> SeverityDecision:
    base = _band(age_days, LEAD_AGE_EDGES)
    capped = InsightSeverity.high if ORDER.index(base) > ORDER.index(InsightSeverity.high) else base
    adjustments: list[str] = []
    if capped != base:
        adjustments.append("Lead ownership findings are capped at high.")
    severity, notes = _bump(
        capped,
        applies=status == "qualified",
        cap=InsightSeverity.high,
        reason="The lead is qualified",
    )
    return SeverityDecision(
        severity=severity,
        rule="lead_days_unassigned",
        inputs={"lead_age_days": age_days, "lead_status": status},
        summary=(
            f"The active lead has had no owner for {_fmt(age_days)} day(s) since it was created "
            f"({base.value} band: {_band_text(LEAD_AGE_EDGES, 'days')})."
        ),
        base=base,
        adjustments=[*adjustments, *notes],
        escalates_when=(
            _next_edge(age_days, LEAD_AGE_EDGES, "days without an owner")
            + " A qualified lead adds one level. Capped at high."
        ),
        deescalates_when=(
            "Assigning an owner, or moving the lead to a terminal status, resolves it."
        ),
    )


def unresolved_inquiry(waiting_hours: float, threshold_hours: int) -> SeverityDecision:
    ratio = waiting_hours / threshold_hours if threshold_hours else 0.0
    base = _band(ratio, INQUIRY_RATIO_EDGES)
    return SeverityDecision(
        severity=base,
        rule="inquiry_threshold_multiple",
        inputs={
            "waiting_hours": waiting_hours,
            "threshold_hours": threshold_hours,
            "threshold_multiple": round(ratio, 2),
        },
        summary=(
            f"The latest customer message has waited {_fmt(waiting_hours)} hour(s), "
            f"{ratio:.1f}x the {threshold_hours}-hour response threshold "
            f"({base.value} band: {_band_text(INQUIRY_RATIO_EDGES, 'x the threshold')})."
        ),
        base=base,
        escalates_when=_next_edge(ratio, INQUIRY_RATIO_EDGES, "x the threshold"),
        deescalates_when=(
            "A staff reply after the customer's latest message, or closing the conversation, "
            "resolves it."
        ),
    )


def approval_wait(waiting_hours: float, threshold_hours: int) -> SeverityDecision:
    ratio = waiting_hours / threshold_hours if threshold_hours else 0.0
    base = _band(ratio, APPROVAL_RATIO_EDGES)
    capped = InsightSeverity.high if ORDER.index(base) > ORDER.index(InsightSeverity.high) else base
    return SeverityDecision(
        severity=capped,
        rule="approval_threshold_multiple",
        inputs={
            "waiting_hours": waiting_hours,
            "threshold_hours": threshold_hours,
            "threshold_multiple": round(ratio, 2),
        },
        summary=(
            f"The approval has been pending {_fmt(waiting_hours)} hour(s), {ratio:.1f}x the "
            f"{threshold_hours}-hour threshold ({base.value} band: "
            f"{_band_text(APPROVAL_RATIO_EDGES, 'x the threshold')})."
        ),
        base=base,
        adjustments=(
            ["A pending approval is a queue delay and is capped at high."] if capped != base else []
        ),
        escalates_when=(
            _next_edge(ratio, APPROVAL_RATIO_EDGES, "x the threshold")
            + " Capped at high: a queued approval is a delay, not a failure."
        ),
        deescalates_when="Approving or rejecting the request resolves it.",
    )


def workflow_failure(status: str, attempts: int, days_since_update: float) -> SeverityDecision:
    needs_attention = status == "needs_attention"
    base = InsightSeverity.high if needs_attention else InsightSeverity.medium
    index = ORDER.index(base)
    adjustments: list[str] = []
    exhausted = attempts >= RETRY_EXHAUSTED_ATTEMPTS
    if exhausted:
        index += 1
        adjustments.append(f"{attempts} attempts recorded (retries exhausted): raised one level.")
    severity = _clamp(index)
    return SeverityDecision(
        severity=severity,
        rule="workflow_failure_consequence",
        inputs={
            "run_status": status,
            "attempt_count": attempts,
            "days_since_update": days_since_update,
        },
        summary=(
            f"The execution is recorded as {status.replace('_', ' ')} after {attempts} "
            f"attempt(s); the base level for this status is {base.value}."
        ),
        base=base,
        adjustments=adjustments,
        escalates_when=(
            "Critical requires a run that needs attention and has exhausted its "
            f"{RETRY_EXHAUSTED_ATTEMPTS} attempts."
        ),
        deescalates_when=(
            "Age never lowers an unresolved failure; resolved when the run leaves the failed "
            "or needs-attention status."
        ),
    )


def pipeline_concentration(share: float, threshold: float) -> SeverityDecision:
    base = _band(share, CONCENTRATION_EDGES)
    return SeverityDecision(
        severity=base,
        rule="pipeline_share_bands",
        inputs={"share": round(share, 4), "threshold": threshold},
        summary=(
            f"One customer holds {share:.0%} of the open pipeline in this currency "
            f"(configured threshold {threshold:.0%}; low below 50%, medium from 50%, "
            "high from 75%)."
        ),
        base=base,
        escalates_when="Reaches high when the customer's share reaches 75%.",
        deescalates_when=(
            "Falls as other customers' open opportunities grow or this customer's close; "
            "resolved below the configured threshold."
        ),
    )
