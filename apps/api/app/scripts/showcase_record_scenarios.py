"""Drive deterministic Summit Lane scenarios for showcase fixture recording."""

# ruff: noqa: E501

from __future__ import annotations

import json
import time
from typing import Any, cast

import httpx

from app.scripts.finish_recording_corrections import (
    ASSISTANT_PROMPTS,
    _archive_noise,
    _ensure_campaign,
    _seed_assistant,
    _studio_demo,
)


def request_key(method: str, path: str) -> str:
    if "?" in path:
        return f"{method.upper()} {path}"
    return f"{method.upper()} {path.split('?', 1)[0]}"


def _ok(response: httpx.Response) -> bool:
    return 200 <= response.status_code < 300


def parse_sse_done(payload: str) -> dict[str, Any] | None:
    """Extract the JSON object from the final ``done`` SSE event."""
    data_lines: list[str] = []
    event_name = ""
    for line in payload.splitlines():
        if line.startswith("event:"):
            event_name = line.split(":", 1)[1].strip()
            data_lines = []
        elif line.startswith("data:") and event_name == "done":
            data_lines.append(line.split(":", 1)[1].strip())
        elif line == "" and event_name == "done" and data_lines:
            break
    if not data_lines:
        # fallback: last data line in stream
        for line in reversed(payload.splitlines()):
            if line.startswith("data:"):
                try:
                    return cast(dict[str, Any], json.loads(line.split(":", 1)[1].strip()))
                except json.JSONDecodeError:
                    return None
        return None
    try:
        return cast(dict[str, Any], json.loads("\n".join(data_lines)))
    except json.JSONDecodeError:
        return None


def record_stream_message(
    client: httpx.Client,
    org_id: str,
    headers: dict[str, str],
    conversation_id: str,
    content: str,
    stream_replays: dict[str, Any],
) -> dict[str, Any] | None:
    path = f"/api/v1/organizations/{org_id}/conversations/{conversation_id}/messages/stream"
    response = client.post(path, headers=headers, json={"content": content}, timeout=180.0)
    if not _ok(response):
        return None
    body = parse_sse_done(response.text)
    if body is None:
        return None
    key = f"{request_key('POST', path)}::{json.dumps({'content': content}, sort_keys=True)}"
    stream_replays[key] = body
    return body


def record_agent_run(
    client: httpx.Client,
    org_id: str,
    headers: dict[str, str],
    *,
    approve: bool | None,
) -> dict[str, Any]:
    """Start or reuse an agent run. ``approve=None`` leaves ``awaiting_approval`` when possible."""
    listed = client.get(
        f"/api/v1/organizations/{org_id}/agent-runs",
        headers=headers,
        params={"page": 1, "page_size": 20, "scope": "all"},
    )
    listed.raise_for_status()
    items = listed.json().get("items") or []
    run_id = ""
    inquiry_id = ""
    detail: dict[str, Any] | None = None
    for item in items:
        if item.get("status") in {"awaiting_approval", "completed", "running"}:
            run_id = item["id"]
            inquiry_id = item.get("inquiry_id") or ""
            break
    if not run_id:
        inquiries = client.get(
            f"/api/v1/organizations/{org_id}/inquiries",
            headers=headers,
            params={"page_size": 30},
        )
        inquiries.raise_for_status()
        last_error = ""
        for item in inquiries.json().get("items") or []:
            inquiry_id = item["id"]
            started = client.post(
                f"/api/v1/organizations/{org_id}/agent-runs",
                headers=headers,
                json={"inquiry_id": inquiry_id},
            )
            if started.status_code >= 400:
                last_error = started.text[:300]
                continue
            detail = started.json()
            run_id = detail["run"]["id"]
            if detail["run"]["status"] != "failed":
                break
        if not run_id:
            raise RuntimeError(f"Could not start agent run: {last_error}")

    for _ in range(40):
        polled = client.get(
            f"/api/v1/organizations/{org_id}/agent-runs/{run_id}",
            headers=headers,
        )
        polled.raise_for_status()
        detail = polled.json()
        status = detail["run"]["status"]
        if status == "awaiting_approval":
            if approve is None:
                return {
                    "run_id": run_id,
                    "inquiry_id": inquiry_id,
                    "status": status,
                    "event_count": len(detail.get("events") or []),
                    "mode": "checkpoint",
                }
            pending = client.get(
                f"/api/v1/organizations/{org_id}/approvals",
                headers=headers,
                params={"run_id": run_id, "status": "pending", "page_size": 20},
            )
            pending.raise_for_status()
            for approval in pending.json().get("items") or []:
                endpoint = "approve" if approve else "reject"
                client.post(
                    f"/api/v1/organizations/{org_id}/approvals/{approval['id']}/{endpoint}",
                    headers=headers,
                    json={"note": "Showcase fixture recording"},
                ).raise_for_status()
            if approve:
                resumed = client.post(
                    f"/api/v1/organizations/{org_id}/agent-runs/{run_id}/resume",
                    headers=headers,
                )
                resumed.raise_for_status()
                detail = resumed.json()
                continue
            polled = client.get(
                f"/api/v1/organizations/{org_id}/agent-runs/{run_id}",
                headers=headers,
            )
            polled.raise_for_status()
            detail = polled.json()
            return {
                "run_id": run_id,
                "inquiry_id": inquiry_id,
                "status": detail["run"]["status"],
                "event_count": len(detail.get("events") or []),
                "mode": "rejected",
            }
        if status in {"completed", "failed", "cancelled"}:
            break
        if status == "running":
            time.sleep(1.0)
            continue
        time.sleep(0.5)

    if detail is None:
        raise RuntimeError("agent run detail missing")
    return {
        "run_id": run_id,
        "inquiry_id": inquiry_id,
        "status": detail["run"]["status"],
        "event_count": len(detail.get("events") or []),
        "mode": "completed" if detail["run"]["status"] == "completed" else detail["run"]["status"],
    }


def record_studio_approval_rejection(
    client: httpx.Client,
    org_id: str,
    headers: dict[str, str],
) -> dict[str, Any]:
    """Create an approval-gated onboarding run and reject it — documents approval rejection, not recovery."""
    base = f"/api/v1/organizations/{org_id}/automation-studio"
    suffix = int(time.time()) % 100_000
    created = client.post(
        f"{base}/templates/client-onboarding-checklist/instantiate",
        headers=headers,
        json={
            "name": "Showcase onboarding failure probe",
            "slug": f"showcase-fail-{suffix}",
            "description": "Recording fixture: human rejection ends the run (approval_rejected).",
        },
    )
    created.raise_for_status()
    workflow_id = created.json()["id"]
    client.post(f"{base}/workflows/{workflow_id}/publish", headers=headers).raise_for_status()
    client.post(f"{base}/workflows/{workflow_id}/activate", headers=headers).raise_for_status()

    first = client.post(
        f"{base}/workflows/{workflow_id}/runs",
        headers=headers,
        json={"input": {}},
    )
    first.raise_for_status()
    fail_run_id = first.json()["id"]
    approval_id = None
    fail_state = first.json().get("state")
    for _ in range(30):
        detail = client.get(f"{base}/workflows/{workflow_id}/runs/{fail_run_id}", headers=headers)
        detail.raise_for_status()
        payload = detail.json()
        fail_state = payload.get("state")
        if fail_state == "awaiting_approval":
            approval_id = payload.get("approval_id")
            if approval_id is None:
                for step in payload.get("steps") or []:
                    output = step.get("output") or {}
                    if output.get("approval_id"):
                        approval_id = output["approval_id"]
                        break
            if approval_id:
                client.post(
                    f"/api/v1/organizations/{org_id}/approvals/{approval_id}/reject",
                    headers=headers,
                    json={"note": "Showcase recording: deliberate rejection"},
                ).raise_for_status()
        if fail_state in {"failed", "succeeded", "cancelled", "rejected"}:
            break
        time.sleep(1.0)

    final = client.get(f"{base}/workflows/{workflow_id}/runs/{fail_run_id}", headers=headers)
    final.raise_for_status()
    fail_state = final.json().get("state") or fail_state
    return {
        "workflow_id": workflow_id,
        "failure_run_id": fail_run_id,
        "failure_state": fail_state,
        "error_code": final.json().get("error_code"),
    }


def build_showcase_catalog(
    assistant_seed: list[dict[str, Any]],
    stream_replays: dict[str, Any],
    tool_names: list[str],
) -> dict[str, Any]:
    examples: list[dict[str, Any]] = []
    showcase_prompts = [
        {
            "id": "cold-chain-policy",
            "title": "Cold-chain policy",
            "prompt": "What does our warehouse policy require for cold-chain handling?",
            "module": "assistant",
            "kind": "recorded",
        },
        {
            "id": "urgent-follow-ups",
            "title": "Urgent follow-ups",
            "prompt": "What are the most urgent customer follow-ups today?",
            "module": "assistant",
            "kind": "recorded",
        },
        {
            "id": "keystone-summary",
            "title": "Keystone interactions",
            "prompt": "Summarize Keystone Holdings recent interactions and outstanding opportunities.",
            "module": "assistant",
            "kind": "recorded",
        },
        {
            "id": "unknown-policy",
            "title": "Unavailable topic (refusal)",
            "prompt": "What is our Glacier-class satellite uplink policy?",
            "module": "assistant",
            "kind": "unsupported",
            "response": "That topic is not part of the recorded Summit Lane showcase. "
            "Use the listed example questions or open Knowledge to browse stored documents.",
        },
        {
            "id": "agent-checkpoint",
            "title": "Agent execution timeline",
            "prompt": "Open Agent Runs to inspect the recorded inquiry workflow.",
            "module": "agent-runs",
            "kind": "navigation",
        },
        {
            "id": "studio-runs",
            "title": "Automation Studio runs",
            "prompt": "Open Automation Studio to inspect a successful handoff run and an approval-rejection example.",
            "module": "automation-studio",
            "kind": "navigation",
        },
    ]
    for row in assistant_seed:
        if not row.get("ok") or not row.get("conversation_id"):
            continue
        title = str(row.get("title") or "")
        match = next((p for p in ASSISTANT_PROMPTS if p[0] == title), None)
        if not match:
            continue
        examples.append(
            {
                "conversation_id": row["conversation_id"],
                "title": title,
                "first_question": match[1],
                "follow_up": match[2],
                "sources": row.get("sources", 0),
            }
        )
    return {
        "visitor_examples": showcase_prompts,
        "assistant_threads": examples,
        "stream_replay_count": len(stream_replays),
        "business_tools": tool_names,
    }


def run_showcase_scenarios(
    client: httpx.Client,
    org_id: str,
    headers: dict[str, str],
) -> dict[str, Any]:
    from app.domains.assistant.tools import registry as tool_registry

    evidence: dict[str, Any] = {"organization_id": org_id}
    stream_replays: dict[str, Any] = {}

    evidence["conversations_archived"] = _archive_noise(client, org_id, headers)
    evidence["campaign"] = _ensure_campaign(client, org_id, headers)
    evidence["studio_success"] = _studio_demo(client, org_id, headers)
    evidence["studio_approval_rejection"] = record_studio_approval_rejection(
        client, org_id, headers
    )
    evidence["assistant_seed"] = _seed_assistant(client, org_id, headers)

    primary_conversation = ""
    for row in evidence["assistant_seed"]:
        if not row.get("ok"):
            continue
        conversation_id = row["conversation_id"]
        if row.get("title") == "Cold-chain policy":
            primary_conversation = conversation_id
        elif not primary_conversation:
            primary_conversation = conversation_id
        match = next((p for p in ASSISTANT_PROMPTS if p[0] == row.get("title")), None)
        if match:
            record_stream_message(
                client, org_id, headers, conversation_id, match[1], stream_replays
            )
            record_stream_message(
                client, org_id, headers, conversation_id, match[2], stream_replays
            )

    refusal_conversation = client.post(
        f"/api/v1/organizations/{org_id}/conversations",
        headers=headers,
        json={"title": "Showcase refusal example"},
    )
    if _ok(refusal_conversation):
        cid = refusal_conversation.json()["id"]
        record_stream_message(
            client,
            org_id,
            headers,
            cid,
            "What is our Glacier-class satellite uplink policy?",
            stream_replays,
        )
        evidence["refusal_conversation_id"] = cid

    evidence["agent_checkpoint"] = record_agent_run(client, org_id, headers, approve=None)
    evidence["agent_completed"] = record_agent_run(client, org_id, headers, approve=True)

    tool_names = sorted(tool_registry().keys())
    evidence["catalog"] = build_showcase_catalog(
        evidence["assistant_seed"],
        stream_replays,
        tool_names,
    )
    evidence["stream_replays"] = stream_replays
    evidence["primary_conversation_id"] = primary_conversation
    return evidence
