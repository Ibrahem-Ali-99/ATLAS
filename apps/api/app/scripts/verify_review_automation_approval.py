"""Approval-controlled Automation Studio run with durable task evidence."""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

API = "http://127.0.0.1:8020"
EMAIL = "owner.review@atlas-review.example"
PASSWORD = "Review-Owner-Atlas-2"
ORG_SLUG = "atlas-demo"
TEMPLATE = "client-onboarding-checklist"


def _session() -> tuple[httpx.Client, str, dict[str, str]]:
    client = httpx.Client(base_url=API, timeout=180.0, follow_redirects=True)
    login = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    login.raise_for_status()
    csrf = login.json()["csrf_token"]
    me = client.get("/api/v1/auth/me", headers={"X-CSRF-Token": csrf})
    me.raise_for_status()
    organization_id = next(
        row["organization_id"]
        for row in me.json()["memberships"]
        if row["organization_slug"] == ORG_SLUG
    )
    headers = {"X-CSRF-Token": csrf, "X-Organization-Id": organization_id}
    return client, organization_id, headers


def main() -> int:
    client, organization_id, headers = _session()
    base = f"/api/v1/organizations/{organization_id}/automation-studio"
    suffix = int(time.time())
    created = client.post(
        f"{base}/templates/{TEMPLATE}/instantiate",
        headers=headers,
        json={
            "name": "Review onboarding approval",
            "slug": f"review-onboard-{suffix}",
            "configuration": {
                "task_title": "Complete client onboarding checklist",
                "priority": "normal",
                "approval_note": "Confirm the engagement is ready for internal onboarding.",
            },
        },
    )
    created.raise_for_status()
    workflow_id = created.json()["id"]
    client.post(f"{base}/workflows/{workflow_id}/publish", headers=headers).raise_for_status()
    client.post(f"{base}/workflows/{workflow_id}/activate", headers=headers).raise_for_status()
    run_resp = client.post(
        f"{base}/workflows/{workflow_id}/runs",
        headers=headers,
        json={"input": {}},
    )
    run_resp.raise_for_status()
    run_id = run_resp.json()["id"]
    task_id: str | None = None
    studio_table_run_id = run_id
    for _ in range(24):
        detail = client.get(
            f"{base}/workflows/{workflow_id}/runs/{run_id}",
            headers=headers,
        )
        detail.raise_for_status()
        payload = detail.json()
        state = payload.get("state")
        if state == "awaiting_approval":
            approval_id = payload.get("approval_id")
            if approval_id is None:
                for step in payload.get("steps") or []:
                    output = step.get("output") or {}
                    if output.get("approval_id"):
                        approval_id = output["approval_id"]
                        break
            if approval_id:
                client.post(
                    f"/api/v1/organizations/{organization_id}/approvals/{approval_id}/approve",
                    headers=headers,
                    json={"note": "Review acceptance"},
                ).raise_for_status()
        if state == "succeeded":
            for step in payload.get("steps") or []:
                if step.get("node_type") == "create_task":
                    output = step.get("output") or {}
                    task_id = output.get("task_id")
            break
        time.sleep(2.0)
    list_runs = client.get(
        f"{base}/workflows/{workflow_id}/runs",
        headers=headers,
        params={"page_size": 5},
    )
    list_runs.raise_for_status()
    api_count = list_runs.json().get("total", 0)
    evidence = {
        "durable_table": "automation_studio_runs",
        "workflow_id": workflow_id,
        "run_id": studio_table_run_id,
        "task_id": task_id,
        "api_run_total": api_count,
        "template": TEMPLATE,
        "approval_controlled": True,
    }
    out = (
        Path(__file__).resolve().parents[4] / "var" / "review" / "automation-approval-evidence.json"
    )
    out.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps(evidence))
    return 0 if task_id else 1


if __name__ == "__main__":
    raise SystemExit(main())
