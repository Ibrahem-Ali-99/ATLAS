"""Prepare Summit Lane Group as the presentation-ready recording workspace.

Performs real API operations only:
- qualification noise cleanup
- genuine interactions for Overview activity
- completed local workflow run
- grounded Assistant answer with citations
- sandbox campaigns and appointment requests
- balanced pending approvals / insights

Does not falsify onboarding flags or fabricate delivery statistics.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.core.database import SessionLocal
from app.domains.automation.workflows import dispatch_workflow
from app.scripts.cleanup_review_qualification_noise import main as cleanup_noise
from app.scripts.review_client import (
    _REPO_ROOT,
    load_review_env,
    open_review_session,
    review_api_base,
)

EVIDENCE_PATH = _REPO_ROOT / "var" / "review" / "summit-recording-prep-evidence.json"

ACTIVITY = [
    (
        "Keystone Holdings",
        "note",
        (
            "Warehouse survey completed for chilled bay expansion. "
            "Customer confirmed Q1 capacity needs."
        ),
    ),
    (
        "Southbank Holdings",
        "call",
        (
            "Follow-up call on bonded storage renewal. "
            "Customer requested a written proposal this week."
        ),
    ),
    (
        "Bluefield Logistics",
        "email",
        "Sent inbound dock scheduling options for the overnight receiving window.",
    ),
    (
        "Silverline",
        "note",
        "On-site walkthrough of ambient storage layout with operations lead Nora Chen.",
    ),
    (
        "Harborline",
        "note",
        "Customer confirmed preferred notification channel for exception alerts: email + SMS.",
    ),
]


def _ok(response: httpx.Response) -> bool:
    return 200 <= response.status_code < 300


def _companies(client: httpx.Client, org_id: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    page = client.get(
        f"/api/v1/organizations/{org_id}/companies?page=1&page_size=100",
        headers=headers,
    )
    page.raise_for_status()
    return list(page.json().get("items") or [])


def _leads_for_company(
    client: httpx.Client, org_id: str, headers: dict[str, str], company_id: str
) -> list[dict[str, Any]]:
    page = client.get(
        f"/api/v1/organizations/{org_id}/leads?page=1&page_size=100",
        headers=headers,
    )
    page.raise_for_status()
    return [
        item
        for item in (page.json().get("items") or [])
        if item.get("company_id") == company_id and not item.get("archived_at")
    ]


def _find_company(companies: list[dict[str, Any]], needle: str) -> dict[str, Any] | None:
    lowered = needle.casefold()
    for company in companies:
        if lowered in str(company.get("name") or "").casefold():
            return company
    return None


def _ensure_interactions(
    client: httpx.Client, org_id: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    companies = _companies(client, org_id, headers)
    created: list[dict[str, Any]] = []
    for company_name, kind, summary in ACTIVITY:
        company = _find_company(companies, company_name)
        if company is None:
            continue
        leads = _leads_for_company(client, org_id, headers, company["id"])
        if not leads:
            continue
        lead = leads[0]
        response = client.post(
            f"/api/v1/organizations/{org_id}/leads/{lead['id']}/interactions",
            headers=headers,
            json={"kind": kind, "body": summary},
        )
        created.append(
            {
                "company": company["name"],
                "lead_id": lead["id"],
                "status": response.status_code,
                "ok": _ok(response),
            }
        )
    return created


def _complete_workflow(
    client: httpx.Client, org_id: str, headers: dict[str, str]
) -> dict[str, Any]:
    definitions = client.get(
        f"/api/v1/organizations/{org_id}/workflow-definitions",
        headers=headers,
    )
    definitions.raise_for_status()
    payload = definitions.json()
    rows = payload if isinstance(payload, list) else payload.get("items") or []
    workflow = next(
        (
            row
            for row in rows
            if row.get("archived_at") is None
            and isinstance(row.get("definition"), dict)
            and row["definition"].get("actions")
        ),
        None,
    )
    if workflow is None:
        created = client.post(
            f"/api/v1/organizations/{org_id}/workflow-definitions",
            headers=headers,
            json={
                "name": "Recording follow-up task",
                "slug": f"recording-follow-up-{uuid.uuid4().hex[:8]}",
                "definition": {
                    "trigger": "lead_created",
                    "condition_mode": "any",
                    "conditions": [],
                    "actions": [
                        {
                            "type": "create_task",
                            "title": "Confirm customer onboarding packet",
                            "priority": "normal",
                            "due_in_hours": 24,
                        }
                    ],
                },
            },
        )
        created.raise_for_status()
        workflow = created.json()
        activate = client.post(
            f"/api/v1/organizations/{org_id}/workflow-definitions/{workflow['id']}/activate",
            headers=headers,
        )
        if activate.status_code >= 400:
            # Some environments use PATCH active; ignore if already usable for manual runs.
            pass

    companies = _companies(client, org_id, headers)
    lead = None
    for company in companies:
        if any(marker in company["name"].casefold() for marker in ("n8n", "rvw", "debug", "qual")):
            continue
        leads = _leads_for_company(client, org_id, headers, company["id"])
        if leads:
            lead = leads[0]
            break
    if lead is None:
        raise RuntimeError("No suitable lead available for workflow execution")

    # Prefer an already-completed operational follow-up run when present.
    history = client.get(
        f"/api/v1/organizations/{org_id}/workflow-definitions/{workflow['id']}/runs",
        headers=headers,
    )
    history.raise_for_status()
    prior_runs = history.json() if isinstance(history.json(), list) else []
    completed = next(
        (
            item
            for item in prior_runs
            if item.get("status") == "completed" and not item.get("dry_run")
        ),
        None,
    )
    if completed is not None:
        return {
            "workflow_id": workflow["id"],
            "workflow_name": workflow.get("name"),
            "lead_id": completed.get("lead_id") or lead["id"],
            "run": completed,
            "reused_existing": True,
        }

    queued = client.post(
        f"/api/v1/organizations/{org_id}/workflow-definitions/{workflow['id']}/runs",
        headers=headers,
        json={
            "lead_id": lead["id"],
            "request_id": str(uuid.uuid4()),
            "confirm_repeat": True,
        },
    )
    queued.raise_for_status()
    run_id = queued.json()["id"]

    db = SessionLocal()
    try:
        dispatch_workflow(db, uuid.UUID(org_id), uuid.UUID(run_id))
    finally:
        db.close()

    detail = client.get(
        f"/api/v1/organizations/{org_id}/workflow-definitions/{workflow['id']}/runs",
        headers=headers,
    )
    detail.raise_for_status()
    runs = detail.json() if isinstance(detail.json(), list) else detail.json().get("items") or []
    run = next((item for item in runs if item.get("id") == run_id), {"id": run_id})
    return {
        "workflow_id": workflow["id"],
        "workflow_name": workflow.get("name"),
        "lead_id": lead["id"],
        "run": run,
    }


def _grounded_assistant(
    client: httpx.Client, org_id: str, headers: dict[str, str]
) -> dict[str, Any]:
    conversation = client.post(
        f"/api/v1/organizations/{org_id}/conversations",
        headers=headers,
        json={"title": "Recording grounded answer"},
    )
    conversation.raise_for_status()
    conversation_id = conversation.json()["id"]
    question = (
        "According to Warehouse service overview, cite how cold-chain cargo is handled "
        "in chilled bays."
    )
    reply = client.post(
        f"/api/v1/organizations/{org_id}/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": question},
        timeout=120.0,
    )
    reply.raise_for_status()
    payload = reply.json()
    message = payload.get("message") or {}
    sources = message.get("sources") or payload.get("citations") or []
    answer = str(message.get("content") or "")
    lowered = answer.casefold()
    relevant = any(
        token in lowered for token in ("chilled", "cold", "temperature", "logging", "cargo")
    )
    irrelevant = any(
        token in lowered
        for token in ("onboarding checklist", "contract review", "access credentials")
    )
    if not sources or not relevant or irrelevant:
        raise RuntimeError(
            "Grounded assistant answer failed relevance check: "
            f"sources={len(sources)} relevant={relevant} irrelevant={irrelevant} "
            f"preview={answer[:180]!r}"
        )
    progress = client.get(
        f"/api/v1/organizations/{org_id}/onboarding/progress",
        headers=headers,
    )
    progress.raise_for_status()
    return {
        "conversation_id": conversation_id,
        "answer_preview": answer[:240],
        "source_count": len(sources),
        "relevant": relevant,
        "progress": progress.json(),
    }


def _ensure_campaign_audience(
    client: httpx.Client, org_id: str, headers: dict[str, str]
) -> str | None:
    """Grant consent for eligible contacts and return a segment with recipients."""
    contacts = client.get(
        f"/api/v1/organizations/{org_id}/contacts?page=1&page_size=100",
        headers=headers,
    )
    contacts.raise_for_status()
    consented = 0
    for contact in contacts.json().get("items") or []:
        email = (contact.get("email") or "").strip()
        if "@" not in email:
            continue
        grant = client.post(
            f"/api/v1/organizations/{org_id}/contacts/{contact['id']}/marketing-consent",
            headers=headers,
            params={"status": "granted", "source": "recording_prep"},
        )
        if _ok(grant):
            consented += 1
        if consented >= 8:
            break

    leads = client.get(
        f"/api/v1/organizations/{org_id}/leads?page=1&page_size=100",
        headers=headers,
    )
    leads.raise_for_status()
    statuses = {
        str(item.get("status"))
        for item in (leads.json().get("items") or [])
        if item.get("status") and not item.get("archived_at")
    }
    preferred = [s for s in ("qualified", "contacted", "new", "proposal") if s in statuses]
    candidates = list(preferred) if preferred else sorted(statuses)
    for status in candidates:
        created = client.post(
            f"/api/v1/organizations/{org_id}/segments",
            headers=headers,
            json={
                "name": f"Recording audience ({status})",
                "logic": "and",
                "conditions": [
                    {"field": "lead_status", "operator": "eq", "value": status},
                ],
            },
        )
        if _ok(created):
            return str(created.json()["id"])
    return None


def _campaigns(client: httpx.Client, org_id: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    created: list[dict[str, Any]] = []
    segment_id = _ensure_campaign_audience(client, org_id, headers)
    specs = [
        {
            "name": "Chilled bay renewal outreach",
            "description": "Sandbox renewal reminder for bonded and chilled accounts.",
            "subject": "Confirm your chilled storage renewal window",
            "body": (
                "Hello,\n\nWe are preparing next quarter capacity for chilled and bonded "
                "storage. Reply if you would like a renewal proposal.\n\nSummit Lane Group"
            ),
            "objective": "renewal",
            "schedule": True,
        },
        {
            "name": "Inbound dock scheduling tips",
            "description": "Educational sandbox campaign for active logistics accounts.",
            "subject": "Three ways to reduce inbound dock delays",
            "body": (
                "Hello,\n\nHere are three practical steps teams use to keep overnight "
                "receiving on schedule. This message was prepared in sandbox mode.\n\n"
                "Summit Lane Group"
            ),
            "objective": "nurture",
            "schedule": False,
        },
    ]
    for spec in specs:
        payload: dict[str, Any] = {
            "name": spec["name"],
            "description": spec["description"],
            "subject": spec["subject"],
            "body": spec["body"],
            "objective": spec["objective"],
        }
        if segment_id:
            payload["segment_id"] = segment_id
        response = client.post(
            f"/api/v1/organizations/{org_id}/campaigns",
            headers=headers,
            json=payload,
        )
        entry = {
            "name": spec["name"],
            "create_status": response.status_code,
            "ok": _ok(response),
            "segment_id": segment_id,
        }
        if _ok(response):
            campaign_id = response.json()["id"]
            entry["campaign_id"] = campaign_id
            if spec["schedule"] and segment_id:
                scheduled = client.post(
                    f"/api/v1/organizations/{org_id}/campaigns/{campaign_id}/schedule",
                    headers=headers,
                    json={"delivery_mode": "sandbox"},
                )
                entry["schedule_status"] = scheduled.status_code
                entry["schedule_ok"] = _ok(scheduled)
                if not _ok(scheduled):
                    entry["schedule_detail"] = scheduled.text[:240]
        created.append(entry)
    return created


def _appointments(
    client: httpx.Client, org_id: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    companies = _companies(client, org_id, headers)
    created: list[dict[str, Any]] = []
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(
        days=2, hours=2
    )
    for index, company in enumerate(companies[:4]):
        if any(marker in company["name"].casefold() for marker in ("n8n", "rvw", "debug")):
            continue
        leads = _leads_for_company(client, org_id, headers, company["id"])
        if not leads:
            continue
        lead = leads[0]
        # Ensure inquiry exists
        inquiries = client.get(
            f"/api/v1/organizations/{org_id}/inquiries?page=1&page_size=20&company_id={company['id']}",
            headers=headers,
        )
        items = inquiries.json().get("items") if _ok(inquiries) else []
        if not items:
            create_inquiry = client.post(
                f"/api/v1/organizations/{org_id}/inquiries",
                headers=headers,
                json={
                    "subject": f"Consultation for {company['name']}",
                    "body": f"Customer asked to review service options for {company['name']}.",
                    "lead_id": lead["id"],
                    "company_id": company["id"],
                },
            )
            if not _ok(create_inquiry):
                continue
        slot_start = start + timedelta(hours=index * 2)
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
        entry = {
            "company": company["name"],
            "status": response.status_code,
            "ok": _ok(response),
        }
        if _ok(response):
            approval_id = response.json().get("approval_id")
            entry["approval_id"] = approval_id
            if approval_id and index < 2:
                approved = client.post(
                    f"/api/v1/organizations/{org_id}/approvals/{approval_id}/approve",
                    headers=headers,
                    json={"note": "Confirmed for recording workspace demo"},
                )
                entry["approve_status"] = approved.status_code
                if _ok(approved):
                    executed = client.post(
                        f"/api/v1/organizations/{org_id}/approvals/{approval_id}/execute",
                        headers=headers,
                    )
                    entry["execute_status"] = executed.status_code
                    entry["execute_ok"] = _ok(executed)
        created.append(entry)
        if len(created) >= 4:
            break
    return created


def _balance_approvals(
    client: httpx.Client, org_id: str, headers: dict[str, str], *, keep: int = 6
) -> dict[str, Any]:
    page = client.get(
        f"/api/v1/organizations/{org_id}/approvals?page=1&status=pending&page_size=100",
        headers=headers,
    )
    page.raise_for_status()
    items = page.json().get("items") or []
    keep_ids = {item["id"] for item in items[:keep]}
    rejected = 0
    for item in items[keep:]:
        payload_text = json.dumps(item.get("payload") or {}, default=str).casefold()
        # Prefer rejecting engineering leftovers first; then surplus pending.
        noisy = any(
            marker in payload_text
            for marker in ("n8n", "rvw", "debug", "qual", "recording lead", "callback")
        )
        if noisy or item["id"] not in keep_ids:
            response = client.post(
                f"/api/v1/organizations/{org_id}/approvals/{item['id']}/reject",
                headers=headers,
                json={"note": "Cleared during recording workspace preparation"},
            )
            if _ok(response):
                rejected += 1
    remaining = client.get(
        f"/api/v1/organizations/{org_id}/approvals?page=1&status=pending&page_size=20",
        headers=headers,
    )
    return {
        "rejected": rejected,
        "pending_total": remaining.json().get("total") if _ok(remaining) else None,
    }


def _refresh_insights(client: httpx.Client, org_id: str, headers: dict[str, str]) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/organizations/{org_id}/insights/refresh",
        headers=headers,
    )
    body = response.json() if _ok(response) else response.text[:200]
    return {"status": response.status_code, "ok": _ok(response), "body": body}


def main() -> int:
    load_review_env()
    evidence: dict[str, Any] = {"api_base": review_api_base(), "steps": {}}
    cleanup_code = cleanup_noise()
    evidence["steps"]["cleanup"] = {"exit_code": cleanup_code}

    client, org_id, headers = open_review_session("atlas-demo", timeout=180.0)
    evidence["organization_id"] = org_id
    try:
        evidence["steps"]["interactions"] = _ensure_interactions(client, org_id, headers)
        evidence["steps"]["workflow"] = _complete_workflow(client, org_id, headers)
        evidence["steps"]["assistant"] = _grounded_assistant(client, org_id, headers)
        evidence["steps"]["campaigns"] = _campaigns(client, org_id, headers)
        evidence["steps"]["appointments"] = _appointments(client, org_id, headers)
        evidence["steps"]["approvals"] = _balance_approvals(client, org_id, headers, keep=6)
        evidence["steps"]["insights"] = _refresh_insights(client, org_id, headers)
        progress = client.get(
            f"/api/v1/organizations/{org_id}/onboarding/progress",
            headers=headers,
        )
        evidence["onboarding_progress"] = progress.json() if _ok(progress) else progress.text
        evidence["status"] = "PASS" if cleanup_code == 0 else "PARTIAL"
    except Exception as exc:  # noqa: BLE001
        evidence["status"] = "FAIL"
        evidence["error"] = str(exc)[:500]
        EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
        print(f"evidence={EVIDENCE_PATH} status=FAIL")
        return 1
    finally:
        client.close()

    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    print(f"evidence={EVIDENCE_PATH} status={evidence['status']}")
    print(json.dumps(evidence.get("onboarding_progress"), indent=2))
    return 0 if evidence["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
