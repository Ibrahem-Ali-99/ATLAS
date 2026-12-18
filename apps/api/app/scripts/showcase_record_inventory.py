"""HTTP paths the public workspace may request — used by the showcase fixture recorder."""

# ruff: noqa: E501

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ShowcaseRequest:
    method: Literal["GET", "POST", "PATCH", "PUT", "DELETE"]
    path_template: str
    note: str = ""
    scenario: str = "bootstrap"


def bootstrap_requests(org_id: str) -> list[ShowcaseRequest]:
    o = org_id
    return [
        ShowcaseRequest("GET", "/api/v1/auth/me", scenario="bootstrap"),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/members", scenario="bootstrap"),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/onboarding/progress", scenario="bootstrap"
        ),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/provider-status", scenario="bootstrap"),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/billing", scenario="bootstrap"),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/billing/plans", scenario="bootstrap"),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/pipeline/stages", scenario="bootstrap"),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/companies?page=1&page_size=100&include_archived=true",
            scenario="crm",
        ),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/contacts?page=1&page_size=100&include_archived=true",
            scenario="crm",
        ),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/leads?page=1&page_size=100&include_archived=true",
            scenario="crm",
        ),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/inquiries?page=1&page_size=100&include_archived=true",
            scenario="crm",
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/opportunities?include_archived=true", scenario="crm"
        ),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/workflow-tasks", scenario="crm"),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/inbox", scenario="inbox"),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/inbox/assignees", scenario="inbox"),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/documents?page=1&page_size=100&include_archived=false",
            scenario="knowledge",
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/conversations?retention=active", scenario="assistant"
        ),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/approvals?page=1&status=pending&page_size=100",
            scenario="approvals",
        ),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/approvals?page=1&status=pending",
            scenario="approvals",
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/approvals?page=1&page_size=20", scenario="approvals"
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/workflow-definitions", scenario="workflows"
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/agent-runs?page=1&scope=all", scenario="agents"
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/analytics?scope=all&period=30d", scenario="analytics"
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/analytics?scope=all&period=7d", scenario="analytics"
        ),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/campaigns", scenario="campaigns"),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/segments", scenario="campaigns"),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/campaign-transport", scenario="campaigns"
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/integration-configs", scenario="integrations"
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/calendar/google", scenario="integrations"
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/automation-studio/registry", scenario="studio"
        ),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/automation-studio/workflows", scenario="studio"
        ),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/insights?page=1&page_size=100&sort=priority&state=active",
            scenario="intelligence",
        ),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/insights?page=1&page_size=50&status=open",
            scenario="intelligence",
        ),
        ShowcaseRequest(
            "GET",
            f"/api/v1/organizations/{o}/insights?page=1&page_size=50&status=all",
            scenario="intelligence",
        ),
        ShowcaseRequest("GET", f"/api/v1/organizations/{o}/industry", scenario="bootstrap"),
        ShowcaseRequest(
            "GET", f"/api/v1/organizations/{o}/diagnostics?scope=all", scenario="monitoring"
        ),
    ]


def scenario_detail_requests(org_id: str, refs: dict[str, str]) -> list[ShowcaseRequest]:
    """Extra GETs resolved after bootstrap (conversation, agent run, studio run, inbox thread)."""
    o = org_id
    items: list[ShowcaseRequest] = []
    conv_ids: list[str] = []
    for key in ("conversation_id", "assistant_conversation_id"):
        cid = refs.get(key)
        if isinstance(cid, str) and cid not in conv_ids:
            conv_ids.append(cid)
    for extra in refs.get("conversation_ids") or ():
        if isinstance(extra, str) and extra not in conv_ids:
            conv_ids.append(extra)
    for cid in conv_ids:
        items.append(
            ShowcaseRequest(
                "GET",
                f"/api/v1/organizations/{o}/conversations/{cid}",
                scenario="assistant",
                note="grounded thread",
            )
        )
    if refs.get("inbox_id"):
        iid = refs["inbox_id"]
        items.append(
            ShowcaseRequest("GET", f"/api/v1/organizations/{o}/inbox/{iid}", scenario="inbox")
        )
    if refs.get("agent_run_id"):
        rid = refs["agent_run_id"]
        items.append(
            ShowcaseRequest("GET", f"/api/v1/organizations/{o}/agent-runs/{rid}", scenario="agents")
        )
    if refs.get("workflow_id"):
        wid = refs["workflow_id"]
        items.append(
            ShowcaseRequest(
                "GET",
                f"/api/v1/organizations/{o}/automation-studio/workflows/{wid}/runs",
                scenario="studio",
            )
        )
        items.append(
            ShowcaseRequest(
                "GET",
                f"/api/v1/organizations/{o}/automation-studio/workflows/{wid}/runs?page=1&page_size=50",
                scenario="studio",
            )
        )
        failure_run = refs.get("studio_failure_run_id")
        if failure_run:
            items.append(
                ShowcaseRequest(
                    "GET",
                    f"/api/v1/organizations/{o}/automation-studio/workflows/{wid}/runs/{failure_run}",
                    scenario="studio",
                    note="studio_failure_run_id",
                )
            )
    success_wid = refs.get("studio_success_workflow_id")
    if success_wid:
        items.append(
            ShowcaseRequest(
                "GET",
                f"/api/v1/organizations/{o}/automation-studio/workflows/{success_wid}/runs",
                scenario="studio",
            )
        )
        success_run = refs.get("studio_success_run_id")
        if success_run:
            items.append(
                ShowcaseRequest(
                    "GET",
                    f"/api/v1/organizations/{o}/automation-studio/workflows/{success_wid}/runs/{success_run}",
                    scenario="studio",
                    note="studio_success_run_id",
                )
            )
    if refs.get("insight_id"):
        items.append(
            ShowcaseRequest(
                "GET",
                f"/api/v1/organizations/{o}/insights/{refs['insight_id']}",
                scenario="intelligence",
            )
        )
    if refs.get("document_id"):
        did = refs["document_id"]
        items.append(
            ShowcaseRequest(
                "GET", f"/api/v1/organizations/{o}/documents/{did}/preview", scenario="knowledge"
            )
        )
        items.append(
            ShowcaseRequest(
                "GET", f"/api/v1/organizations/{o}/documents/{did}/chunks", scenario="knowledge"
            )
        )
    return items
