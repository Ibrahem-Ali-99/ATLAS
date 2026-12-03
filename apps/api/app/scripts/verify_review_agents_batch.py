"""Start and complete agent runs for several flagship inquiries."""

from __future__ import annotations

import json
import time

import httpx

from app.scripts.review_client import _REPO_ROOT, open_review_session

RUN_BUDGET = 5


def _complete_run(
    client: httpx.Client, organization_id: str, headers: dict[str, str], run_id: str
) -> dict:
    detail: dict | None = None
    for _ in range(12):
        polled = client.get(
            f"/api/v1/organizations/{organization_id}/agent-runs/{run_id}",
            headers=headers,
        )
        polled.raise_for_status()
        detail = polled.json()
        status = detail["run"]["status"]
        if status == "completed":
            return detail
        if status == "failed":
            return detail
        if status == "awaiting_approval":
            for _ in range(5):
                pending = client.get(
                    f"/api/v1/organizations/{organization_id}/approvals",
                    headers=headers,
                    params={"run_id": run_id, "status": "pending", "page_size": 20},
                )
                pending.raise_for_status()
                items = pending.json().get("items") or []
                if not items:
                    break
                for approval in items:
                    client.post(
                        f"/api/v1/organizations/{organization_id}/approvals/{approval['id']}/approve",
                        headers=headers,
                        json={"note": "Review batch acceptance"},
                    ).raise_for_status()
            for _ in range(3):
                time.sleep(5.0)
                resumed = client.post(
                    f"/api/v1/organizations/{organization_id}/agent-runs/{run_id}/resume",
                    headers=headers,
                )
                if resumed.status_code == 409:
                    polled = client.get(
                        f"/api/v1/organizations/{organization_id}/agent-runs/{run_id}",
                        headers=headers,
                    )
                    polled.raise_for_status()
                    detail = polled.json()
                    if detail["run"]["status"] != "awaiting_approval":
                        break
                    continue
                resumed.raise_for_status()
                detail = resumed.json()
                if detail["run"]["status"] in {"completed", "failed"}:
                    break
            continue
        time.sleep(2.0)
    return detail or {}


def main() -> int:
    client, organization_id, headers = open_review_session(timeout=180.0)
    inquiries = client.get(
        f"/api/v1/organizations/{organization_id}/inquiries",
        headers=headers,
        params={"page_size": 40},
    )
    inquiries.raise_for_status()
    items = inquiries.json().get("items") or []
    existing = {
        row["inquiry_id"]
        for row in client.get(
            f"/api/v1/organizations/{organization_id}/agent-runs",
            headers=headers,
            params={"page_size": 100},
        )
        .json()
        .get("items", [])
        if row.get("inquiry_id")
    }
    results: list[dict] = []
    started = 0
    for item in items:
        if started >= RUN_BUDGET:
            break
        if item["id"] in existing:
            continue
        response = client.post(
            f"/api/v1/organizations/{organization_id}/agent-runs",
            headers=headers,
            json={"inquiry_id": item["id"]},
        )
        if response.status_code >= 400:
            results.append(
                {
                    "inquiry_id": item["id"],
                    "subject": item.get("subject"),
                    "status": "start_failed",
                    "detail": response.text[:300],
                }
            )
            continue
        started += 1
        run_id = response.json()["run"]["id"]
        detail = _complete_run(client, organization_id, headers, run_id)
        run_status = detail.get("run", {}).get("status")
        event_count = len(detail.get("events") or [])
        results.append(
            {
                "inquiry_id": item["id"],
                "subject": item.get("subject"),
                "run_id": run_id,
                "status": run_status,
                "event_count": event_count,
                "steps": [row.get("step") for row in (detail.get("events") or [])],
            }
        )
    out = _REPO_ROOT / "var" / "review" / "agent-runs-batch.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"runs": results, "started": started}, indent=2), encoding="utf-8")
    completed = sum(1 for row in results if row.get("status") == "completed")
    print(f"evidence={out} completed={completed}/{started} budget={RUN_BUDGET}")
    if started < RUN_BUDGET:
        return 1
    if completed != started:
        return 1
    if any(row.get("event_count", 0) < 3 for row in results if row.get("status") == "completed"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
