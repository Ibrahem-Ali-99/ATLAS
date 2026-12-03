"""Collect API snapshot evidence for owner review qualification (local review stack)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from app.scripts.review_client import _REPO_ROOT, open_review_session


def main() -> int:
    client, organization_id, headers = open_review_session(timeout=120.0)
    snapshot: dict[str, object] = {
        "captured_at": datetime.now(UTC).isoformat(),
        "organization_id": organization_id,
    }
    endpoints = [
        ("crm_companies", f"/api/v1/organizations/{organization_id}/companies?page_size=1"),
        ("crm_leads", f"/api/v1/organizations/{organization_id}/leads?page_size=1"),
        ("crm_opportunities", f"/api/v1/organizations/{organization_id}/opportunities?page_size=1"),
        ("inquiries", f"/api/v1/organizations/{organization_id}/inquiries?page_size=1"),
        ("inbox", f"/api/v1/organizations/{organization_id}/inbox/conversations?page_size=1"),
        ("documents", f"/api/v1/organizations/{organization_id}/documents?page_size=1"),
        (
            "approvals_pending",
            f"/api/v1/organizations/{organization_id}/approvals?status=pending&page_size=5",
        ),
        ("insights", f"/api/v1/organizations/{organization_id}/insights?page_size=1"),
        ("agent_runs", f"/api/v1/organizations/{organization_id}/agent-runs?page_size=1"),
        (
            "automation_workflows",
            f"/api/v1/organizations/{organization_id}/automation-studio/workflows?page_size=1",
        ),
        ("analytics_summary", f"/api/v1/organizations/{organization_id}/analytics/summary"),
        ("billing", f"/api/v1/organizations/{organization_id}/billing"),
        ("onboarding", f"/api/v1/organizations/{organization_id}/onboarding/progress"),
    ]
    ok = True
    for key, path in endpoints:
        response = client.get(path, headers=headers)
        total = None
        if response.status_code == 200:
            payload = response.json()
            if isinstance(payload, dict):
                total = payload.get("total")
        else:
            ok = False
        snapshot[key] = {"status_code": response.status_code, "total": total}
    out = _REPO_ROOT / "var" / "review" / "qualification-snapshot.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    print(f"snapshot={out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
