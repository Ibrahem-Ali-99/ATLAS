"""Populate the isolated CRM/Inbox review database with real execution history.

Uses only supported API operations and workflow dispatch against the review API
(see var/experience-recovery/review.env). Does not reset CRM or Inbox seed data.
"""

# ruff: noqa: E501

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.domains.agents.models import AgentRun, RunStatus
from app.domains.approvals.models import Approval
from app.domains.automation.models import WorkflowKind, WorkflowRun, WorkflowStatus
from app.domains.automation.workflows import dispatch_workflow
from app.scripts.prepare_summit_recording_workspace import (
    _companies,
    _complete_workflow,
    _leads_for_company,
    _ok,
)
from app.scripts.review_client import (
    _REPO_ROOT,
    load_review_env,
    open_review_session,
    review_api_base,
)

EVIDENCE_PATH = _REPO_ROOT / "var" / "experience-recovery" / "execution-population-evidence.json"
_DEFAULT_ENV = _REPO_ROOT / "var" / "experience-recovery" / "review.env"


def _slug(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _create_definition(
    client: httpx.Client,
    org_id: str,
    headers: dict[str, str],
    *,
    name: str,
    definition: dict[str, Any],
) -> dict[str, Any]:
    created = client.post(
        f"/api/v1/organizations/{org_id}/workflow-definitions",
        headers=headers,
        json={
            "name": name,
            "slug": _slug(name.casefold().replace(" ", "-")),
            "definition": definition,
        },
    )
    created.raise_for_status()
    workflow = created.json()
    activate = client.post(
        f"/api/v1/organizations/{org_id}/workflow-definitions/{workflow['id']}/activate",
        headers=headers,
    )
    if activate.status_code >= 400:
        pass
    return dict(workflow)


def _pick_lead(
    client: httpx.Client, org_id: str, headers: dict[str, str], *, skip_lead_ids: set[str]
) -> dict[str, Any] | None:
    companies = _companies(client, org_id, headers)
    for company in companies:
        name = str(company.get("name") or "")
        if any(marker in name.casefold() for marker in ("n8n", "rvw", "debug", "qual")):
            continue
        leads = _leads_for_company(client, org_id, headers, company["id"])
        for lead in leads:
            if lead["id"] not in skip_lead_ids:
                return lead
    return None


def _queue_run(
    client: httpx.Client,
    org_id: str,
    headers: dict[str, str],
    workflow_id: str,
    lead_id: str,
    *,
    dry_run: bool = False,
) -> str:
    payload: dict[str, Any] = {
        "lead_id": lead_id,
        "request_id": str(uuid.uuid4()),
        "confirm_repeat": True,
    }
    if dry_run:
        payload["dry_run"] = True
    queued = client.post(
        f"/api/v1/organizations/{org_id}/workflow-definitions/{workflow_id}/runs",
        headers=headers,
        json=payload,
    )
    queued.raise_for_status()
    return str(queued.json()["id"])


def _dispatch(org_id: str, run_id: str) -> None:
    get_settings.cache_clear()
    db = SessionLocal()
    try:
        dispatch_workflow(db, uuid.UUID(org_id), uuid.UUID(run_id))
    finally:
        db.close()


def _run_detail(
    client: httpx.Client,
    org_id: str,
    headers: dict[str, str],
    workflow_id: str,
    run_id: str,
) -> dict[str, Any]:
    history = client.get(
        f"/api/v1/organizations/{org_id}/workflow-definitions/{workflow_id}/runs",
        headers=headers,
    )
    history.raise_for_status()
    runs = history.json() if isinstance(history.json(), list) else history.json().get("items") or []
    return next((item for item in runs if item.get("id") == run_id), {"id": run_id})


def _successful_follow_up_runs(
    client: httpx.Client, org_id: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    workflow = _create_definition(
        client,
        org_id,
        headers,
        name="Review follow-up tasks",
        definition={
            "trigger": "lead_created",
            "condition_mode": "any",
            "conditions": [],
            "actions": [
                {
                    "type": "create_task",
                    "title": "Confirm service requirements",
                    "priority": "normal",
                    "due_in_hours": 48,
                },
                {
                    "type": "create_task",
                    "title": "Schedule warehouse walkthrough",
                    "priority": "high",
                    "due_in_hours": 72,
                },
            ],
        },
    )
    used: set[str] = set()
    outcomes: list[dict[str, Any]] = []
    for _ in range(2):
        lead = _pick_lead(client, org_id, headers, skip_lead_ids=used)
        if lead is None:
            break
        used.add(lead["id"])
        run_id = _queue_run(client, org_id, headers, workflow["id"], lead["id"])
        _dispatch(org_id, run_id)
        run = _run_detail(client, org_id, headers, workflow["id"], run_id)
        outcomes.append({"workflow_id": workflow["id"], "lead_id": lead["id"], "run": run})
    return outcomes


def _failed_follow_up_run(
    client: httpx.Client,
    org_id: str,
    headers: dict[str, str],
    *,
    skip_lead_ids: set[str],
) -> dict[str, Any]:
    workflow = _create_definition(
        client,
        org_id,
        headers,
        name="Review missing lead guard",
        definition={
            "trigger": "lead_created",
            "conditions": [],
            "actions": [
                {
                    "type": "create_task",
                    "title": "Follow up after archival edge case",
                    "priority": "normal",
                    "due_in_hours": 24,
                }
            ],
        },
    )
    lead = _pick_lead(client, org_id, headers, skip_lead_ids=skip_lead_ids)
    if lead is None:
        raise RuntimeError("No lead available for failed workflow run")
    run_id = _queue_run(client, org_id, headers, workflow["id"], lead["id"])
    deleted = client.delete(
        f"/api/v1/organizations/{org_id}/leads/{lead['id']}",
        headers=headers,
    )
    deleted.raise_for_status()
    _dispatch(org_id, run_id)
    run = _run_detail(client, org_id, headers, workflow["id"], run_id)
    return {"workflow_id": workflow["id"], "lead_id": lead["id"], "run": run}


def _approval_gated_workflow(
    client: httpx.Client,
    org_id: str,
    headers: dict[str, str],
    *,
    skip_lead_ids: set[str],
) -> dict[str, Any]:
    workflow = _create_definition(
        client,
        org_id,
        headers,
        name="Review gated follow-up",
        definition={
            "trigger": "lead_created",
            "conditions": [],
            "actions": [
                {
                    "type": "require_approval",
                    "note": "Confirm outbound follow-up before creating the task",
                },
                {
                    "type": "create_task",
                    "title": "Send renewal packet after approval",
                    "priority": "normal",
                    "due_in_hours": 24,
                },
            ],
        },
    )
    lead = _pick_lead(client, org_id, headers, skip_lead_ids=skip_lead_ids)
    if lead is None:
        raise RuntimeError("No lead available for approval-gated workflow")
    run_id = _queue_run(client, org_id, headers, workflow["id"], lead["id"])
    _dispatch(org_id, run_id)
    awaiting = _run_detail(client, org_id, headers, workflow["id"], run_id)
    review = client.post(
        f"/api/v1/organizations/{org_id}/workflow-definitions/{workflow['id']}/runs/{run_id}/review",
        headers=headers,
        json={"decision": "approve"},
    )
    review.raise_for_status()
    _dispatch(org_id, run_id)
    completed = _run_detail(client, org_id, headers, workflow["id"], run_id)
    return {
        "workflow_id": workflow["id"],
        "lead_id": lead["id"],
        "awaiting": awaiting,
        "completed": completed,
    }


def _lead_processing_run(
    client: httpx.Client, org_id: str, headers: dict[str, str], user_id: str
) -> dict[str, Any]:
    companies = _companies(client, org_id, headers)
    company = next(
        (
            row
            for row in companies
            if not any(
                marker in str(row.get("name") or "").casefold()
                for marker in ("n8n", "rvw", "debug", "qual")
            )
        ),
        companies[0],
    )
    contacts = client.get(
        f"/api/v1/organizations/{org_id}/contacts?page=1&page_size=100&company_id={company['id']}",
        headers=headers,
    )
    contacts.raise_for_status()
    contact_items = contacts.json().get("items") or []
    payload: dict[str, Any] = {
        "title": f"Review intake {uuid.uuid4().hex[:6]}",
        "status": "new",
        "source": "review_execution_prep",
        "owner_user_id": user_id,
        "company_id": company["id"],
    }
    if contact_items:
        payload["contact_id"] = contact_items[0]["id"]
    created = client.post(
        f"/api/v1/organizations/{org_id}/leads",
        headers=headers,
        json=payload,
    )
    if not _ok(created):
        raise RuntimeError(f"Lead create failed: {created.status_code} {created.text[:240]}")
    lead_id = created.json()["id"]
    get_settings.cache_clear()
    db = SessionLocal()
    try:
        run = db.scalar(
            select(WorkflowRun).where(
                WorkflowRun.organization_id == uuid.UUID(org_id),
                WorkflowRun.lead_id == uuid.UUID(lead_id),
                WorkflowRun.kind == WorkflowKind.lead_processing,
            )
        )
        if run is None:
            raise RuntimeError("lead_processing workflow was not staged for the new lead")
        if run.status == WorkflowStatus.pending:
            dispatch_workflow(db, uuid.UUID(org_id), run.id)
        db.refresh(run)
        outcome = {
            "lead_id": lead_id,
            "run_id": str(run.id),
            "status": run.status.value,
            "last_error": run.last_error,
        }
    finally:
        db.close()
    return outcome


def _approve_and_resume_agent_run(
    client: httpx.Client, org_id: str, headers: dict[str, str], run_id: str
) -> dict[str, Any]:
    detail = client.get(
        f"/api/v1/organizations/{org_id}/agent-runs/{run_id}",
        headers=headers,
        timeout=180.0,
    )
    detail.raise_for_status()
    body = detail.json()
    run = body.get("run") or body
    approvals = body.get("approvals") or []
    decided: list[dict[str, Any]] = []
    for approval in approvals:
        if approval.get("status") != "pending":
            continue
        approved = client.post(
            f"/api/v1/organizations/{org_id}/approvals/{approval['id']}/approve",
            headers=headers,
            json={"note": "Approved during execution history preparation"},
        )
        decided.append(
            {
                "approval_id": approval["id"],
                "action_type": approval.get("action_type"),
                "approve_ok": _ok(approved),
            }
        )
    resumed = client.post(
        f"/api/v1/organizations/{org_id}/agent-runs/{run_id}/resume",
        headers=headers,
        timeout=180.0,
    )
    final = client.get(
        f"/api/v1/organizations/{org_id}/agent-runs/{run_id}",
        headers=headers,
        timeout=180.0,
    )
    final_body = final.json() if _ok(final) else {}
    final_run = final_body.get("run") or final_body
    return {
        "run_id": run_id,
        "status_before": run.get("status"),
        "status_after": final_run.get("status"),
        "decided": decided,
        "resume_ok": _ok(resumed),
    }


def _agent_runs(client: httpx.Client, org_id: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    inquiries = client.get(
        f"/api/v1/organizations/{org_id}/inquiries?page=1&page_size=20",
        headers=headers,
    )
    inquiries.raise_for_status()
    items = inquiries.json().get("items") or []
    outcomes: list[dict[str, Any]] = []
    completed = 0
    for inquiry in items[:5]:
        response = client.post(
            f"/api/v1/organizations/{org_id}/agent-runs",
            headers=headers,
            json={"inquiry_id": inquiry["id"]},
            timeout=180.0,
        )
        entry = {
            "inquiry_id": inquiry["id"],
            "subject": inquiry.get("subject"),
            "status_code": response.status_code,
        }
        if _ok(response):
            body = response.json()
            run = body.get("run") or body
            entry["run"] = run
            run_id = str(run["id"])
            if run.get("status") == RunStatus.awaiting_approval.value and completed < 2:
                entry["completion"] = _approve_and_resume_agent_run(client, org_id, headers, run_id)
                if entry["completion"].get("status_after") == RunStatus.completed.value:
                    completed += 1
        else:
            entry["detail"] = response.text[:300]
        outcomes.append(entry)
    return outcomes


def _calendar_approvals(
    client: httpx.Client, org_id: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    companies = _companies(client, org_id, headers)
    created: list[dict[str, Any]] = []
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(days=3)
    for index, company in enumerate(companies[:3]):
        leads = _leads_for_company(client, org_id, headers, company["id"])
        if not leads:
            continue
        lead = leads[0]
        slot_start = start + timedelta(hours=index * 3)
        slot_end = slot_start + timedelta(minutes=30)
        response = client.post(
            f"/api/v1/organizations/{org_id}/calendar/requests",
            headers=headers,
            json={
                "lead_id": lead["id"],
                "starts_at": slot_start.isoformat(),
                "ends_at": slot_end.isoformat(),
            },
        )
        entry: dict[str, Any] = {
            "company": company["name"],
            "status": response.status_code,
            "ok": _ok(response),
        }
        if _ok(response):
            approval_id = response.json().get("approval_id")
            entry["approval_id"] = approval_id
            if approval_id and index == 0:
                approved = client.post(
                    f"/api/v1/organizations/{org_id}/approvals/{approval_id}/approve",
                    headers=headers,
                    json={"note": "Confirmed during execution history preparation"},
                )
                entry["approve_ok"] = _ok(approved)
                if _ok(approved):
                    executed = client.post(
                        f"/api/v1/organizations/{org_id}/approvals/{approval_id}/execute",
                        headers=headers,
                    )
                    entry["execute_ok"] = _ok(executed)
        created.append(entry)
        if len(created) >= 3:
            break
    return created


def _summarize(org_id: str) -> dict[str, Any]:
    db = SessionLocal()
    try:
        workflows = db.scalar(
            select(func.count())
            .select_from(WorkflowRun)
            .where(WorkflowRun.organization_id == uuid.UUID(org_id))
        )
        agents = db.scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(AgentRun.organization_id == uuid.UUID(org_id))
        )
        approvals = db.scalar(
            select(func.count())
            .select_from(Approval)
            .where(Approval.organization_id == uuid.UUID(org_id))
        )
        agent_by_status = {
            status.value: count
            for status, count in db.execute(
                select(AgentRun.status, func.count())
                .where(AgentRun.organization_id == uuid.UUID(org_id))
                .group_by(AgentRun.status)
            ).all()
        }
        workflow_by_status = {
            status.value: count
            for status, count in db.execute(
                select(WorkflowRun.status, func.count())
                .where(WorkflowRun.organization_id == uuid.UUID(org_id))
                .group_by(WorkflowRun.status)
            ).all()
        }
        return {
            "workflow_runs": workflows,
            "workflow_by_status": workflow_by_status,
            "agent_runs": agents,
            "agent_by_status": agent_by_status,
            "approvals": approvals,
        }
    finally:
        db.close()


def main() -> int:
    env_path = Path(os.environ.get("ATLAS_REVIEW_ENV_FILE", _DEFAULT_ENV))
    load_review_env(env_path)
    evidence: dict[str, Any] = {"api_base": review_api_base(), "env": str(env_path), "steps": {}}

    os.environ["ATLAS_REVIEW_ENV_FILE"] = str(env_path)
    client, org_id, headers = open_review_session("atlas-demo", timeout=180.0)
    me = client.get("/api/v1/auth/me", headers=headers)
    me.raise_for_status()
    user_id = me.json()["user"]["id"]
    evidence["organization_id"] = org_id
    consumed_leads: set[str] = set()
    try:
        evidence["steps"]["baseline_workflow"] = _complete_workflow(client, org_id, headers)
        baseline_lead = evidence["steps"]["baseline_workflow"].get("lead_id")
        if baseline_lead:
            consumed_leads.add(str(baseline_lead))
        evidence["steps"]["successful_follow_ups"] = _successful_follow_up_runs(
            client, org_id, headers
        )
        for item in evidence["steps"]["successful_follow_ups"]:
            consumed_leads.add(str(item["lead_id"]))
        evidence["steps"]["failed_follow_up"] = _failed_follow_up_run(
            client, org_id, headers, skip_lead_ids=consumed_leads
        )
        consumed_leads.add(str(evidence["steps"]["failed_follow_up"]["lead_id"]))
        evidence["steps"]["approval_workflow"] = _approval_gated_workflow(
            client, org_id, headers, skip_lead_ids=consumed_leads
        )
        consumed_leads.add(str(evidence["steps"]["approval_workflow"]["lead_id"]))
        evidence["steps"]["lead_processing"] = _lead_processing_run(
            client, org_id, headers, user_id
        )
        evidence["steps"]["agent_runs"] = _agent_runs(client, org_id, headers)
        evidence["steps"]["calendar_approvals"] = _calendar_approvals(client, org_id, headers)

        executions = client.get(
            f"/api/v1/organizations/{org_id}/executions?page=1&page_size=5",
            headers=headers,
        )
        analytics = client.get(
            f"/api/v1/organizations/{org_id}/analytics?scope=operational&period=30d",
            headers=headers,
        )
        diagnostics = client.get(
            f"/api/v1/organizations/{org_id}/diagnostics?scope=operational",
            headers=headers,
        )
        evidence["executions_preview"] = (
            executions.json() if _ok(executions) else executions.text[:200]
        )
        evidence["analytics_ok"] = _ok(analytics)
        evidence["diagnostics_ok"] = _ok(diagnostics)
        evidence["summary"] = _summarize(org_id)

        completed_agents = evidence["summary"]["agent_by_status"].get(RunStatus.completed.value, 0)
        if evidence["summary"]["workflow_runs"] < 3 or evidence["summary"]["agent_runs"] < 2:
            evidence["status"] = "FAIL"
            evidence["error"] = "Insufficient execution records after population"
        elif completed_agents < 1:
            evidence["status"] = "FAIL"
            evidence["error"] = "No completed agent runs were recorded"
        else:
            evidence["status"] = "PASS"
    except Exception as exc:  # noqa: BLE001
        evidence["status"] = "FAIL"
        evidence["error"] = str(exc)[:500]
        evidence["summary"] = _summarize(org_id)
    finally:
        client.close()

    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    print(f"evidence={EVIDENCE_PATH} status={evidence.get('status')}")
    print(json.dumps(evidence.get("summary"), indent=2))
    return 0 if evidence.get("status") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
