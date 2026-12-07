"""Deterministic business journeys composed from tenant-scoped stored records."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domains.analytics.service import snapshot
from app.domains.assistant.calculations import (
    pipeline_totals,
    prioritize_opportunities,
    workflow_failure_summary,
)
from app.domains.assistant.entity_resolution import EntityMatch, resolve_entity
from app.domains.assistant.operations import ProposalDraft, prepare_operation
from app.domains.assistant.routing import Intent
from app.domains.assistant.tools_types import Record
from app.domains.automation.models import WorkflowRun, WorkflowTask
from app.domains.crm.models import Lead, Opportunity
from app.domains.crm.profile import customer_profile


def _json(value: Any) -> Any:
    if isinstance(value, (uuid.UUID, datetime)):
        return str(value)
    if isinstance(value, list):
        return [_json(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json(item) for key, item in value.items()}
    return value


def entity_result(match: EntityMatch) -> tuple[dict[str, Any], list[Record]]:
    payload: dict[str, Any] = {
        "kind": match.kind,
        "query": match.label,
        "resolved": match.id is not None,
        "confidence": match.confidence,
        "candidates": list(match.candidates),
    }
    records = (
        [
            {
                "record_type": match.kind,
                "record_id": str(match.id),
                "title": match.label,
                "excerpt": match.confidence,
            }
        ]
        if match.id is not None
        else [
            {
                "record_type": match.kind,
                "title": item["label"],
                "excerpt": "candidate",
                "record_id": item["id"],
            }
            for item in match.candidates
        ]
    )
    return payload, records


def customer_summary(
    db: Session, organization_id: uuid.UUID, *, kind: str, query: str
) -> tuple[dict[str, Any], list[Record], str | None]:
    match = resolve_entity(db, organization_id, kind, query)
    if match.id is None:
        if match.ambiguous:
            return (
                {
                    "summary": f"I found more than one {kind} matching {query!r}. Choose one.",
                    "candidates": list(match.candidates),
                    "clarification": True,
                },
                entity_result(match)[1],
                None,
            )
        return (
            {
                "summary": f"No {kind} named {query!r} is stored in this workspace.",
                "clarification": True,
            },
            [],
            None,
        )
    ids = {
        "company": (match.id, None, None),
        "contact": (None, match.id, None),
        "lead": (None, None, match.id),
    }
    company_id, contact_id, lead_id = ids.get(kind, (None, None, None))
    profile = customer_profile(
        db, organization_id, company_id=company_id, contact_id=contact_id, lead_id=lead_id
    )
    profile = _json(profile)
    records: list[Record] = [
        {
            "record_type": kind,
            "record_id": str(match.id),
            "title": match.label,
            "excerpt": "customer profile",
        }
    ]
    for key, record_type in (
        ("companies", "company"),
        ("contacts", "contact"),
        ("leads", "lead"),
        ("opportunities", "opportunity"),
        ("tasks", "task"),
        ("inquiries", "inquiry"),
        ("conversations", "conversation"),
    ):
        rows = profile.get(key)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict) and row.get("id"):
                records.append(
                    {
                        "record_type": record_type,
                        "record_id": str(row["id"]),
                        "title": str(row.get("title") or row.get("subject") or record_type),
                        "excerpt": str(
                            row.get("detail")
                            or row.get("stage")
                            or row.get("status")
                            or "stored record"
                        ),
                    }
                )
    return {"customer_summary": profile, "summary": _summary_text(profile)}, records[:25], None


def _summary_text(profile: dict[str, Any]) -> str:
    subject = profile.get("subject") or {}
    title = subject.get("title") if isinstance(subject, dict) else "Customer"
    counts = {key: len(value) for key, value in profile.items() if isinstance(value, list)}
    summary = (
        f"Customer summary for {title}. Stored related records: "
        f"{counts.get('leads', 0)} leads, {counts.get('opportunities', 0)} opportunities, "
        f"{counts.get('tasks', 0)} tasks, and {counts.get('activity', 0)} activity items."
    )
    lines = []
    for field, label in (
        ("inquiries", "Inquiry"),
        ("opportunities", "Opportunity"),
        ("tasks", "Task"),
    ):
        for item in profile.get(field, [])[:3]:
            name = item.get("title")
            if name:
                state = item.get("status") or item.get("stage")
                lines.append(f"- {label}: {name}" + (f" ({state})" if state else ""))
    return "\n".join([summary, *lines])


def sales_priorities(
    db: Session, organization_id: uuid.UUID, *, limit: int
) -> tuple[dict[str, Any], list[Record]]:
    opportunities = list(
        db.scalars(
            select(Opportunity)
            .where(
                Opportunity.organization_id == organization_id, Opportunity.archived_at.is_(None)
            )
            .order_by(Opportunity.updated_at.desc())
            .limit(50)
        ).all()
    )
    tasks = list(
        db.scalars(
            select(WorkflowTask)
            .where(WorkflowTask.organization_id == organization_id, WorkflowTask.status == "open")
            .limit(100)
        ).all()
    )
    now = datetime.now(UTC)
    opp_rows = [
        {
            "id": row.id,
            "title": row.title,
            "stage": row.stage,
            "value": row.value,
            "currency": row.currency,
            "probability": row.probability,
            "expected_close_date": row.expected_close_date,
            "owner_user_id": row.owner_user_id,
        }
        for row in opportunities
    ]
    task_rows = [
        {
            "id": row.id,
            "opportunity_id": row.opportunity_id,
            "due_at": row.due_at,
            "overdue": row.due_at is not None and row.due_at < now,
        }
        for row in tasks
    ]
    ranked = prioritize_opportunities(opp_rows, task_rows, now=now)["opportunities"][:limit]
    payload = {
        "priorities": ranked,
        "total": len(ranked),
        "calculation": "opportunity_priority",
        "summary": (
            "Sales opportunities ranked by explainable value, close-date, probability, "
            "and overdue-task signals."
        ),
    }
    records = [
        {
            "record_type": "opportunity",
            "record_id": str(row["id"]),
            "title": str(row["title"]),
            "excerpt": "; ".join(row["reasons"]),
        }
        for row in ranked
    ]
    return payload, records


def analytics(
    db: Session, organization_id: uuid.UUID, *, days: int
) -> tuple[dict[str, Any], list[Record]]:
    data = _json(snapshot(db, organization_id, days=days))
    opportunities = list(
        db.scalars(
            select(Opportunity).where(
                Opportunity.organization_id == organization_id, Opportunity.archived_at.is_(None)
            )
        ).all()
    )
    opp_rows = [
        {"stage": row.stage, "value": row.value, "currency": row.currency} for row in opportunities
    ]
    data["pipeline_totals"] = pipeline_totals(opp_rows)
    data["calculation_provenance"] = {
        "method": "deterministic",
        "inputs": "stored CRM and automation records",
        "days": days,
    }
    stored = int(
        db.scalar(
            select(func.count(Opportunity.id)).where(Opportunity.organization_id == organization_id)
        )
        or 0
    )
    coverage = _pipeline_coverage(stored, opp_rows)
    data["pipeline_coverage"] = coverage
    record = {
        "record_type": "calculation",
        "record_id": str(organization_id),
        "title": "Business analytics",
        "excerpt": f"{len(opportunities)} opportunities; {days}-day window",
    }
    summary = f"Business analytics for the last {days} days. {_pipeline_sentence(coverage)}"
    return {"analytics": data, "summary": summary}, [record]


def _pipeline_coverage(stored: int, eligible_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Describe which stored opportunities the pipeline totals could use."""
    eligible = len(eligible_rows)
    without_value = sum(1 for row in eligible_rows if row["value"] is None)
    zero_value = sum(1 for row in eligible_rows if row["value"] is not None and row["value"] == 0)
    if stored == 0:
        state = "empty"
    elif eligible == 0:
        state = "no_eligible"
    elif without_value == eligible:
        state = "no_values"
    elif zero_value == eligible - without_value:
        state = "zero_value"
    else:
        state = "valued"
    return {
        "state": state,
        "stored": stored,
        "eligible": eligible,
        "excluded_archived": stored - eligible,
        "without_value": without_value,
        "zero_value": zero_value,
    }


def _pipeline_sentence(coverage: dict[str, Any]) -> str:
    state = coverage["state"]
    if state == "empty":
        return (
            "No eligible pipeline opportunities were found. This workspace has no stored "
            "opportunities, so there are no pipeline totals to report."
        )
    if state == "no_eligible":
        return (
            "No eligible pipeline opportunities were found. "
            f"{_count(coverage['stored'], 'stored opportunity')} "
            f"{'is' if coverage['stored'] == 1 else 'are'} archived and excluded from "
            "pipeline totals."
        )
    eligible = _count(coverage["eligible"], "eligible opportunity")
    if state == "no_values":
        return (
            f"{eligible} {'has' if coverage['eligible'] == 1 else 'have'} no recorded value, "
            "so stage counts are shown without pipeline amounts."
        )
    parts = ["Pipeline totals are separated by stage and currency."]
    if state == "zero_value":
        parts.append(
            "Every valued eligible opportunity is recorded at zero, so the amounts are zero."
        )
    if coverage["without_value"]:
        parts.append(
            "Counted by stage but excluded from the amounts because no value is recorded: "
            f"{_count(coverage['without_value'], 'eligible opportunity')}."
        )
    if coverage["excluded_archived"]:
        parts.append(
            "Excluded from pipeline totals: "
            f"{_count(coverage['excluded_archived'], 'archived opportunity')}."
        )
    return " ".join(parts)


def _count(value: int, noun: str) -> str:
    if value == 1:
        return f"1 {noun}"
    plural = noun[:-1] + "ies" if noun.endswith("y") else noun + "s"
    return f"{value} {plural}"


def workflow_investigation(
    db: Session, organization_id: uuid.UUID, *, query: str, days: int, limit: int
) -> tuple[dict[str, Any], list[Record]]:
    since = datetime.now(UTC) - timedelta(days=days)
    statement = (
        select(WorkflowRun)
        .where(
            WorkflowRun.organization_id == organization_id,
            WorkflowRun.created_at >= since,
            WorkflowRun.status.in_(("failed", "needs_attention")),
        )
        .order_by(WorkflowRun.created_at.desc())
        .limit(limit)
    )
    rows = list(db.scalars(statement).all())
    if query:
        folded = query.casefold()
        rows = [
            row
            for row in rows
            if folded in str(row.kind).casefold() or folded in str(row.last_error or "").casefold()
        ]
    failures = []
    records = []
    for row in rows:
        payload = row.payload if isinstance(row.payload, dict) else {}
        steps_value = payload.get("steps")
        steps = steps_value if isinstance(steps_value, list) else []
        failed_steps = [
            step for step in steps if isinstance(step, dict) and step.get("status") == "failed"
        ]
        cause = (
            row.last_error
            or (failed_steps[-1].get("error") if failed_steps else None)
            or "No failure detail stored"
        )
        failures.append(
            {
                "id": str(row.id),
                "kind": str(row.kind),
                "status": str(row.status),
                "created_at": str(row.created_at),
                "failure_cause": cause,
                "failed_steps": failed_steps[:5],
                "attempt_count": row.attempt_count,
            }
        )
        records.append(
            {
                "record_type": "workflow_run",
                "record_id": str(row.id),
                "title": str(row.kind),
                "excerpt": str(cause)[:400],
            }
        )
    calculation = workflow_failure_summary(failures)
    if failures:
        summary = (
            f"I found {len(failures)} failed workflow run(s). The stored failure causes are "
            "shown below; no unverified root cause was inferred."
        )
    else:
        summary = "No failed or needs-attention workflow runs were found in the requested period."
    return {"workflow_failures": failures, "calculation": calculation, "summary": summary}, records


def follow_up_proposals(
    db: Session, organization_id: uuid.UUID, *, limit: int, min_value: float
) -> tuple[dict[str, Any], list[Record], list[ProposalDraft]]:
    rows = list(
        db.scalars(
            select(Opportunity)
            .where(
                Opportunity.organization_id == organization_id,
                Opportunity.archived_at.is_(None),
                Opportunity.value >= min_value,
            )
            .order_by(Opportunity.value.desc())
            .limit(limit)
        ).all()
    )
    drafts: list[ProposalDraft] = []
    records: list[Record] = []
    for row in rows:
        if row.lead_id is None:
            continue
        lead = db.scalar(
            select(Lead).where(
                Lead.id == row.lead_id,
                Lead.organization_id == organization_id,
                Lead.archived_at.is_(None),
            )
        )
        if lead is None:
            continue
        _read, draft = prepare_operation(
            db, organization_id, Intent.task, f"Create a follow-up task for {lead.title}", lead=lead
        )
        if draft is not None:
            drafts.append(draft)
            records.append(
                {
                    "record_type": "opportunity",
                    "record_id": str(row.id),
                    "title": row.title,
                    "excerpt": "approval-controlled follow-up proposal",
                }
            )
    proposals = [
        {
            "title": draft.title,
            "summary": draft.summary,
            "kind": draft.kind,
            "payload": draft.payload,
        }
        for draft in drafts
    ]
    return (
        {
            "proposals": proposals,
            "total": len(proposals),
            "summary": (
                f"Prepared {len(proposals)} approval-controlled follow-up task proposal(s). "
                "No task was created."
            ),
        },
        records,
        drafts,
    )
