"""Onboarding progress and intelligence insight evidence for Summit Lane Group."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

API = "http://127.0.0.1:8020"
EMAIL = "owner.review@atlas-review.example"
PASSWORD = "Review-Owner-Atlas-2"
ORG_SLUG = "atlas-demo"


def main() -> int:
    client = httpx.Client(base_url=API, timeout=60.0, follow_redirects=True)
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
    out = (
        Path(__file__).resolve().parents[4]
        / "var"
        / "review"
        / "dashboard-intelligence-evidence.json"
    )
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
