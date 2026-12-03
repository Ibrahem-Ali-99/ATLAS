"""Onboarding progress and intelligence insight evidence for Summit Lane Group."""

from __future__ import annotations

import json

from app.scripts.review_client import _REPO_ROOT, open_review_session


def main() -> int:
    client, organization_id, headers = open_review_session(timeout=60.0)
    progress = client.get(
        f"/api/v1/organizations/{organization_id}/onboarding/progress",
        headers=headers,
    )
    progress.raise_for_status()
    insights = client.get(
        f"/api/v1/organizations/{organization_id}/insights",
        headers=headers,
        params={"page_size": 25},
    )
    insights.raise_for_status()
    items = insights.json().get("items") or []
    resolved_id: str | None = None
    if items:
        candidate = next((row for row in items if row.get("status") == "open"), items[0])
        resolved_id = candidate["id"]
        client.post(
            f"/api/v1/organizations/{organization_id}/insights/{resolved_id}/dismiss",
            headers=headers,
            json={"note": "Review verification"},
        ).raise_for_status()
    payload = {
        "onboarding_progress": progress.json(),
        "insight_total": insights.json().get("total", len(items)),
        "sample_insights": [
            {"id": row["id"], "title": row.get("title"), "status": row.get("status")}
            for row in items[:5]
        ],
        "resolved_insight_id": resolved_id,
    }
    out = _REPO_ROOT / "var" / "review" / "dashboard-intelligence-evidence.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))
    if not items:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
