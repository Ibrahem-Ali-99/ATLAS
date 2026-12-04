"""Exercise all nine Automation Studio templates via real event triggers."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.domains.agents.models import AgentRun, RunStatus
from app.domains.approvals.models import ActionType
from app.domains.approvals.service import create_approval
from app.domains.automation.models import (
    AutomationStudioRun,
    AutomationStudioWorkflow,
    WorkflowKind,
    WorkflowRun,
    WorkflowStatus,
    WorkflowTask,
)
from app.domains.crm.models import Inquiry, Lead, LeadStatus, Opportunity
from app.domains.provenance.origin import Origin
from app.scripts.review_client import _REPO_ROOT, load_review_env, open_review_session


def _review_session() -> Session:
    load_review_env()
    # Ensure FK target mappers are registered before flushing studio/CRM rows.
    import app.domains.agents.models  # noqa: F401
    import app.domains.approvals.models  # noqa: F401
    import app.domains.automation.models  # noqa: F401
    import app.domains.crm.models  # noqa: F401
    import app.domains.identity.models  # noqa: F401
    from app.core.config import get_settings

    if hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()
    engine = create_engine(get_settings().database_url, pool_pre_ping=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)()


TEMPLATES = [
    "inquiry-review",
    "lead-approval",
    "overdue-opportunity-follow-up",
    "workflow-failure-investigation",
    "approval-escalation",
    "scheduled-pipeline-review",
    "qualified-lead-follow-up",
    "client-onboarding-checklist",
    "viewing-coordination-task",
]


def _wait_run(
    client: Any,
    headers: dict[str, str],
    base: str,
    workflow_id: str,
    *,
    timeout: float = 45.0,
) -> dict[str, object] | None:
    deadline = time.time() + timeout
    latest: dict[str, object] | None = None
    while time.time() < deadline:
        listed = client.get(f"{base}/workflows/{workflow_id}/runs?limit=5", headers=headers)
        if listed.status_code >= 400:
            time.sleep(1.0)
            continue
        payload = listed.json()
        items = payload.get("items") if isinstance(payload, dict) else payload
        if not items:
            time.sleep(1.0)
            continue
        run = items[0]
        run_id = run["id"]
        detail = client.get(f"{base}/workflows/{workflow_id}/runs/{run_id}", headers=headers)
        if detail.status_code < 400:
            latest = detail.json()
            state = latest.get("state")
            if state in {"succeeded", "failed", "awaiting_approval", "cancelled"}:
                return latest
        time.sleep(1.0)
    return latest


def _deactivate_all(organization_id: str) -> None:
    db = _review_session()
    try:
        for row in db.scalars(
            select(AutomationStudioWorkflow).where(
                AutomationStudioWorkflow.organization_id == uuid.UUID(organization_id),
                AutomationStudioWorkflow.status == "active",
            )
        ).all():
            row.status = "disabled"
        db.commit()
    finally:
        db.close()


def _seed_intelligence_trigger(
    organization_id: str, owner_id: str, template_id: str, slug: str
) -> None:
    """Create fresh source records so insight refresh emits a new studio trigger."""
    db = _review_session()
    try:
        org = uuid.UUID(organization_id)
        owner = uuid.UUID(owner_id)
        now = datetime.now(UTC)
        if template_id == "overdue-opportunity-follow-up":
            lead = Lead(
                organization_id=org,
                title=f"Insight lead {slug}"[:200],
                status=LeadStatus.new,
                source="website",
                owner_user_id=owner,
                origin=Origin.operational,
            )
            db.add(lead)
            db.flush()
            opportunity = Opportunity(
                organization_id=org,
                title=f"Overdue opp {slug}"[:200],
                owner_user_id=owner,
                lead_id=lead.id,
                stage="qualified",
            )
            db.add(opportunity)
            db.flush()
            db.add(
                WorkflowTask(
                    organization_id=org,
                    opportunity_id=opportunity.id,
                    lead_id=lead.id,
                    title=f"Overdue follow-up {slug}"[:200],
                    status="open",
                    priority="high",
                    due_at=now - timedelta(days=3),
                )
            )
        elif template_id == "workflow-failure-investigation":
            key = hashlib.sha256(f"studio-fail:{slug}".encode()).hexdigest()
            db.add(
                WorkflowRun(
                    organization_id=org,
                    kind=WorkflowKind.lead_processing,
                    status=WorkflowStatus.needs_attention,
                    idempotency_key=key,
                    payload={"steps": [{"name": "dispatch", "status": "failed", "error": "seed"}]},
                    origin=Origin.operational,
                    attempt_count=3,
                    last_error="seeded_for_studio_event",
                )
            )
        elif template_id == "approval-escalation":
            inquiry = Inquiry(
                organization_id=org,
                subject=f"Escalation seed {slug}"[:200],
                body="Seeded pending approval for Automation Studio event trigger.",
                origin=Origin.operational,
            )
            db.add(inquiry)
            db.flush()
            agent_run = AgentRun(
                organization_id=org,
                inquiry_id=inquiry.id,
                started_by=owner,
                status=RunStatus.awaiting_approval,
                origin=Origin.operational,
            )
            db.add(agent_run)
            db.flush()
            approval = create_approval(
                db,
                organization_id=org,
                run_id=agent_run.id,
                requested_by=owner,
                action_type=ActionType.prepare_customer_response,
                payload={"body": f"Escalation seed {slug}", "to": "inbox@localhost"},
                position=0,
                commit=False,
            )
            approval.created_at = now - timedelta(hours=30)
        db.commit()
    finally:
        db.close()


def _owner_id(client: Any, headers: dict[str, str], organization_id: str) -> str:
    team = client.get(f"/api/v1/organizations/{organization_id}/members", headers=headers)
    team.raise_for_status()
    members = team.json()
    if isinstance(members, dict):
        members = members.get("items") or members.get("members") or []
    admin = next((row for row in members if row.get("role") == "admin"), members[0])
    return str(admin.get("user_id") or admin.get("id"))


def main() -> int:
    load_review_env()
    client, organization_id, headers = open_review_session(timeout=180.0)
    _deactivate_all(organization_id)
    base = f"/api/v1/organizations/{organization_id}/automation-studio"
    registry = client.get(f"{base}/registry", headers=headers).json()
    templates = {
        row["id"]: row
        for row in registry.get("templates") or []
        if row.get("runtime_compatibility") == "supported"
    }
    owner_id = _owner_id(client, headers, organization_id)
    results: list[dict[str, object]] = []

    for template_id in TEMPLATES:
        template = templates.get(template_id)
        row: dict[str, object] = {"template": template_id}
        if template is None:
            row["class"] = "FAIL"
            row["error"] = "template missing from registry"
            results.append(row)
            continue
        slug = f"evt-{template_id}-{uuid.uuid4().hex[:8]}"
        config: dict[str, str | int] = {}
        for field in template.get("required_user_configuration") or []:
            if field == "interval_seconds":
                config[field] = 60
            elif field == "priority":
                config[field] = "normal"
            elif field.endswith("_title") or field == "task_title":
                config[field] = f"Event {template.get('name', template_id)}"
            elif field == "approval_note":
                config[field] = "Event-trigger acceptance"
            elif field == "owner_id":
                config[field] = owner_id
        created = client.post(
            f"{base}/templates/{template_id}/instantiate",
            headers=headers,
            json={"name": template.get("name"), "slug": slug, "configuration": config},
        )
        row["instantiate_status"] = created.status_code
        if created.status_code >= 400:
            row["class"] = "FAIL"
            row["error"] = created.text[:300]
            results.append(row)
            continue
        workflow_id = created.json()["id"]
        row["workflow_id"] = workflow_id
        pub = client.post(f"{base}/workflows/{workflow_id}/publish", headers=headers)
        row["publish_status"] = pub.status_code
        if pub.status_code >= 400:
            row["class"] = "FAIL"
            row["publish_error"] = pub.text[:300]
            results.append(row)
            continue
        act = client.post(f"{base}/workflows/{workflow_id}/activate", headers=headers)
        row["activate_status"] = act.status_code
        if act.status_code == 402:
            client.post(f"{base}/workflows/{workflow_id}/deactivate", headers=headers)
            act = client.post(f"{base}/workflows/{workflow_id}/activate", headers=headers)
            row["activate_retry"] = act.status_code
        if act.status_code >= 400:
            row["class"] = "FAIL"
            row["activate_error"] = act.text[:300]
            results.append(row)
            continue

        trigger = template.get("supported_trigger")
        row["trigger"] = trigger
        try:
            if trigger == "new_inquiry":
                lead = client.post(
                    f"/api/v1/organizations/{organization_id}/leads",
                    headers=headers,
                    json={"title": f"Inquiry trigger {slug}", "status": "new", "source": "website"},
                )
                lead.raise_for_status()
                inquiry = client.post(
                    f"/api/v1/organizations/{organization_id}/inquiries",
                    headers=headers,
                    json={
                        "subject": f"Event inquiry {slug}",
                        "body": "Need a logistics quote for refrigerated freight.",
                        "channel": "website",
                        "lead_id": lead.json()["id"],
                    },
                )
                row["event_status"] = inquiry.status_code
                row["event_id"] = inquiry.json().get("id") if inquiry.status_code < 400 else None
            elif trigger == "new_lead":
                lead = client.post(
                    f"/api/v1/organizations/{organization_id}/leads",
                    headers=headers,
                    json={
                        "title": f"Lead approval trigger {slug}",
                        "status": "new",
                        "source": "website",
                    },
                )
                row["event_status"] = lead.status_code
                row["event_id"] = lead.json().get("id") if lead.status_code < 400 else None
            elif trigger == "lead_state_change":
                lead = client.post(
                    f"/api/v1/organizations/{organization_id}/leads",
                    headers=headers,
                    json={
                        "title": f"Qualified trigger {slug}",
                        "status": "new",
                        "source": "website",
                        "owner_user_id": owner_id,
                    },
                )
                lead.raise_for_status()
                patched = client.patch(
                    f"/api/v1/organizations/{organization_id}/leads/{lead.json()['id']}",
                    headers=headers,
                    json={"status": "qualified"},
                )
                row["event_status"] = patched.status_code
                row["event_id"] = lead.json()["id"]
            elif trigger == "intelligence_insight":
                _seed_intelligence_trigger(organization_id, owner_id, template_id, slug)
                refresh = client.post(
                    f"/api/v1/organizations/{organization_id}/insights/refresh",
                    headers=headers,
                    json={},
                )
                row["event_status"] = refresh.status_code
                row["event_detail"] = refresh.text[:200]
            elif trigger == "scheduled":
                from app.domains.automation.runtime import dispatch_scheduled

                db = _review_session()
                try:
                    count = dispatch_scheduled(db)
                    row["event_status"] = 200
                    row["scheduled_dispatched"] = count
                finally:
                    db.close()
            elif trigger == "manual_trigger":
                run = client.post(
                    f"{base}/workflows/{workflow_id}/runs",
                    headers=headers,
                    json={
                        "input": {
                            "note": "manual event substitute authorized for this template",
                        }
                    },
                )
                row["event_status"] = run.status_code
                row["event_id"] = run.json().get("id") if run.status_code < 400 else None
            else:
                row["class"] = "FAIL"
                row["error"] = f"unsupported trigger {trigger}"
                client.post(f"{base}/workflows/{workflow_id}/deactivate", headers=headers)
                results.append(row)
                continue
        except Exception as exc:  # noqa: BLE001 - evidence capture
            row["class"] = "FAIL"
            row["error"] = str(exc)[:300]
            client.post(f"{base}/workflows/{workflow_id}/deactivate", headers=headers)
            results.append(row)
            continue

        detail = _wait_run(client, headers, base, workflow_id)
        if detail is None:
            # Fallback: inspect DB for any run created by this workflow.
            db = _review_session()
            try:
                run = db.scalar(
                    select(AutomationStudioRun)
                    .where(AutomationStudioRun.workflow_id == uuid.UUID(workflow_id))
                    .order_by(AutomationStudioRun.created_at.desc())
                )
                if run is not None:
                    detail = {
                        "id": str(run.id),
                        "state": run.state.value if hasattr(run.state, "value") else str(run.state),
                        "trigger_type": run.trigger_type,
                    }
            finally:
                db.close()
        if detail is None:
            row["class"] = "FAIL"
            row["error"] = "no run observed after event trigger"
        else:
            state = detail.get("state")
            row["run_id"] = detail.get("id")
            row["run_state"] = state
            row["run_trigger_type"] = detail.get("trigger_type")
            if state in {"succeeded", "awaiting_approval"}:
                row["class"] = "PASS"
            else:
                row["class"] = "FAIL"
                row["error"] = f"unexpected run state {state}"

        # Approval boundary for templates that pause.
        if row.get("run_state") == "awaiting_approval" and row.get("run_id"):
            approvals = client.get(
                f"/api/v1/organizations/{organization_id}/approvals?status=pending",
                headers=headers,
            )
            row["pending_approvals"] = (
                approvals.json().get("total")
                if approvals.status_code < 400 and isinstance(approvals.json(), dict)
                else approvals.status_code
            )

        client.post(f"{base}/workflows/{workflow_id}/deactivate", headers=headers)
        results.append(row)

    out = _REPO_ROOT / "var" / "review" / "automation-templates-evidence.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    failed = [row for row in results if row.get("class") == "FAIL"]
    out.write_text(
        json.dumps({"templates": results, "failed": len(failed)}, indent=2), encoding="utf-8"
    )
    print(f"evidence={out} failed={len(failed)}/{len(results)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
