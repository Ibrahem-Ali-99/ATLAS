"""Run a connected agent journey against the review stack."""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

API = "http://127.0.0.1:8020"
EMAIL = "owner.review@atlas-review.example"
PASSWORD = "Review-Owner-Atlas-2"
ORG_SLUG = "atlas-demo"


def _session() -> tuple[httpx.Client, str, dict[str, str]]:
    client = httpx.Client(base_url=API, timeout=120.0, follow_redirects=True)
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
    existing = client.get(
        f"/api/v1/organizations/{organization_id}/agent-runs",
        headers=headers,
        params={"status": "awaiting_approval", "page_size": 1},
    )
    existing.raise_for_status()
    queued = (existing.json().get("items") or [])[:1]
    detail: dict | None = None
    inquiry_id = ""
    run_id = ""
    if queued:
        run_id = queued[0]["id"]
        inquiry_id = queued[0]["inquiry_id"]
        polled = client.get(
            f"/api/v1/organizations/{organization_id}/agent-runs/{run_id}",
            headers=headers,
        )
        polled.raise_for_status()
        detail = polled.json()
    else:
        inquiries = client.get(
            f"/api/v1/organizations/{organization_id}/inquiries",
            headers=headers,
            params={"page_size": 20},
        )
        inquiries.raise_for_status()
        items = inquiries.json().get("items") or []
        if not items:
            raise RuntimeError("no inquiries available for agent run")
        last_error = ""
        for item in items:
            inquiry_id = item["id"]
            started = client.post(
                f"/api/v1/organizations/{organization_id}/agent-runs",
                headers=headers,
                json={"inquiry_id": inquiry_id},
            )
            if started.status_code >= 400:
                last_error = started.text[:500]
                continue
            detail = started.json()
            run_id = detail["run"]["id"]
            if detail["run"]["status"] != "failed":
                break
        if detail is None or detail["run"]["status"] == "failed":
            raise RuntimeError(f"could not start agent run: {last_error}")
    for _ in range(8):
        status = detail["run"]["status"]
        if status == "completed":
            break
        if status == "failed":
            raise RuntimeError(f"agent run failed: {detail}")
        if status == "awaiting_approval":
            pending = client.get(
                f"/api/v1/organizations/{organization_id}/approvals",
                headers=headers,
                params={"run_id": run_id, "status": "pending", "page_size": 20},
            )
            pending.raise_for_status()
            for approval in pending.json().get("items") or []:
                client.post(
                    f"/api/v1/organizations/{organization_id}/approvals/{approval['id']}/approve",
                    headers=headers,
                    json={"note": "Review acceptance"},
                ).raise_for_status()
            resumed = client.post(
                f"/api/v1/organizations/{organization_id}/agent-runs/{run_id}/resume",
                headers=headers,
            )
            resumed.raise_for_status()
            detail = resumed.json()
            continue
        if status == "running":
            time.sleep(1.0)
            polled = client.get(
                f"/api/v1/organizations/{organization_id}/agent-runs/{run_id}",
                headers=headers,
            )
            polled.raise_for_status()
            detail = polled.json()
            continue
        time.sleep(0.5)
        polled = client.get(
            f"/api/v1/organizations/{organization_id}/agent-runs/{run_id}",
            headers=headers,
        )
        polled.raise_for_status()
        detail = polled.json()
    out = Path(__file__).resolve().parents[4] / "var" / "review" / "agent-run-evidence.json"
    evidence = {
        "inquiry_id": inquiry_id,
        "run_id": run_id,
        "status": detail["run"]["status"],
        "event_count": len(detail.get("events") or []),
        "events": [
            {"step": item.get("step"), "status": item.get("status")}
            for item in (detail.get("events") or [])
        ],
        "approvals": [
            {
                "id": item.get("id"),
                "status": item.get("status"),
                "action_type": item.get("action_type"),
            }
            for item in (detail.get("approvals") or [])
        ],
    }
    out.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(f"evidence={out} status={evidence['status']} events={evidence['event_count']}")
    if evidence["status"] != "completed" or evidence["event_count"] < 3:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
