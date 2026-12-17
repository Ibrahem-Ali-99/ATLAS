"""Business definitions of every detector and every configurable setting.

This is the single source for the rule text the interface shows and the detector matrix
documents. The detector functions in ``service`` implement exactly what is described here;
the tests pin both.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

DETECTOR_RECORD_LIMIT = 1000
"""The most records one detector evaluates per run. Worst cases are evaluated first."""


@dataclass(frozen=True)
class RuleDoc:
    label: str
    condition: str
    why_it_matters: str
    eligible: str
    excluded: str
    time_semantics: str
    evidence: str
    resolution: str
    settings: tuple[str, ...]
    identity: str
    limitation: str = ""


@dataclass(frozen=True)
class SettingDef:
    key: str
    label: str
    description: str
    unit: str
    default: Any
    minimum: float | None
    maximum: float | None
    detectors: tuple[str, ...]
    choices: tuple[str, ...] = ()


RULES: dict[str, RuleDoc] = {
    "overdue_opportunity_follow_up": RuleDoc(
        label="Overdue follow-up on an open opportunity",
        condition="An incomplete task linked to an open opportunity is past its due time.",
        why_it_matters=(
            "A promised follow-up on live pipeline has not happened, so the customer may "
            "be waiting."
        ),
        eligible=(
            "Tasks that are not completed, have a due time in the past by at least the "
            "grace period, and are linked to a non-archived opportunity that is not won "
            "or lost."
        ),
        excluded=(
            "Completed tasks, tasks without a due time, tasks inside the grace period, and "
            "tasks linked to won, lost or archived opportunities."
        ),
        time_semantics="Days between the task's due time and now.",
        evidence="The task and the opportunity it belongs to, as stored.",
        resolution=(
            "The task is completed, the opportunity is closed or archived, or the task is "
            "no longer past due."
        ),
        settings=("follow_up_inactivity_days",),
        identity="One finding per task.",
    ),
    "stalled_opportunity": RuleDoc(
        label="Stalled open opportunity",
        condition=(
            "An open opportunity has had no recorded update or interaction for longer than "
            "the stalled threshold."
        ),
        why_it_matters=(
            "Open pipeline with no recorded movement is where deals quietly go cold. Missing "
            "records are not proof that nobody spoke."
        ),
        eligible=(
            "Non-archived opportunities that are not won or lost, whose latest opportunity "
            "update or latest interaction on the linked lead is older than the threshold."
        ),
        excluded="Won, lost and archived opportunities.",
        time_semantics=(
            "Days since the later of the opportunity's last update and the latest "
            "interaction recorded on its lead."
        ),
        evidence="The opportunity and the last recorded interaction time.",
        resolution="A recorded update or interaction, or the opportunity being closed or archived.",
        settings=("stalled_opportunity_days",),
        identity="One finding per opportunity.",
    ),
    "unassigned_lead": RuleDoc(
        label="Active lead without an owner",
        condition="An active lead has no assigned owner.",
        why_it_matters="Nobody is accountable for responding to this lead.",
        eligible=(
            "Operational, non-archived leads with status new, contacted or qualified and no "
            "owner. This is the same definition as the Overview and Analytics."
        ),
        excluded=(
            "Won, lost and unqualified leads, archived leads, and demo or evaluation records."
        ),
        time_semantics="Days since the lead was created.",
        evidence="The lead and its status and source.",
        resolution="An owner is assigned, or the lead leaves the active statuses.",
        settings=(),
        identity="One finding per lead.",
    ),
    "unresolved_customer_inquiry": RuleDoc(
        label="Customer message awaiting a reply",
        condition=(
            "An open or pending conversation has an incoming message newer than its latest "
            "staff reply, and has waited longer than the response threshold."
        ),
        why_it_matters="A customer wrote in and has not heard back.",
        eligible="Non-archived open or pending Inbox conversations with an incoming message.",
        excluded=(
            "Closed conversations, and conversations whose latest staff reply is newer than "
            "the latest incoming message."
        ),
        time_semantics="Hours since the latest incoming message.",
        evidence="The conversation with the latest incoming and staff-reply times.",
        resolution="A staff reply is recorded after the latest incoming message, or it is closed.",
        settings=("inquiry_response_hours",),
        identity="One finding per conversation.",
    ),
    "workflow_failure": RuleDoc(
        label="Failed automation run",
        condition="A workflow or Automation Studio run is recorded as failed or needing attention.",
        why_it_matters="An automated step did not complete and may need a person.",
        eligible=(
            "Legacy workflow runs and Automation Studio runs that are failed or need attention."
        ),
        excluded="Runs that succeeded or are still in progress.",
        time_semantics="Days since the run record last changed.",
        evidence="The run, its recorded error, attempt count and failed steps.",
        resolution="The run leaves the failed and needs-attention statuses.",
        settings=(),
        identity="One finding per run.",
    ),
    "approval_bottleneck": RuleDoc(
        label="Approval waiting too long",
        condition="A pending approval has waited longer than the approval threshold.",
        why_it_matters="Work that needs a decision is blocked.",
        eligible="Approvals with status pending.",
        excluded="Approved, rejected, expired and cancelled approvals.",
        time_semantics="Hours since the approval was requested.",
        evidence="The approval, its action type and the records it references.",
        resolution="The approval is decided or expires.",
        settings=("approval_wait_hours",),
        identity="One finding per approval.",
    ),
    "pipeline_concentration": RuleDoc(
        label="Pipeline concentrated in one customer",
        condition=(
            "One customer holds at least the configured share of the open pipeline in a "
            "single currency."
        ),
        why_it_matters="Pipeline that depends on one customer is exposed if that customer pauses.",
        eligible=(
            "Open opportunities with a customer and a positive value, in a currency with at "
            "least three such opportunities across at least two customers."
        ),
        excluded=(
            "Won, lost and archived opportunities, opportunities without a customer or value, "
            "and currencies with too few opportunities for a share to mean anything."
        ),
        time_semantics="A snapshot of the current open pipeline.",
        evidence="The customer and the opportunities that make up its share.",
        resolution="The customer's share falls below the threshold, or the pipeline changes.",
        settings=("pipeline_concentration_threshold",),
        identity="One finding per customer and currency.",
        limitation="Currencies are never summed or compared across each other.",
    ),
    "overdue_operational_task": RuleDoc(
        label="Overdue task without an open opportunity",
        condition="An incomplete task is past due and is not covered by the opportunity detector.",
        why_it_matters="Internal work is late and may be blocking something.",
        eligible=(
            "Tasks that are not completed, are past due by at least the grace period, and are "
            "not linked to an open, non-archived opportunity."
        ),
        excluded="Completed tasks, tasks without a due time, and tasks inside the grace period.",
        time_semantics="Days between the task's due time and now.",
        evidence="The task, its priority and assignee.",
        resolution="The task is completed or is no longer past due.",
        settings=("follow_up_inactivity_days",),
        identity="One finding per task.",
    ),
}

SETTINGS: tuple[SettingDef, ...] = (
    SettingDef(
        key="follow_up_inactivity_days",
        label="Overdue task grace period",
        description=(
            "Tasks become findings only after they are this many days past due. Applies to "
            "both overdue-task detectors so no overdue task falls between them. Set 0 to "
            "report as soon as a task is past due."
        ),
        unit="days",
        default=1,
        minimum=0,
        maximum=365,
        detectors=("overdue_opportunity_follow_up", "overdue_operational_task"),
    ),
    SettingDef(
        key="stalled_opportunity_days",
        label="Stalled opportunity threshold",
        description=(
            "An open opportunity is stalled after this many days without recorded activity."
        ),
        unit="days",
        default=14,
        minimum=1,
        maximum=365,
        detectors=("stalled_opportunity",),
    ),
    SettingDef(
        key="inquiry_response_hours",
        label="Customer response threshold",
        description="A customer message waiting longer than this without a staff reply is flagged.",
        unit="hours",
        default=24,
        minimum=1,
        maximum=720,
        detectors=("unresolved_customer_inquiry",),
    ),
    SettingDef(
        key="approval_wait_hours",
        label="Approval waiting threshold",
        description="A pending approval waiting longer than this is flagged.",
        unit="hours",
        default=24,
        minimum=1,
        maximum=720,
        detectors=("approval_bottleneck",),
    ),
    SettingDef(
        key="pipeline_concentration_threshold",
        label="Pipeline concentration share",
        description=(
            "A customer holding at least this share of one currency's open pipeline is flagged."
        ),
        unit="share (0.1 to 1.0)",
        default=0.5,
        minimum=0.1,
        maximum=1,
        detectors=("pipeline_concentration",),
    ),
    SettingDef(
        key="minimum_severity",
        label="Minimum severity to record",
        description=(
            "Findings below this severity are not recorded. A recorded finding that later "
            "falls below it is resolved with that reason."
        ),
        unit="severity",
        default="low",
        minimum=None,
        maximum=None,
        detectors=tuple(RULES),
        choices=("low", "medium", "high", "critical"),
    ),
)
SETTING_BY_KEY = {item.key: item for item in SETTINGS}
