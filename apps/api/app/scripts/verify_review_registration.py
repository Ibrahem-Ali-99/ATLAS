"""Temporarily exercise self-service registration against the review API.

Requires ATLAS_SELF_SERVICE_REGISTRATION_ENABLED=true on the running review API.
The caller restores the original review configuration after this script exits.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

import httpx

from app.scripts.review_client import _REPO_ROOT, load_review_env, review_api_base


def _mailpit_messages(base: str = "http://127.0.0.1:8026") -> list[dict[str, object]]:
    response = httpx.get(f"{base}/api/v1/messages", timeout=30.0)
    response.raise_for_status()
    payload = response.json()
    return list(payload.get("messages") or [])


def _token_from_mail(recipient: str, path: str) -> str | None:
    for message in _mailpit_messages():
        to_list = message.get("To") or []
        addresses = {
            str(item.get("Address") or item.get("address") or "").lower()
            for item in to_list
            if isinstance(item, dict)
        }
        if recipient.lower() not in addresses:
            continue
        message_id = message.get("ID") or message.get("id")
        if not message_id:
            continue
        detail = httpx.get(f"http://127.0.0.1:8026/api/v1/message/{message_id}", timeout=30.0)
        if detail.status_code >= 400:
            continue
        body = detail.json()
        text = f"{body.get('Text') or ''}\n{body.get('HTML') or ''}"
        match = re.search(rf"{re.escape(path)}[^\s\"']*token=([A-Za-z0-9._\-]+)", text)
        if match:
            return match.group(1)
        match = re.search(r"token=([A-Za-z0-9._\-]+)", text)
        if match:
            return match.group(1)
    return None


def main() -> int:
    load_review_env()
    api = review_api_base()
    client = httpx.Client(base_url=api, timeout=120.0, follow_redirects=True)
    stamp = uuid.uuid4().hex[:10]
    email = f"lifecycle.{stamp}@atlas-review.example"
    password = f"Rv-Lifecycle-{stamp}-Ok!"
    steps: dict[str, object] = {}

    # Confirm registration is enabled on this process.
    probe = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": "Lifecycle Reviewer",
            "terms_acknowledged": True,
        },
    )
    if probe.status_code == 403 or (
        probe.status_code == 422
        and "registration" in probe.text.lower()
        and "disabled" in probe.text.lower()
    ):
        steps["registration_enabled"] = {
            "class": "BLOCKED",
            "detail": "Self-service registration is disabled on the running API",
            "status_code": probe.status_code,
        }
        _write(steps)
        print(f"evidence={_out()} blocked=registration_disabled")
        return 1
    if probe.status_code >= 400:
        steps["register"] = {
            "class": "FAIL",
            "status_code": probe.status_code,
            "detail": probe.text[:300],
        }
        _write(steps)
        return 1
    steps["register"] = {"class": "PASS", "email": email}

    token = _token_from_mail(email, "/verify-email")
    if not token:
        steps["verify_email_token"] = {"class": "FAIL", "detail": "Mailpit token missing"}
        _write(steps)
        return 1
    verified = client.post("/api/v1/auth/verify-email", json={"token": token})
    steps["verify_email"] = {
        "class": "PASS" if verified.status_code < 400 else "FAIL",
        "status_code": verified.status_code,
        "detail": verified.text[:200],
    }
    if verified.status_code >= 400:
        _write(steps)
        return 1

    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    steps["login"] = {
        "class": "PASS" if login.status_code < 400 else "FAIL",
        "status_code": login.status_code,
    }
    if login.status_code >= 400:
        _write(steps)
        return 1
    csrf = login.json()["csrf_token"]
    headers = {"X-CSRF-Token": csrf}

    workspace = client.post(
        "/api/v1/organizations",
        headers={**headers, "Idempotency-Key": f"lifecycle-org-{stamp}"},
        json={
            "name": f"Lifecycle Workspace {stamp}",
            "industry": "General business",
            "team_size_range": "1-5",
            "timezone": "UTC",
            "locale": "en-US",
            "default_currency": "USD",
            "goals": ["customers_sales"],
            "industry_pack_id": "general-business",
        },
    )
    steps["workspace_create"] = {
        "class": "PASS" if workspace.status_code < 400 else "FAIL",
        "status_code": workspace.status_code,
        "detail": workspace.text[:300],
    }
    if workspace.status_code >= 400:
        _write(steps)
        return 1
    org = workspace.json().get("organization") or workspace.json()
    organization_id = org.get("id")
    steps["workspace_id"] = organization_id

    onboarding = client.patch(
        f"/api/v1/organizations/{organization_id}/onboarding",
        headers=headers,
        json={
            "name": org.get("name") or f"Lifecycle Workspace {stamp}",
            "industry": "General business",
            "team_size_range": "1-5",
            "timezone": "UTC",
            "locale": "en-US",
            "default_currency": "USD",
            "goals": ["customers_sales"],
            "completed": True,
        },
    )
    steps["onboarding"] = {
        "class": "PASS" if onboarding.status_code < 400 else "FAIL",
        "status_code": onboarding.status_code,
        "detail": onboarding.text[:200],
    }

    invitee = f"invitee.{stamp}@atlas-review.example"
    invite = client.post(
        f"/api/v1/organizations/{organization_id}/invitations",
        headers=headers,
        json={"email": invitee, "role": "staff"},
    )
    steps["invitation"] = {
        "class": "PASS" if invite.status_code < 400 else "FAIL",
        "status_code": invite.status_code,
        "detail": invite.text[:200],
    }

    # Password recovery for the newly registered account.
    client.post("/api/v1/auth/logout", headers=headers)
    forgot = client.post("/api/v1/auth/forgot-password", json={"email": email})
    steps["forgot_password"] = {
        "class": "PASS" if forgot.status_code < 400 else "FAIL",
        "status_code": forgot.status_code,
    }
    reset_token = _token_from_mail(email, "/reset-password")
    if not reset_token:
        steps["reset_token"] = {"class": "FAIL", "detail": "reset token missing"}
        _write(steps)
        return 1
    new_password = f"Rv-Recovered-{stamp}-Ok!"
    reset = client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "password": new_password},
    )
    steps["reset_password"] = {
        "class": "PASS" if reset.status_code < 400 else "FAIL",
        "status_code": reset.status_code,
        "detail": reset.text[:200],
    }
    relogin = client.post("/api/v1/auth/login", json={"email": email, "password": new_password})
    steps["login_after_reset"] = {
        "class": "PASS" if relogin.status_code < 400 else "FAIL",
        "status_code": relogin.status_code,
    }

    # Tenant isolation: owner.review must not see the disposable workspace companies by default slug.
    owner_email = "owner.review@atlas-review.example"
    # Isolation check via unauthorized org access using lifecycle session against Summit Lane.
    csrf2 = relogin.json()["csrf_token"]
    summit = "0c5b1574-20a6-4ae0-9bb6-d81f28f5eb5c"
    denied = client.get(
        f"/api/v1/organizations/{summit}/companies",
        headers={"X-CSRF-Token": csrf2},
    )
    steps["tenant_isolation"] = {
        "class": "PASS" if denied.status_code in {401, 403, 404} else "FAIL",
        "status_code": denied.status_code,
        "probe_org": summit,
        "actor": email,
    }

    failed = [
        name for name, row in steps.items() if isinstance(row, dict) and row.get("class") == "FAIL"
    ]
    _write({"steps": steps, "failed": failed, "actor": email, "organization_id": organization_id})
    print(f"evidence={_out()} failed={len(failed)} actor={email}")
    return 1 if failed else 0


def _out() -> Path:
    return _REPO_ROOT / "var" / "review" / "registration-lifecycle-evidence.json"


def _write(payload: dict[str, object]) -> None:
    path = _out()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
