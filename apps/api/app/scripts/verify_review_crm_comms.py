"""CRM + basic inbox qualification against a disposable review workspace.

Uses Northwind (`northwind`) so Summit Lane Group remains the recording workspace.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from app.scripts.review_client import (
    _REPO_ROOT,
    load_review_env,
    review_api_base,
    review_owner_credentials,
)

ORG_NAME = "Northwind"
ORG_SLUG = "northwind"
EVIDENCE_PATH = _REPO_ROOT / "var" / "review" / "crm-comms-evidence.json"


def _step(name: str, status: str, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"status": status, **extra}
    return {name: payload}


def _ok(response: httpx.Response) -> bool:
    return 200 <= response.status_code < 300


def _open_qualification_session(
    *,
    timeout: float = 90.0,
) -> tuple[httpx.Client, str, dict[str, str], str]:
    load_review_env()
    email, password = review_owner_credentials()
    client = httpx.Client(base_url=review_api_base(), timeout=timeout, follow_redirects=True)
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    login.raise_for_status()
    csrf = login.json()["csrf_token"]
    me = client.get("/api/v1/auth/me", headers={"X-CSRF-Token": csrf})
    me.raise_for_status()
    memberships = me.json().get("memberships") or []
    match = next(
        (row for row in memberships if row.get("organization_name") == ORG_NAME),
        None,
    )
    if match is None:
        match = next(
            (row for row in memberships if row.get("organization_slug") == ORG_SLUG),
            None,
        )
    if match is None:
        raise RuntimeError(
            f"Could not resolve review org by name={ORG_NAME!r} or slug={ORG_SLUG!r}"
        )
    organization_id = match["organization_id"]
    headers = {"X-CSRF-Token": csrf, "X-Organization-Id": organization_id}
    return client, organization_id, headers, match.get("organization_name") or ORG_NAME


def main() -> int:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = uuid.uuid4().hex[:8]
    marker = f"rvw-crm-{stamp}-{run_id}"
    steps: dict[str, Any] = {}
    ids: dict[str, Any] = {"run_stamp": marker}

    try:
        client, organization_id, headers, org_name = _open_qualification_session()
    except Exception as exc:  # noqa: BLE001 — evidence must capture login failures
        evidence = {
            "api_base": review_api_base(),
            "organization_name": ORG_NAME,
            "run_stamp": marker,
            "steps": {**_step("login", "FAIL", error=str(exc)[:500])},
            "ids": ids,
            "overall": "FAIL",
        }
        EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
        print(f"evidence={EVIDENCE_PATH} overall=FAIL")
        return 1

    base = f"/api/v1/organizations/{organization_id}"
    ids["organization_id"] = organization_id
    steps.update(
        _step(
            "login",
            "PASS",
            organization_id=organization_id,
            organization_name=org_name,
            organization_slug=ORG_SLUG,
        )
    )

    def record(
        name: str,
        response: httpx.Response,
        *,
        id_key: str | None = None,
        id_from: str = "id",
    ) -> dict | None:
        if not _ok(response):
            steps.update(
                _step(
                    name,
                    "FAIL",
                    status_code=response.status_code,
                    detail=response.text[:400],
                )
            )
            return None
        body: dict | list | None
        try:
            body = response.json() if response.content else None
        except Exception:  # noqa: BLE001
            body = None
        extra: dict[str, Any] = {"status_code": response.status_code}
        if isinstance(body, dict):
            if id_key:
                value = body.get(id_from)
                if value is not None:
                    ids[id_key] = value
                    extra[id_key] = value
            for key in ("id", "lead_id", "inquiry_id", "conversation_id", "public_id", "created"):
                if key in body and body[key] is not None:
                    extra[key] = body[key]
        steps.update(_step(name, "PASS", **extra))
        return body if isinstance(body, dict) else None

    # --- create CRM records ---
    record(
        "create_company",
        client.post(
            f"{base}/companies",
            headers=headers,
            json={
                "name": f"{marker} Company",
                "website": "https://example.invalid/review-crm",
                "industry": "Review QA",
                "notes": f"Created by verify_review_crm_comms ({marker})",
            },
        ),
        id_key="company_id",
    )
    company_id = ids.get("company_id")

    record(
        "create_contact",
        client.post(
            f"{base}/contacts",
            headers=headers,
            json={
                "full_name": f"{marker} Contact",
                "email": f"{marker}@example.invalid",
                "title": "Review Contact",
                "company_id": company_id,
            },
        ),
        id_key="contact_id",
    )
    contact_id = ids.get("contact_id")

    record(
        "create_lead",
        client.post(
            f"{base}/leads",
            headers=headers,
            json={
                "title": f"{marker} Lead",
                "status": "new",
                "source": "review-script",
                "company_id": company_id,
                "contact_id": contact_id,
                "notes": f"Primary lead for {marker}",
            },
        ),
        id_key="lead_id",
    )
    lead_id = ids.get("lead_id")

    record(
        "create_inquiry",
        client.post(
            f"{base}/inquiries",
            headers=headers,
            json={
                "subject": f"{marker} Inquiry",
                "body": f"Qualification inquiry body for {marker}",
                "company_id": company_id,
                "lead_id": lead_id,
            },
        ),
        id_key="inquiry_id",
    )
    inquiry_id = ids.get("inquiry_id")

    stages_resp = client.get(f"{base}/pipeline/stages", headers=headers)
    stage_key = "new"
    if _ok(stages_resp):
        stage_rows = stages_resp.json() or []
        if stage_rows:
            stage_key = stage_rows[0].get("key") or "new"
        steps.update(_step("list_pipeline_stages", "PASS", count=len(stage_rows), stage=stage_key))
    else:
        steps.update(
            _step(
                "list_pipeline_stages",
                "FAIL",
                status_code=stages_resp.status_code,
                detail=stages_resp.text[:200],
            )
        )

    record(
        "create_opportunity",
        client.post(
            f"{base}/opportunities",
            headers=headers,
            json={
                "title": f"{marker} Opportunity",
                "value": 12500,
                "currency": "USD",
                "stage": stage_key,
                "company_id": company_id,
                "contact_id": contact_id,
                "lead_id": lead_id,
            },
        ),
        id_key="opportunity_id",
    )
    opportunity_id = ids.get("opportunity_id")

    record(
        "create_task",
        client.post(
            f"{base}/workflow-tasks",
            headers=headers,
            json={
                "title": f"{marker} Task",
                "description": f"Follow up for {marker}",
                "lead_id": lead_id,
                "contact_id": contact_id,
                "opportunity_id": opportunity_id,
                "priority": "normal",
            },
        ),
        id_key="task_id",
    )
    task_id = ids.get("task_id")

    # --- updates ---
    if company_id:
        record(
            "update_company",
            client.patch(
                f"{base}/companies/{company_id}",
                headers=headers,
                json={"notes": f"Updated notes {marker}", "industry": "Review QA Updated"},
            ),
            id_key="company_id",
        )
    else:
        steps.update(_step("update_company", "FAIL", error="missing company_id"))

    if contact_id:
        record(
            "update_contact",
            client.patch(
                f"{base}/contacts/{contact_id}",
                headers=headers,
                json={"title": "Review Contact Updated", "phone": "+15555550100"},
            ),
            id_key="contact_id",
        )
    else:
        steps.update(_step("update_contact", "FAIL", error="missing contact_id"))

    if lead_id:
        record(
            "update_lead",
            client.patch(
                f"{base}/leads/{lead_id}",
                headers=headers,
                json={"status": "contacted", "notes": f"Contacted during {marker}"},
            ),
            id_key="lead_id",
        )
    else:
        steps.update(_step("update_lead", "FAIL", error="missing lead_id"))

    if inquiry_id:
        record(
            "update_inquiry",
            client.patch(
                f"{base}/inquiries/{inquiry_id}",
                headers=headers,
                json={"subject": f"{marker} Inquiry Updated"},
            ),
            id_key="inquiry_id",
        )
    else:
        steps.update(_step("update_inquiry", "FAIL", error="missing inquiry_id"))

    if opportunity_id:
        record(
            "update_opportunity",
            client.patch(
                f"{base}/opportunities/{opportunity_id}",
                headers=headers,
                json={"value": 15000, "probability": 0.4},
            ),
            id_key="opportunity_id",
        )
    else:
        steps.update(_step("update_opportunity", "FAIL", error="missing opportunity_id"))

    if task_id:
        record(
            "update_task",
            client.patch(
                f"{base}/workflow-tasks/{task_id}",
                headers=headers,
                json={"status": "in_progress", "priority": "high"},
            ),
            id_key="task_id",
        )
    else:
        steps.update(_step("update_task", "FAIL", error="missing task_id"))

    # --- search / filter lists ---
    search_calls: list[tuple[str, str, dict[str, str | int]]] = [
        ("search_companies", f"{base}/companies", {"q": marker, "page_size": 20}),
        ("search_contacts", f"{base}/contacts", {"q": marker, "page_size": 20}),
        ("search_leads", f"{base}/leads", {"q": marker, "page_size": 20}),
        ("search_inquiries", f"{base}/inquiries", {"q": marker, "page_size": 20}),
        ("filter_leads_status", f"{base}/leads", {"status": "contacted", "page_size": 20}),
        ("list_opportunities", f"{base}/opportunities", {}),
        ("list_tasks", f"{base}/workflow-tasks", {}),
        ("list_inbox", f"{base}/inbox", {"q": marker, "assigned": "all", "channel": "all"}),
    ]
    for name, path, params in search_calls:
        response = client.get(path, headers=headers, params=params)
        if not _ok(response):
            steps.update(
                _step(
                    name,
                    "FAIL",
                    status_code=response.status_code,
                    detail=response.text[:300],
                )
            )
            continue
        payload = response.json()
        if isinstance(payload, dict):
            items = payload.get("items") or []
            total = payload.get("total", len(items))
            found = any(marker in json.dumps(row, default=str) for row in items)
            ok = found if name.startswith("search_") else True
            steps.update(_step(name, "PASS" if ok else "FAIL", total=total, matched=found))
        elif isinstance(payload, list):
            found = any(marker in json.dumps(row, default=str) for row in payload)
            ok = found if name.startswith("search_") else True
            steps.update(_step(name, "PASS" if ok else "FAIL", total=len(payload), matched=found))
        else:
            steps.update(_step(name, "FAIL", error="unexpected payload"))

    # --- lead convert (separate lead so primary opportunity linkage stays intact) ---
    record(
        "create_convert_lead",
        client.post(
            f"{base}/leads",
            headers=headers,
            json={
                "title": f"{marker} Convert Lead",
                "status": "new",
                "source": "review-script-convert",
                "company_id": company_id,
                "contact_id": contact_id,
            },
        ),
        id_key="convert_lead_id",
    )
    convert_lead_id = ids.get("convert_lead_id")
    if convert_lead_id:
        record(
            "convert_lead",
            client.post(f"{base}/leads/{convert_lead_id}/convert", headers=headers),
            id_key="converted_opportunity_id",
        )
    else:
        steps.update(_step("convert_lead", "FAIL", error="missing convert_lead_id"))

    # --- inbox conversation + CRM intake via website chat widget ---
    widget_resp = client.get(f"{base}/inbox/widget", headers=headers)
    public_id: str | None = None
    if _ok(widget_resp) and widget_resp.json():
        public_id = widget_resp.json().get("public_id")
        if public_id:
            ids["widget_public_id"] = public_id
        steps.update(_step("get_widget", "PASS", public_id=public_id))
    else:
        steps.update(
            _step(
                "get_widget",
                "PASS" if _ok(widget_resp) else "FAIL",
                status_code=widget_resp.status_code,
                detail="no existing widget" if _ok(widget_resp) else widget_resp.text[:200],
            )
        )

    if not public_id:
        ensure = client.put(
            f"{base}/inbox/widget",
            headers=headers,
            json={
                "allowed_domains": [],
                "welcome_message": "Review qualification chat",
                "operating_mode": "human_review",
                "enabled": True,
            },
        )
        body = record("ensure_widget", ensure, id_key="widget_public_id", id_from="public_id")
        public_id = (body or {}).get("public_id") or ids.get("widget_public_id")

    conversation_id: str | None = None
    if public_id:
        session = client.post(
            f"/api/v1/widget/{public_id}/sessions",
            headers={"Origin": "http://127.0.0.1:3020"},
        )
        session_body = record(
            "create_inbox_conversation",
            session,
            id_key="conversation_id",
            id_from="conversation_id",
        )
        if session_body:
            conversation_id = session_body.get("conversation_id")
            token = session_body.get("session_token")
            if conversation_id and token:
                message = client.post(
                    f"/api/v1/widget/{public_id}/sessions/{token}/messages",
                    headers={"Origin": "http://127.0.0.1:3020"},
                    json={
                        "message": f"Review inbox message for {marker}",
                        "client_message_id": f"{marker}-msg",
                    },
                )
                record("post_inbox_message", message)
                if contact_id:
                    link = client.patch(
                        f"{base}/inbox/{conversation_id}/contact",
                        headers=headers,
                        json={"contact_id": contact_id},
                    )
                    record("link_inbox_contact", link)
                intake = client.post(
                    f"{base}/inbox/{conversation_id}/crm-intake",
                    headers=headers,
                    json={"title": f"{marker} Inbox Intake"},
                )
                intake_body = record("crm_intake", intake)
                if intake_body:
                    if intake_body.get("lead_id"):
                        ids["intake_lead_id"] = intake_body["lead_id"]
                    if intake_body.get("inquiry_id"):
                        ids["intake_inquiry_id"] = intake_body["inquiry_id"]
        else:
            steps.update(_step("crm_intake", "FAIL", error="conversation not created"))
    else:
        steps.update(_step("create_inbox_conversation", "FAIL", error="widget unavailable"))
        steps.update(_step("crm_intake", "FAIL", error="widget unavailable"))

    # Soft inbox list after creating conversation
    if conversation_id:
        listed = client.get(
            f"{base}/inbox",
            headers=headers,
            params={"channel": "webchat", "assigned": "all"},
        )
        if _ok(listed):
            rows = listed.json() or []
            found = any(str(row.get("id")) == str(conversation_id) for row in rows)
            steps.update(
                _step(
                    "filter_inbox_webchat",
                    "PASS" if found else "FAIL",
                    total=len(rows),
                    matched=found,
                )
            )
        else:
            steps.update(
                _step(
                    "filter_inbox_webchat",
                    "FAIL",
                    status_code=listed.status_code,
                    detail=listed.text[:200],
                )
            )

    client.close()

    required = [
        "login",
        "create_company",
        "create_contact",
        "create_lead",
        "create_inquiry",
        "create_opportunity",
        "create_task",
        "update_company",
        "update_contact",
        "update_lead",
        "update_inquiry",
        "update_opportunity",
        "update_task",
        "search_companies",
        "search_contacts",
        "search_leads",
        "search_inquiries",
        "convert_lead",
        "create_inbox_conversation",
        "crm_intake",
    ]
    failed = [name for name in required if steps.get(name, {}).get("status") != "PASS"]
    overall = "PASS" if not failed else "FAIL"
    evidence = {
        "api_base": review_api_base(),
        "organization_name": org_name,
        "organization_slug": ORG_SLUG,
        "organization_id": organization_id,
        "run_stamp": marker,
        "generated_at": datetime.now(UTC).isoformat(),
        "ids": ids,
        "steps": steps,
        "failed_steps": failed,
        "overall": overall,
    }
    EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    print(f"evidence={EVIDENCE_PATH} overall={overall} failed={len(failed)}")
    if failed:
        print("failed_steps=" + ",".join(failed))
    return 0 if overall == "PASS" else 1


if __name__ == "__main__":
    # Tiny settle so rapid re-runs do not collide on identical second stamps.
    time.sleep(0)
    raise SystemExit(main())
