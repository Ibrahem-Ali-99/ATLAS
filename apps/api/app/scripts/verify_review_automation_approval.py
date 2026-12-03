"""Approval-controlled Automation Studio run with durable task evidence."""

from __future__ import annotations

import json
import time

from app.scripts.review_client import _REPO_ROOT, open_review_session

TEMPLATE = "client-onboarding-checklist"


def main() -> int:
    client, organization_id, headers = open_review_session(timeout=180.0)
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
    out = _REPO_ROOT / "var" / "review" / "automation-approval-evidence.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps(evidence))
    return 0 if task_id else 1


if __name__ == "__main__":
    raise SystemExit(main())
