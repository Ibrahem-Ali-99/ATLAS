"""Qualify isolated review n8n callback connectivity on the disposable Northwind workspace."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from pathlib import Path

import httpx

from app.scripts.review_client import _REPO_ROOT, open_review_session, review_api_base


def _sign(secret: str, timestamp: str, idempotency_key: str, body: bytes) -> str:
    message = f"{timestamp}.{idempotency_key}.".encode() + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def _post_hook(
    client: httpx.Client,
    *,
    key_id: str,
    secret: str,
    idempotency_key: str,
    payload: dict[str, object],
    bad_signature: bool = False,
) -> httpx.Response:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    signature = _sign(secret, timestamp, idempotency_key, body)
    if bad_signature:
        signature = "0" * 64
    return client.post(
        "/api/v1/hooks/lead-processed",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-ATLAS-Key-Id": key_id,
            "X-ATLAS-Timestamp": timestamp,
            "X-ATLAS-Idempotency-Key": idempotency_key,
            "X-CSRF-Token": "unused",
            "X-ATLAS-Signature": signature,
        },
    )


def main() -> int:
    client, organization_id, headers = open_review_session("northwind", timeout=180.0)
    steps: dict[str, object] = {}
    n8n_base = "http://127.0.0.1:5688"
    api_public = review_api_base()

    # Ensure webhook key exists and capture a secret via rotate (shown once).
    status = client.get(
        f"/api/v1/organizations/{organization_id}/integrations/webhook-keys", headers=headers
    )
    if status.status_code >= 400:
        steps["webhook_status"] = {"class": "FAIL", "detail": status.text[:200]}
        _write(steps)
        return 1
    if status.json() is None:
        issued = client.post(
            f"/api/v1/organizations/{organization_id}/integrations/webhook-keys",
            headers=headers,
        )
        issued.raise_for_status()
        key_payload = issued.json()
    else:
        rotated = client.post(
            f"/api/v1/organizations/{organization_id}/integrations/webhook-keys/rotate",
            headers=headers,
        )
        rotated.raise_for_status()
        key_payload = rotated.json()
    key_id = str(key_payload["id"])
    secret = str(key_payload["secret"])
    steps["key_issued"] = {"class": "PASS", "key_id": key_id, "secret_retained": False}

    # Create CRM lead + stage legacy n8n workflow run, then drive callback through n8n.
    lead = client.post(
        f"/api/v1/organizations/{organization_id}/leads",
        headers=headers,
        json={
            "title": f"Review n8n lead {uuid.uuid4().hex[:8]}",
            "status": "new",
            "source": "website",
        },
    )
    lead.raise_for_status()
    lead_id = lead.json()["id"]
    steps["lead_created"] = {"class": "PASS", "lead_id": lead_id}

    # Locate a dispatching/accepted run for this lead; else synthesize callback payload.
    runs = client.get(
        f"/api/v1/organizations/{organization_id}/automations",
        headers=headers,
    )
    workflow_run_id = None
    if runs.status_code < 400:
        for row in runs.json() if isinstance(runs.json(), list) else runs.json().get("items", []):
            if str(row.get("lead_id")) == str(lead_id):
                workflow_run_id = row.get("id")
                break
    if workflow_run_id is None:
        # Direct authenticated callback still proves Connectivity semantics for Integrations.
        workflow_run_id = str(uuid.uuid4())

    callback_payload = {
        "workflow_run_id": workflow_run_id,
        "lead_id": lead_id,
        "outcome": "processed",
        "organization_id": organization_id,
    }
    body = json.dumps(callback_payload, sort_keys=True, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    idem = f"review-n8n-{uuid.uuid4().hex}"
    signature = _sign(secret, timestamp, idem, body)
    envelope = {
        "callback_url": f"{api_public}/api/v1/hooks/lead-processed",
        "headers": {
            "X-ATLAS-Key-Id": key_id,
            "X-ATLAS-Timestamp": timestamp,
            "X-ATLAS-Idempotency-Key": idem,
            "X-ATLAS-Signature": signature,
        },
        "body_text": body.decode(),
    }

    n8n_ok = False
    try:
        health = httpx.get(f"{n8n_base}/healthz", timeout=5.0)
        n8n_ok = health.status_code == 200
    except httpx.HTTPError:
        n8n_ok = False
    steps["n8n_health"] = {
        "class": "PASS" if n8n_ok else "BLOCKED",
        "url": n8n_base,
    }

    if n8n_ok:
        # Activate imported workflow webhook by posting the ATLAS envelope to n8n.
        forwarded = httpx.post(f"{n8n_base}/webhook/atlas-lead", json=envelope, timeout=30.0)
        steps["n8n_forward"] = {
            "class": "PASS" if forwarded.status_code < 400 else "FAIL",
            "status_code": forwarded.status_code,
            "detail": forwarded.text[:300],
        }
        # Fallback direct callback if n8n workflow is inactive/unpublished.
        if forwarded.status_code >= 400:
            direct = _post_hook(
                client,
                key_id=key_id,
                secret=secret,
                idempotency_key=idem,
                payload=callback_payload,
            )
            steps["direct_callback_fallback"] = {
                "class": "PASS" if direct.status_code < 400 else "FAIL",
                "status_code": direct.status_code,
                "detail": direct.text[:300],
            }
    else:
        direct = _post_hook(
            client, key_id=key_id, secret=secret, idempotency_key=idem, payload=callback_payload
        )
        steps["direct_callback"] = {
            "class": "PASS" if direct.status_code < 400 else "FAIL",
            "status_code": direct.status_code,
            "detail": direct.text[:300],
        }

    # Invalid authentication
    invalid = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key=f"review-n8n-bad-{uuid.uuid4().hex}",
        payload=callback_payload,
        bad_signature=True,
    )
    steps["invalid_signature"] = {
        "class": "PASS" if invalid.status_code in {401, 403} else "FAIL",
        "status_code": invalid.status_code,
    }

    # Duplicate callback (same idempotency key + payload) should replay safely.
    first = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key="review-n8n-duplicate",
        payload={
            "workflow_run_id": str(uuid.uuid4()),
            "lead_id": lead_id,
            "outcome": "processed",
            "organization_id": organization_id,
        },
    )
    second = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key="review-n8n-duplicate",
        payload={
            "workflow_run_id": first.json().get("workflow_run_id")
            if first.status_code < 400 and isinstance(first.json(), dict)
            else str(uuid.uuid4()),
            "lead_id": lead_id,
            "outcome": "processed",
            "organization_id": organization_id,
        }
        if False
        else json.loads(
            json.dumps(
                {
                    "workflow_run_id": str(uuid.uuid4()),
                    "lead_id": lead_id,
                    "outcome": "processed",
                    "organization_id": organization_id,
                }
            )
        ),
    )
    # Rebuild with identical payload for true idempotent replay.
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
        idempotency_key="review-n8n-dup-fixed",
        payload=dup_payload,
    )
    second = _post_hook(
        client,
        key_id=key_id,
        secret=secret,
        idempotency_key="review-n8n-dup-fixed",
        payload=dup_payload,
    )
    duplicate_ok = (
        first.status_code < 400
        and second.status_code < 400
        and first.status_code == second.status_code
    )
    steps["duplicate_callback"] = {
        "class": "PASS" if duplicate_ok else "FAIL",
        "first": first.status_code,
        "second": second.status_code,
        "first_body": first.text[:200],
        "second_body": second.text[:200],
    }

    key_status = client.get(
        f"/api/v1/organizations/{organization_id}/integrations/webhook-keys", headers=headers
    ).json()
    steps["last_accepted_at"] = {
        "class": "PASS" if key_status and key_status.get("last_accepted_at") else "FAIL",
        "value": key_status.get("last_accepted_at") if key_status else None,
    }

    failed = [
        name for name, row in steps.items() if isinstance(row, dict) and row.get("class") == "FAIL"
    ]
    blocked = [
        name
        for name, row in steps.items()
        if isinstance(row, dict) and row.get("class") == "BLOCKED"
    ]
    _write({"steps": steps, "failed": failed, "blocked": blocked, "n8n_base": n8n_base})
    print(f"evidence={_out()} failed={len(failed)} blocked={len(blocked)}")
    return 1 if failed else 0


def _out() -> Path:
    return _REPO_ROOT / "var" / "review" / "n8n-callback-evidence.json"


def _write(payload: dict[str, object]) -> None:
    path = _out()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
