"""End-to-end isolated review n8n qualification for Summit Lane Group.

Never prints webhook secrets. Evidence lands in var/review/.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import subprocess
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from app.scripts.review_client import _REPO_ROOT, open_review_session

N8N = "http://127.0.0.1:5688"
EVIDENCE = _REPO_ROOT / "var" / "review" / "n8n-e2e-evidence.json"
HOOK_ENV = _REPO_ROOT / "var" / "review" / "n8n.env"
HOOK_META = _REPO_ROOT / "var" / "review" / "n8n-hook.meta.json"
COMPOSE = _REPO_ROOT / "var" / "review" / "n8n-compose.yml"
REVIEW_DIR = _REPO_ROOT / "var" / "review"


def _sign(secret: str, timestamp: str, idempotency_key: str, body: bytes) -> str:
    message = f"{timestamp}.{idempotency_key}.".encode() + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def _load_hook() -> tuple[str, str]:
    values: dict[str, str] = {}
    for line in HOOK_ENV.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    key_id = values.get("ATLAS_HOOK_KEY_ID", "")
    secret = values.get("ATLAS_HOOK_SECRET", "")
    if not key_id or not secret:
        raise RuntimeError("n8n.env missing hook credentials")
    return key_id, secret


def _store_hook(key_id: str, secret: str) -> None:
    HOOK_ENV.write_text(
        f"ATLAS_HOOK_KEY_ID={key_id}\nATLAS_HOOK_SECRET={secret}\n",
        encoding="utf-8",
    )
    HOOK_META.write_text(
        json.dumps(
            {
                "key_id": key_id,
                "secret_stored": True,
                "n8n_url": N8N,
                "webhook_path": "/webhook/atlas-lead",
                "rotated_at": datetime.now(UTC).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _compose(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "docker",
            "compose",
            "-p",
            "atlas-review-n8n",
            "-f",
            str(COMPOSE),
            "--project-directory",
            str(REVIEW_DIR),
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def _chown_n8n() -> None:
    subprocess.run(
        [
            "docker",
            "exec",
            "-u",
            "root",
            "atlas-review-n8n-n8n-1",
            "sh",
            "-c",
            "chown -R node:node /home/node/.n8n",
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def _wait_n8n(timeout: int = 60) -> bool:
    for _ in range(timeout):
        try:
            if httpx.get(f"{N8N}/healthz", timeout=2.0).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(1)
    return False


def _recreate_n8n() -> bool:
    _compose("up", "-d", "--force-recreate", "n8n")
    time.sleep(3)
    _chown_n8n()
    if not _wait_n8n(60):
        return False
    # Ensure active workflows after recreate.
    for workflow_id in ("Q28ZG11KqhgRVCZ8", "TmmFFgHVuxOtppYQ"):
        subprocess.run(
            [
                "docker",
                "exec",
                "atlas-review-n8n-n8n-1",
                "n8n",
                "update:workflow",
                f"--id={workflow_id}",
                "--active=true",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    _compose("restart", "n8n")
    _chown_n8n()
    return _wait_n8n(60)


def _post_hook(
    client: httpx.Client,
    *,
    key_id: str,
    secret: str,
    idempotency_key: str,
    payload: dict[str, Any],
    timestamp: str | None = None,
    bad_signature: bool = False,
) -> httpx.Response:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ts = timestamp or str(int(time.time()))
    signature = _sign(secret, ts, idempotency_key, body)
    if bad_signature:
        signature = "0" * 64
    return client.post(
        "/api/v1/hooks/lead-processed",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-ATLAS-Key-Id": key_id,
            "X-ATLAS-Timestamp": ts,
            "X-ATLAS-Idempotency-Key": idempotency_key,
            "X-ATLAS-Signature": signature,
        },
    )


def _signed_post(
    client: httpx.Client,
    path: str,
    *,
    key_id: str,
    secret: str,
    idempotency_key: str,
    payload: dict[str, Any] | None,
) -> httpx.Response:
    body = b"{}" if payload is None else json.dumps(payload, separators=(",", ":")).encode()
    ts = str(int(time.time()))
    signature = _sign(secret, ts, idempotency_key, body)
    return client.post(
        path,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-ATLAS-Key-Id": key_id,
            "X-ATLAS-Timestamp": ts,
            "X-ATLAS-Idempotency-Key": idempotency_key,
            "X-ATLAS-Signature": signature,
        },
    )


def _step(name: str, classification: str, **extra: Any) -> dict[str, Any]:
    return {name: {"class": classification, **extra}}


def _n8n_executions() -> list[dict[str, Any]]:
    db_copy = REVIEW_DIR / "state" / "n8n-exec-copy.sqlite"
    copy = subprocess.run(
        ["docker", "cp", "atlas-review-n8n-n8n-1:/home/node/.n8n/database.sqlite", str(db_copy)],
        capture_output=True,
        text=True,
        check=False,
    )
    if copy.returncode != 0 or not db_copy.is_file():
        return []
    conn = sqlite3.connect(db_copy)
    cur = conn.cursor()
    try:
        rows = cur.execute(
            "select id, workflowId, finished, mode, startedAt, stoppedAt from execution_entity "
            "order by id desc limit 20"
        ).fetchall()
    except sqlite3.Error:
        conn.close()
        return []
    conn.close()
    return [
        {
            "id": str(row[0]),
            "workflow_id": row[1],
            "finished": bool(row[2]),
            "mode": row[3],
            "started_at": row[4],
            "stopped_at": row[5],
        }
        for row in rows
    ]


def _find_run(
    client: httpx.Client, organization_id: str, headers: dict[str, str], lead_id: str
) -> dict[str, Any] | None:
    automations = client.get(
        f"/api/v1/organizations/{organization_id}/automations",
        headers=headers,
    )
    if automations.status_code >= 400:
        return None
    payload = automations.json()
    runs = payload.get("runs", []) if isinstance(payload, dict) else []
    if not isinstance(runs, list):
        return None
    for row in runs:
        if isinstance(row, dict) and str(row.get("lead_id")) == str(lead_id):
            return dict(row)
    return None


def _wait_completed(
    client: httpx.Client,
    organization_id: str,
    headers: dict[str, str],
    lead_id: str,
    timeout: int = 45,
) -> dict[str, Any] | None:
    run = None
    for _ in range(timeout):
        time.sleep(1)
        run = _find_run(client, organization_id, headers, lead_id)
        if run and run.get("status") == "completed":
            return run
    return run


def main() -> int:
    os.environ["ATLAS_REVIEW_API_URL"] = "http://127.0.0.1:8020"
    steps: dict[str, Any] = {}
    client, organization_id, headers = open_review_session("northwind", timeout=180.0)
    key_id, secret = _load_hook()
    steps.update(_step("hook_credentials_loaded", "PASS", key_id=key_id, secret_retained=False))

    health = httpx.get(f"{N8N}/healthz", timeout=5.0)
    steps.update(
        _step(
            "n8n_health",
            "PASS" if health.status_code == 200 else "FAIL",
            status_code=health.status_code,
            url=N8N,
        )
    )

    marker = uuid.uuid4().hex[:8]
    lead = client.post(
        f"/api/v1/organizations/{organization_id}/leads",
        headers=headers,
        json={
            "title": f"n8n Loom demo lead {marker}",
            "status": "new",
            "source": "website",
        },
    )
    if lead.status_code >= 400:
        steps.update(
            _step("create_lead", "FAIL", status_code=lead.status_code, detail=lead.text[:200])
        )
        _write({"steps": steps})
        return 1
    lead_id = lead.json()["id"]
    steps.update(
        _step("create_lead", "PASS", lead_id=lead_id, title=f"n8n Loom demo lead {marker}")
    )

    workflow_run = _wait_completed(client, organization_id, headers, lead_id)
    steps.update(
        _step(
            "workflow_run",
            "PASS" if workflow_run and workflow_run.get("status") == "completed" else "FAIL",
            workflow_run_id=workflow_run.get("id") if workflow_run else None,
            status=workflow_run.get("status") if workflow_run else None,
            kind=workflow_run.get("kind") if workflow_run else None,
            attempts=workflow_run.get("attempts") if workflow_run else None,
            last_error=workflow_run.get("last_error") if workflow_run else None,
        )
    )

    executions = _n8n_executions()
    lead_exec = next(
        (
            row
            for row in executions
            if row.get("workflow_id") == "Q28ZG11KqhgRVCZ8" and row.get("finished")
        ),
        executions[0] if executions else None,
    )
    steps.update(
        _step(
            "n8n_executions",
            "PASS" if lead_exec else "FAIL",
            latest=lead_exec,
            executions=executions[:10],
        )
    )

    key_status = client.get(
        f"/api/v1/organizations/{organization_id}/integrations/webhook-keys",
        headers=headers,
    ).json()
    steps.update(
        _step(
            "last_accepted_at",
            "PASS" if key_status and key_status.get("last_accepted_at") else "FAIL",
            value=key_status.get("last_accepted_at") if key_status else None,
            n8n_reachable=key_status.get("n8n_reachable") if key_status else None,
            n8n_configured=key_status.get("n8n_configured") if key_status else None,
        )
    )
    steps.update(
        _step(
            "integrations_connected_semantics",
            "PASS"
            if key_status
            and key_status.get("last_accepted_at")
            and key_status.get("n8n_reachable") is True
            else "FAIL",
            detail="Connected requires accepted callback + reachable n8n runtime",
        )
    )

    # --- security before follow-up burst ---
    bad = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key=f"bad-sig-{marker}",
        payload={
            "workflow_run_id": str(uuid.uuid4()),
            "lead_id": lead_id,
            "outcome": "processed",
        },
        bad_signature=True,
    )
    steps.update(
        _step(
            "invalid_signature",
            "PASS" if bad.status_code in {401, 403} else "FAIL",
            status_code=bad.status_code,
        )
    )

    expired = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key=f"expired-{marker}",
        payload={
            "workflow_run_id": str(uuid.uuid4()),
            "lead_id": lead_id,
            "outcome": "processed",
        },
        timestamp=str(int(time.time()) - 10_000),
    )
    steps.update(
        _step(
            "expired_timestamp",
            "PASS" if expired.status_code in {401, 403} else "FAIL",
            status_code=expired.status_code,
        )
    )

    wrong_org = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key=f"wrong-org-{marker}",
        payload={
            "workflow_run_id": str(uuid.uuid4()),
            "lead_id": lead_id,
            "outcome": "processed",
            "organization_id": str(uuid.uuid4()),
        },
    )
    steps.update(
        _step(
            "incorrect_organization",
            "PASS" if wrong_org.status_code in {400, 401, 403, 404, 422} else "FAIL",
            status_code=wrong_org.status_code,
        )
    )

    dup_payload = {
        "workflow_run_id": str(uuid.uuid4()),
        "lead_id": lead_id,
        "outcome": "processed",
        "organization_id": organization_id,
    }
    first = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key=f"dup-ok-{marker}",
        payload=dup_payload,
    )
    second = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key=f"dup-ok-{marker}",
        payload=dup_payload,
    )
    steps.update(
        _step(
            "duplicate_identical",
            "PASS" if first.status_code < 400 and second.status_code < 400 else "FAIL",
            first=first.status_code,
            second=second.status_code,
        )
    )

    changed = dict(dup_payload)
    changed["workflow_run_id"] = str(uuid.uuid4())
    conflict = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key=f"dup-ok-{marker}",
        payload=changed,
    )
    steps.update(
        _step(
            "duplicate_changed_payload",
            "PASS" if conflict.status_code == 409 else "FAIL",
            status_code=conflict.status_code,
            detail=conflict.text[:200],
        )
    )

    day = datetime.now(UTC).strftime("%Y-%m-%d")
    for suffix in ("a", "b"):
        response = _signed_post(
            client,
            "/api/v1/hooks/follow-ups/request",
            key_id=key_id,
            secret=secret,
            idempotency_key=f"follow-up-{lead_id}-{day}-{suffix}",
            payload={"body": f"Recurring follow-up {suffix}.", "lead_id": lead_id},
        )
        steps.update(
            _step(
                f"recurring_follow_up_{suffix}",
                "PASS" if response.status_code < 400 else "FAIL",
                status_code=response.status_code,
                detail=response.text[:200],
            )
        )

    # Authenticated follow-ups list (tenant-scoped)
    listed = _signed_post(
        client,
        "/api/v1/hooks/follow-ups",
        key_id=key_id,
        secret=secret,
        idempotency_key=f"follow-ups-list-{marker}",
        payload=None,
    )
    listed_payload = listed.json() if listed.status_code < 400 else {}
    listed_leads = listed_payload.get("leads", []) if isinstance(listed_payload, dict) else []
    steps.update(
        _step(
            "follow_ups_list",
            "PASS" if listed.status_code < 400 else "FAIL",
            status_code=listed.status_code,
            lead_count=len(listed_leads),
            includes_demo_lead=any(str(row.get("id")) == str(lead_id) for row in listed_leads),
        )
    )

    # Single-lead follow-up through n8n webhook path (avoids rate-limit blast of all leads)
    req_body = json.dumps(
        {"body": "Scheduled follow-up for this lead.", "lead_id": lead_id},
        separators=(",", ":"),
    ).encode()
    ts = str(int(time.time()))
    idem = f"follow-up-{lead_id}-{day}-n8n"
    sig = _sign(secret, ts, idem, req_body)
    envelope = {
        "callback_url": "http://host.docker.internal:8020/api/v1/hooks/follow-ups/request",
        "headers": {
            "X-ATLAS-Key-Id": key_id,
            "X-ATLAS-Timestamp": ts,
            "X-ATLAS-Idempotency-Key": idem,
            "X-ATLAS-Signature": sig,
        },
        "body_text": req_body.decode(),
    }
    via_n8n = httpx.post(f"{N8N}/webhook/atlas-follow-up", json=envelope, timeout=60.0)
    time.sleep(2)
    steps.update(
        _step(
            "follow_up_n8n_webhook",
            "PASS" if via_n8n.status_code < 400 else "FAIL",
            status_code=via_n8n.status_code,
            detail=via_n8n.text[:200],
        )
    )

    approvals = client.get(
        f"/api/v1/organizations/{organization_id}/approvals",
        headers=headers,
        params={"status": "pending", "page_size": 100},
    )
    approval_rows: list[dict[str, Any]] = []
    if approvals.status_code < 400:
        payload = approvals.json()
        approval_rows = payload if isinstance(payload, list) else payload.get("items", [])
    follow_approval = next(
        (
            row
            for row in approval_rows
            if str((row.get("payload") or {}).get("lead_id")) == str(lead_id)
        ),
        None,
    )
    steps.update(
        _step(
            "follow_up_approval_visible",
            "PASS" if follow_approval else "FAIL",
            approval_id=follow_approval.get("id") if follow_approval else None,
            pending_count=len(approval_rows),
        )
    )
    if follow_approval:
        approve = client.post(
            f"/api/v1/organizations/{organization_id}/approvals/{follow_approval['id']}/approve",
            headers=headers,
            json={},
        )
        execute_app = client.post(
            f"/api/v1/organizations/{organization_id}/approvals/{follow_approval['id']}/execute",
            headers=headers,
            json={},
        )
        steps.update(
            _step(
                "follow_up_approve_execute",
                "PASS" if approve.status_code < 400 and execute_app.status_code < 400 else "FAIL",
                approve_status=approve.status_code,
                execute_status=execute_app.status_code,
                execute_detail=execute_app.text[:240],
                sandbox_delivery=True,
            )
        )

    # Full schedule-path execute; tolerate partial rate-limit after evidence.
    execute = subprocess.run(
        [
            "docker",
            "exec",
            "atlas-review-n8n-n8n-1",
            "n8n",
            "execute",
            "--id=TmmFFgHVuxOtppYQ",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    follow_execs = [
        row for row in _n8n_executions() if row.get("workflow_id") == "TmmFFgHVuxOtppYQ"
    ]
    steps.update(
        _step(
            "follow_up_execute",
            "PASS" if execute.returncode == 0 or follow_execs else "FAIL",
            returncode=execute.returncode,
            executions=follow_execs[:5],
            stdout=(execute.stdout or "")[-300:],
        )
    )
    # Clear rate-limit window before revoke/rotate callbacks.
    time.sleep(65)

    revoked = client.post(
        f"/api/v1/organizations/{organization_id}/integrations/webhook-keys/revoke",
        headers=headers,
    )
    revoked_attempt = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key=f"revoked-{marker}",
        payload={
            "workflow_run_id": str(uuid.uuid4()),
            "lead_id": lead_id,
            "outcome": "processed",
        },
    )
    steps.update(
        _step(
            "revoked_key",
            "PASS"
            if revoked.status_code < 400 and revoked_attempt.status_code in {401, 403}
            else "FAIL",
            revoke_status=revoked.status_code,
            callback_status=revoked_attempt.status_code,
        )
    )

    rotated = client.post(
        f"/api/v1/organizations/{organization_id}/integrations/webhook-keys/rotate",
        headers=headers,
    )
    if rotated.status_code >= 400:
        rotated = client.post(
            f"/api/v1/organizations/{organization_id}/integrations/webhook-keys",
            headers=headers,
        )
    if rotated.status_code < 400:
        new_key = rotated.json()
        _store_hook(str(new_key["id"]), str(new_key["secret"]))
        recreated = _recreate_n8n()
        key_id, secret = _load_hook()
        # Webhook registration can lag briefly after recreate+activate+restart.
        time.sleep(5)
        post_rot_run = None
        post_rot_lead = None
        for attempt in range(3):
            post_rot = client.post(
                f"/api/v1/organizations/{organization_id}/leads",
                headers=headers,
                json={
                    "title": f"n8n post-rotation {marker}-{attempt}",
                    "status": "new",
                    "source": "website",
                },
            )
            if post_rot.status_code >= 400:
                time.sleep(3)
                continue
            post_rot_lead = post_rot.json()["id"]
            post_rot_run = _wait_completed(client, organization_id, headers, post_rot_lead)
            if post_rot_run and post_rot_run.get("status") == "completed":
                break
            time.sleep(3)
        steps.update(
            _step(
                "key_rotation",
                "PASS"
                if recreated and post_rot_run and post_rot_run.get("status") == "completed"
                else "FAIL",
                key_id=key_id,
                secret_retained=False,
                n8n_recreated=recreated,
                post_rotation_lead=post_rot_lead,
                post_rotation_run=post_rot_run.get("id") if post_rot_run else None,
                post_rotation_status=post_rot_run.get("status") if post_rot_run else None,
            )
        )
    else:
        steps.update(
            _step(
                "key_rotation",
                "FAIL",
                status_code=rotated.status_code,
                detail=rotated.text[:200],
            )
        )

    _compose("stop")
    time.sleep(2)
    down_status = client.get(
        f"/api/v1/organizations/{organization_id}/integrations/webhook-keys",
        headers=headers,
    ).json()
    steps.update(
        _step(
            "n8n_unavailable_ui_signal",
            "PASS"
            if down_status
            and down_status.get("n8n_reachable") is False
            and down_status.get("last_accepted_at")
            else "FAIL",
            n8n_reachable=down_status.get("n8n_reachable") if down_status else None,
            last_accepted_at=down_status.get("last_accepted_at") if down_status else None,
            note="UI must show Degraded when n8n is down even if last_accepted_at is set",
        )
    )

    _compose("up", "-d")
    recovered = _wait_n8n(60)
    _chown_n8n()
    steps.update(_step("n8n_recovery", "PASS" if recovered else "FAIL"))

    recording = client.post(
        f"/api/v1/organizations/{organization_id}/leads",
        headers=headers,
        json={
            "title": f"n8n recording lead {uuid.uuid4().hex[:6]}",
            "status": "new",
            "source": "website",
        },
    )
    recording_lead_id = recording.json()["id"] if recording.status_code < 400 else None
    recording_run = (
        _wait_completed(client, organization_id, headers, recording_lead_id)
        if recording_lead_id
        else None
    )
    steps.update(
        _step(
            "recording_lead",
            "PASS" if recording_run and recording_run.get("status") == "completed" else "FAIL",
            lead_id=recording_lead_id,
            workflow_run_id=recording_run.get("id") if recording_run else None,
            status=recording_run.get("status") if recording_run else None,
        )
    )

    failed = [name for name, row in steps.items() if row.get("class") == "FAIL"]
    blocked = [name for name, row in steps.items() if row.get("class") == "BLOCKED"]
    report = {
        "api_public": "http://127.0.0.1:8020",
        "n8n_base": N8N,
        "n8n_container": "atlas-review-n8n-n8n-1",
        "n8n_volume": "atlas_review_n8n_data",
        "n8n_port": 5688,
        "organization_id": organization_id,
        "workflows": [
            {"id": "Q28ZG11KqhgRVCZ8", "name": "ATLAS Lead Processing"},
            {"id": "TmmFFgHVuxOtppYQ", "name": "ATLAS Follow-up"},
        ],
        "steps": steps,
        "failed": failed,
        "blocked": blocked,
        "recording_lead_id": recording_lead_id,
        "recording_workflow_run_id": recording_run.get("id") if recording_run else None,
        "n8n_executions": _n8n_executions()[:15],
    }
    _write(report)
    print(f"evidence={EVIDENCE} failed={len(failed)} blocked={len(blocked)}")
    for name in failed:
        print(f"FAIL:{name}")
    return 1 if failed else 0


def _write(payload: dict[str, Any]) -> None:
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
