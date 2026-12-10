"""Finish remaining Summit Lane recording corrections.

Creates a meaningful Automation Studio workflow (condition + approval + CRM task),
grants sandbox marketing consent for campaign eligibility, archives engineering
assistant noise, seeds varied grounded conversations, and improves contact quality.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.scripts.review_client import _REPO_ROOT, open_review_session

EVIDENCE_PATH = _REPO_ROOT / "var" / "review" / "finish-recording-corrections-evidence.json"

ASSISTANT_PROMPTS = [
    (
        "Urgent follow-ups",
        "What are the most urgent customer follow-ups today?",
        "Who should we contact first, and why?",
    ),
    (
        "Unassigned qualified leads",
        "Which qualified leads are currently unassigned?",
        "Recommend an owner for the most important one.",
    ),
    (
        "Policy comparison",
        "Compare our consultation response policy with our follow-up standards.",
        "Where do the two policies overlap for sales handoffs?",
    ),
    (
        "Customer interaction summary",
        "Summarize Keystone Holdings recent interactions and outstanding opportunities.",
        "What is the single next internal action you recommend?",
    ),
    (
        "Cold-chain policy",
        "What does our warehouse policy require for cold-chain handling?",
        "Cite the storage and logging requirements briefly.",
    ),
    (
        "Opportunity priorities",
        "Which open opportunities should the sales team prioritize, and why?",
        "Rank the top two with business reasons.",
    ),
    (
        "Follow-up task draft",
        "Prepare an internal follow-up task for Southbank Holdings.",
        "Include a clear title, owner suggestion, and deadline rationale.",
    ),
]

NOISE_TITLES = {
    "recording grounded answer",
    "grounding probe",
    "grounding probe 2",
    "owner review transcript",
    "cmp",
    "dbg",
    "fresh compare",
    "fresh verification",
}


def _ok(response: httpx.Response) -> bool:
    return 200 <= response.status_code < 300


def _archive_noise(client: httpx.Client, org_id: str, headers: dict[str, str]) -> int:
    conversations = client.get(f"/api/v1/organizations/{org_id}/conversations", headers=headers)
    rows = conversations.json() if _ok(conversations) else []
    if isinstance(rows, dict):
        rows = rows.get("items") or []
    archived = 0
    for row in rows:
        title = str(row.get("title") or "").strip()
        lowered = title.casefold()
        noisy = (
            lowered in NOISE_TITLES
            or lowered.startswith("cmp")
            or lowered.startswith("dbg")
            or "fresh compare" in lowered
            or "verification" in lowered
            or "probe" in lowered
            or "owner review" in lowered
            or "rvw" in lowered
        )
        if not noisy:
            continue
        response = client.post(
            f"/api/v1/organizations/{org_id}/conversations/{row['id']}/archive",
            headers=headers,
        )
        if _ok(response):
            archived += 1
    return archived


def _grant_consent(client: httpx.Client, org_id: str, headers: dict[str, str]) -> dict[str, Any]:
    contacts = client.get(
        f"/api/v1/organizations/{org_id}/contacts?page=1&page_size=100",
        headers=headers,
    )
    contacts.raise_for_status()
    granted = 0
    failures: list[str] = []
    for contact in contacts.json().get("items") or []:
        email = (contact.get("email") or "").strip()
        if "@" not in email:
            continue
        response = client.post(
            f"/api/v1/organizations/{org_id}/contacts/{contact['id']}/marketing-consent",
            headers=headers,
            json={"status": "granted", "source": "summit_recording_consent"},
        )
        if _ok(response):
            granted += 1
        else:
            failures.append(f"{email}:{response.status_code}")
        if granted >= 12:
            break
    return {"granted": granted, "failures": failures[:5]}


def _ensure_campaign(client: httpx.Client, org_id: str, headers: dict[str, str]) -> dict[str, Any]:
    consent = _grant_consent(client, org_id, headers)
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
    preferred = [status for status in ("qualified", "contacted", "new") if status in statuses]
    segment_id = None
    status_candidates = preferred if preferred else sorted(statuses)
    for status in status_candidates:
        created = client.post(
            f"/api/v1/organizations/{org_id}/segments",
            headers=headers,
            json={
                "name": f"Sandbox consented audience ({status})",
                "logic": "and",
                "conditions": [{"field": "lead_status", "operator": "eq", "value": status}],
            },
        )
        if _ok(created):
            segment_id = created.json()["id"]
            break
    if not segment_id:
        return {"ok": False, "consent": consent, "error": "no_segment"}

    campaign = client.post(
        f"/api/v1/organizations/{org_id}/campaigns",
        headers=headers,
        json={
            "name": "Q1 capacity planning update",
            "description": (
                "Sandbox nurture for consented logistics accounts preparing next-quarter capacity."
            ),
            "subject": "Confirm your Q1 warehouse capacity preferences",
            "body": (
                "Hello,\n\nWe are planning chilled, bonded, and overnight receiving "
                "capacity for next quarter. "
                "Reply with your preferred window and volume band so we can reserve space.\n\n"
                "Summit Lane Group"
            ),
            "objective": "nurture",
            "segment_id": segment_id,
        },
    )
    if not _ok(campaign):
        return {
            "ok": False,
            "consent": consent,
            "segment_id": segment_id,
            "create_status": campaign.status_code,
        }
    campaign_id = campaign.json()["id"]
    preview = client.post(
        f"/api/v1/organizations/{org_id}/campaigns/{campaign_id}/recipients/preview",
        headers=headers,
    )
    preview_payload = preview.json() if _ok(preview) else {"error": preview.text[:200]}
    schedule = None
    if isinstance(preview_payload, dict) and int(preview_payload.get("eligible") or 0) > 0:
        scheduled = client.post(
            f"/api/v1/organizations/{org_id}/campaigns/{campaign_id}/schedule",
            headers=headers,
            json={"delivery_mode": "sandbox"},
        )
        schedule = {
            "status": scheduled.status_code,
            "ok": _ok(scheduled),
            "detail": scheduled.text[:200] if not _ok(scheduled) else None,
        }
    return {
        "ok": True,
        "consent": consent,
        "segment_id": segment_id,
        "campaign_id": campaign_id,
        "preview": preview_payload,
        "schedule": schedule,
    }


def _studio_demo(client: httpx.Client, org_id: str, headers: dict[str, str]) -> dict[str, Any]:
    base = f"/api/v1/organizations/{org_id}/automation-studio"
    suffix = int(time.time())
    created = client.post(
        f"{base}/templates/client-onboarding-checklist/instantiate",
        headers=headers,
        json={
            "name": "Consultation handoff with approval",
            "slug": f"consultation-handoff-{suffix}",
            "description": (
                "Qualified consultation leads create an approved internal onboarding task."
            ),
            "configuration": {
                "task_title": "Complete consultation handoff checklist",
                "priority": "high",
                "approval_note": (
                    "Confirm the consultation package is ready before creating "
                    "the internal handoff task."
                ),
            },
        },
    )
    created.raise_for_status()
    workflow = created.json()
    workflow_id = workflow["id"]

    # Enrich draft with an explicit condition branch before the approval.
    graph = workflow["draft"]["graph"]
    nodes = list(graph.get("nodes") or [])
    edges = list(graph.get("edges") or [])
    if not any(node.get("type") == "condition" for node in nodes):
        nodes.insert(
            1,
            {
                "id": "qualified-check",
                "type": "condition",
                "label": "Lead is qualified?",
                "config": {"field": "lead.status", "operator": "equals", "value": "qualified"},
                "ui": {"x": 280, "y": 140},
            },
        )
        # Reposition approval/task/end for readability
        for node in nodes:
            if node["id"] == "approval":
                node["ui"] = {"x": 520, "y": 80}
                node["label"] = "Approve handoff"
                node["config"] = {
                    "note": (
                        "Confirm consultation package readiness before creating the handoff task."
                    )
                }
            elif node["id"] == "task":
                node["ui"] = {"x": 780, "y": 80}
                node["label"] = "Create handoff task"
            elif node["id"] == "end":
                node["ui"] = {"x": 1040, "y": 140}
            elif node["id"] == "trigger":
                node["ui"] = {"x": 60, "y": 140}
        nodes.append(
            {
                "id": "end-unqualified",
                "type": "end",
                "label": "Stop if not qualified",
                "config": {},
                "ui": {"x": 520, "y": 240},
            }
        )
        edges = [
            {
                "id": "e-trigger-condition",
                "source": "trigger",
                "target": "qualified-check",
                "source_handle": None,
                "target_handle": None,
                "label": None,
            },
            {
                "id": "e-condition-approval",
                "source": "qualified-check",
                "target": "approval",
                "source_handle": "true",
                "target_handle": None,
                "label": "Yes",
            },
            {
                "id": "e-condition-end",
                "source": "qualified-check",
                "target": "end-unqualified",
                "source_handle": "false",
                "target_handle": None,
                "label": "No",
            },
            {
                "id": "e-approval-task",
                "source": "approval",
                "target": "task",
                "source_handle": None,
                "target_handle": None,
                "label": None,
            },
            {
                "id": "e-task-end",
                "source": "task",
                "target": "end",
                "source_handle": None,
                "target_handle": None,
                "label": None,
            },
        ]
        saved = client.patch(
            f"{base}/workflows/{workflow_id}/draft",
            headers=headers,
            json={
                "graph": {"schema_version": 1, "nodes": nodes, "edges": edges},
                "expected_version": workflow["optimistic_version"],
            },
        )
        if _ok(saved):
            workflow = saved.json()
        # Otherwise keep the template graph if enrichment is rejected.

    client.post(f"{base}/workflows/{workflow_id}/publish", headers=headers).raise_for_status()
    client.post(f"{base}/workflows/{workflow_id}/activate", headers=headers).raise_for_status()

    # Prefer a qualified lead for a true business outcome.
    leads = client.get(
        f"/api/v1/organizations/{org_id}/leads?page=1&page_size=50",
        headers=headers,
    )
    leads.raise_for_status()
    lead = next(
        (
            item
            for item in (leads.json().get("items") or [])
            if item.get("status") == "qualified" and not item.get("archived_at")
        ),
        (leads.json().get("items") or [None])[0],
    )
    run_input: dict[str, Any] = {}
    if lead:
        run_input["lead_id"] = lead["id"]

    run_resp = client.post(
        f"{base}/workflows/{workflow_id}/runs",
        headers=headers,
        json={"input": run_input},
    )
    run_resp.raise_for_status()
    run = run_resp.json()
    run_id = run["id"]
    final_state = run.get("state")
    task_id = None
    approval_id = None
    for _ in range(30):
        detail = client.get(f"{base}/workflows/{workflow_id}/runs/{run_id}", headers=headers)
        detail.raise_for_status()
        payload = detail.json()
        final_state = payload.get("state")
        if final_state == "awaiting_approval":
            approval_id = payload.get("approval_id")
            if approval_id is None:
                for step in payload.get("steps") or []:
                    output = step.get("output") or {}
                    if output.get("approval_id"):
                        approval_id = output["approval_id"]
                        break
            if approval_id:
                client.post(
                    f"/api/v1/organizations/{org_id}/approvals/{approval_id}/approve",
                    headers=headers,
                    json={"note": "Consultation package confirmed for recording demo"},
                ).raise_for_status()
        if final_state in {"succeeded", "failed", "cancelled"}:
            for step in payload.get("steps") or []:
                if step.get("node_type") == "create_task":
                    task_id = (step.get("output") or {}).get("task_id")
            break
        time.sleep(1.5)

    return {
        "workflow_id": workflow_id,
        "workflow_name": "Consultation handoff with approval",
        "run_id": run_id,
        "state": final_state,
        "task_id": task_id,
        "approval_id": approval_id,
        "lead_id": lead["id"] if lead else None,
    }


def _seed_assistant(
    client: httpx.Client, org_id: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    seeded: list[dict[str, Any]] = []
    for title, question, follow_up in ASSISTANT_PROMPTS:
        conversation = client.post(
            f"/api/v1/organizations/{org_id}/conversations",
            headers=headers,
            json={"title": title},
        )
        if not _ok(conversation):
            seeded.append({"title": title, "ok": False, "status": conversation.status_code})
            continue
        conversation_id = conversation.json()["id"]
        first = client.post(
            f"/api/v1/organizations/{org_id}/conversations/{conversation_id}/messages",
            headers=headers,
            json={"content": question},
            timeout=180.0,
        )
        second = None
        if _ok(first):
            second = client.post(
                f"/api/v1/organizations/{org_id}/conversations/{conversation_id}/messages",
                headers=headers,
                json={"content": follow_up},
                timeout=180.0,
            )
        answer = ""
        sources = 0
        if _ok(first):
            message = first.json().get("message") or {}
            answer = str(message.get("content") or "")[:220]
            sources = len(message.get("sources") or first.json().get("citations") or [])
        seeded.append(
            {
                "title": title,
                "conversation_id": conversation_id,
                "ok": _ok(first) and (second is None or _ok(second)),
                "sources": sources,
                "answer_preview": answer,
                "follow_up_ok": bool(second and _ok(second)),
            }
        )
    return seeded


def _appointments(
    client: httpx.Client, org_id: str, headers: dict[str, str]
) -> list[dict[str, Any]]:
    companies = client.get(
        f"/api/v1/organizations/{org_id}/companies?page=1&page_size=40",
        headers=headers,
    )
    companies.raise_for_status()
    created: list[dict[str, Any]] = []
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(
        days=3, hours=3
    )
    for index, company in enumerate(companies.json().get("items") or []):
        name = str(company.get("name") or "")
        if any(marker in name.casefold() for marker in ("n8n", "rvw", "debug", "qual")):
            continue
        leads = client.get(
            f"/api/v1/organizations/{org_id}/leads?page=1&page_size=20&company_id={company['id']}",
            headers=headers,
        )
        items = leads.json().get("items") if _ok(leads) else []
        if not items:
            continue
        lead = items[0]
        slot_start = start + timedelta(hours=index * 2)
        slot_end = slot_start + timedelta(minutes=45)
        response = client.post(
            f"/api/v1/organizations/{org_id}/calendar/requests",
            headers=headers,
            json={
                "lead_id": lead["id"],
                "starts_at": slot_start.isoformat(),
                "ends_at": slot_end.isoformat(),
            },
        )
        entry = {"company": name, "status": response.status_code, "ok": _ok(response)}
        if _ok(response):
            entry["approval_id"] = response.json().get("approval_id")
        created.append(entry)
        if len(created) >= 3:
            break
    return created


def _improve_contacts(client: httpx.Client, org_id: str, headers: dict[str, str]) -> dict[str, Any]:
    contacts = client.get(
        f"/api/v1/organizations/{org_id}/contacts?page=1&page_size=100",
        headers=headers,
    )
    contacts.raise_for_status()
    updates = 0
    renamed = 0
    titles = [
        "Operations Director",
        "Warehouse Manager",
        "Procurement Lead",
        "Logistics Coordinator",
        "Facilities Planner",
    ]
    alternates = [
        ("Mina", "Patel"),
        ("Daniel", "Okafor"),
        ("Sofia", "Marin"),
        ("Elena", "Cho"),
        ("Marcus", "Hughes"),
        ("Priya", "Santos"),
        ("Jonah", "Ibrahim"),
        ("Noah", "Nguyen"),
        ("Aisha", "Berg"),
        ("Leon", "Rossi"),
        ("Hana", "Okada"),
        ("Clara", "Whitman"),
    ]
    seen_names: dict[str, str] = {}
    items = contacts.json().get("items") or []
    for index, contact in enumerate(items):
        email = str(contact.get("email") or "")
        if "example" not in email and "atlas-co" not in email and "waypoint" not in email:
            continue
        patch: dict[str, Any] = {}
        title = contact.get("title") or titles[index % len(titles)]
        if contact.get("title") != title:
            patch["title"] = title
        full_name = " ".join(str(contact.get("full_name") or "").split())
        key = full_name.casefold()
        if key and key in seen_names and seen_names[key] != contact["id"]:
            first, last = alternates[index % len(alternates)]
            # Keep the first occurrence of a duplicated identity; rename later ones.
            candidate = f"{first} {last}"
            suffix = 0
            while candidate.casefold() in seen_names:
                suffix += 1
                candidate = f"{first} {last} {suffix}"
            patch["full_name"] = candidate
            local = f"{first.lower()}.{last.lower()}{index}"
            domain = email.split("@", 1)[-1] if "@" in email else "example.com"
            patch["email"] = f"{local}@{domain}"
            full_name = candidate
            renamed += 1
        if full_name:
            seen_names[full_name.casefold()] = contact["id"]
        if not patch:
            continue
        response = client.patch(
            f"/api/v1/organizations/{org_id}/contacts/{contact['id']}",
            headers=headers,
            json=patch,
        )
        if _ok(response):
            updates += 1
    return {"titles_updated": updates, "duplicate_names_renamed": renamed}


def main() -> int:
    evidence: dict[str, Any] = {"started_at": datetime.now(UTC).isoformat()}
    client, org_id, headers = open_review_session("atlas-demo", timeout=240.0)
    try:
        evidence["conversations_archived"] = _archive_noise(client, org_id, headers)
        evidence["campaign"] = _ensure_campaign(client, org_id, headers)
        evidence["studio"] = _studio_demo(client, org_id, headers)
        evidence["appointments"] = _appointments(client, org_id, headers)
        evidence["contacts"] = _improve_contacts(client, org_id, headers)
        evidence["assistant"] = _seed_assistant(client, org_id, headers)
        pending = client.get(
            f"/api/v1/organizations/{org_id}/approvals?page=1&status=pending&page_size=1",
            headers=headers,
        )
        evidence["pending_approvals_total"] = pending.json().get("total") if _ok(pending) else None
    finally:
        client.close()
    evidence["finished_at"] = datetime.now(UTC).isoformat()
    EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps(evidence, indent=2))
    studio_ok = evidence.get("studio", {}).get("state") in {"succeeded", "awaiting_approval"}
    campaign_ok = bool(evidence.get("campaign", {}).get("ok"))
    assistant_ok = any(item.get("ok") for item in evidence.get("assistant") or [])
    return 0 if studio_ok and campaign_ok and assistant_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
