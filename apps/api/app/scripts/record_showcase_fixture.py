"""Record deterministic showcase fixtures from an isolated Summit Lane workspace.

Writes showcase/fixtures/snapshot.json, manifest.json, and api-inventory.json.
Requires PostgreSQL on POSTGRES_HOST (default 127.0.0.1).
"""

# ruff: noqa: E501

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.scripts.showcase_record_inventory import bootstrap_requests, scenario_detail_requests
from app.scripts.showcase_record_scenarios import run_showcase_scenarios

_REPO_ROOT = Path(__file__).resolve().parents[4]
_FIXTURE_DIR = _REPO_ROOT / "showcase" / "fixtures"
_RECORD_PORT = os.environ.get("ATLAS_SHOWCASE_RECORD_PORT", "8025")


def _request_key(method: str, path: str) -> str:
    return f"{method.upper()} {path.split('?')[0]}" + (
        f"?{path.split('?', 1)[1]}" if "?" in path else ""
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_head() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=_REPO_ROOT, text=True
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def _prepare_database(db_name: str) -> None:
    from tests.bootstrap import ensure_database, postgres_url

    ensure_database(db_name, require_new=True)
    url = postgres_url(db_name)
    os.environ["ALEMBIC_DATABASE_URL"] = url
    os.environ["ATLAS_DATABASE_URL"] = url
    os.environ["ATLAS_ENVIRONMENT"] = "development"
    os.environ["ATLAS_LLM_PROVIDER"] = "double"
    os.environ["ATLAS_LLM_API_KEY"] = ""
    os.environ["ATLAS_EMBEDDING_PROVIDER"] = "double"
    os.environ["ATLAS_EMBEDDING_API_KEY"] = ""
    os.environ["ATLAS_EMAIL_MODE"] = "sandbox"
    os.environ["ATLAS_BILLING_PROVIDER"] = "sandbox"
    os.environ["ATLAS_PUBLIC_DEMO"] = "false"
    os.environ["ATLAS_E2E_SKIP_MAILPIT"] = "1"
    storage = _REPO_ROOT / "var" / db_name / "uploads"
    models = _REPO_ROOT / "var" / db_name / "models"
    storage.mkdir(parents=True, exist_ok=True)
    models.mkdir(parents=True, exist_ok=True)
    os.environ["ATLAS_STORAGE_DIR"] = str(storage)
    os.environ["ATLAS_MODEL_DIR"] = str(models)

    from alembic.config import Config

    from alembic import command
    from app.core.config import get_settings

    get_settings.cache_clear()
    command.upgrade(Config("alembic.ini"), "head")
    get_settings.cache_clear()

    from app.core.database import SessionLocal
    from app.scripts.populate_review_flagship import populate_flagship
    from app.scripts.seed import SeedSettings, seed_identity

    db = SessionLocal()
    try:
        seed_identity(db, SeedSettings())
        db.commit()
        populate_flagship(db, reset=True)
    finally:
        db.close()


def _start_api(db_name: str) -> subprocess.Popen[bytes]:
    os.environ["ATLAS_SHOWCASE_RECORD_DATABASE"] = db_name
    os.environ["ATLAS_E2E_DATABASE_NAME"] = db_name
    os.environ["ATLAS_E2E_API_PORT"] = _RECORD_PORT
    os.environ["ATLAS_E2E_PROVIDER_TRANSPORT"] = "1"
    env = os.environ.copy()
    api_root = _REPO_ROOT / "apps" / "api"
    python = sys.executable
    return subprocess.Popen(
        [python, "-m", "app.scripts.e2e_server"],
        cwd=api_root,
        env=env,
    )


def _wait_api(base: str, proc: subprocess.Popen[bytes], timeout: float = 120.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("Showcase record API exited before readiness")
        try:
            if httpx.get(f"{base}/api/v1/ready", timeout=2.0).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"API not ready at {base}")


def _login(client: httpx.Client, email: str, password: str) -> tuple[str, dict[str, Any]]:
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    login.raise_for_status()
    payload = login.json()
    csrf = payload["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    me = client.get("/api/v1/auth/me", headers=headers)
    me.raise_for_status()
    return csrf, me.json()


def _record_get(
    client: httpx.Client,
    headers: dict[str, str],
    path: str,
    store: dict[str, Any],
    misses: list[str],
) -> None:
    key = _request_key("GET", path)
    if key in store:
        return
    response = client.get(path, headers=headers)
    if response.status_code >= 400:
        misses.append(f"{key} -> {response.status_code}")
        return
    try:
        body = response.json()
    except json.JSONDecodeError:
        body = response.text
    store[key] = {"status": response.status_code, "body": body}


def _conversation_list_body(store: dict[str, Any], org_id: str) -> list[dict[str, Any]] | None:
    for query in ("retention=active", "scope=active"):
        conv_key = _request_key("GET", f"/api/v1/organizations/{org_id}/conversations?{query}")
        conv_body = store.get(conv_key, {}).get("body")
        if isinstance(conv_body, list) and conv_body:
            return conv_body
        if isinstance(conv_body, dict):
            items = conv_body.get("items")
            if isinstance(items, list) and items:
                return items
    return None


def _discover_refs(org_id: str, store: dict[str, Any]) -> dict[str, str]:
    refs: dict[str, str] = {}
    conv_body = _conversation_list_body(store, org_id)
    if conv_body:
        refs["conversation_id"] = conv_body[0]["id"]
    inbox_key = _request_key("GET", f"/api/v1/organizations/{org_id}/inbox")
    inbox_body = store.get(inbox_key, {}).get("body")
    if isinstance(inbox_body, list) and inbox_body:
        refs["inbox_id"] = inbox_body[0]["id"]
    runs_key = _request_key("GET", f"/api/v1/organizations/{org_id}/agent-runs?page=1&scope=all")
    runs_body = store.get(runs_key, {}).get("body", {})
    items = runs_body.get("items") if isinstance(runs_body, dict) else None
    if items:
        refs["agent_run_id"] = items[0]["id"]
    studio_key = _request_key("GET", f"/api/v1/organizations/{org_id}/automation-studio/workflows")
    studio_body = store.get(studio_key, {}).get("body")
    if isinstance(studio_body, list) and studio_body:
        refs["workflow_id"] = studio_body[0]["id"]
    insights_key = _request_key(
        "GET", f"/api/v1/organizations/{org_id}/insights?page=1&page_size=50&status=open"
    )
    insight_page = store.get(insights_key, {}).get("body", {})
    insight_items = insight_page.get("items") if isinstance(insight_page, dict) else None
    if insight_items:
        refs["insight_id"] = insight_items[0]["id"]
    for docs_query in (
        "page=1&page_size=100&include_archived=false",
        "page=1&page_size=100",
    ):
        docs_key = _request_key("GET", f"/api/v1/organizations/{org_id}/documents?{docs_query}")
        docs_body = store.get(docs_key, {}).get("body", {})
        doc_items = docs_body.get("items") if isinstance(docs_body, dict) else None
        if not doc_items:
            continue
        warehouse = next(
            (doc for doc in doc_items if doc.get("title") == "Warehouse service overview"),
            doc_items[0],
        )
        refs["document_id"] = warehouse["id"]
        break
    return refs


def _run_summit_prep(base: str, csrf: str, org_id: str) -> None:
    """Best-effort API enrichment; database already has flagship seed."""
    os.environ.setdefault("ATLAS_REVIEW_API_URL", base)
    try:
        from app.scripts import prepare_summit_recording_workspace

        prepare_summit_recording_workspace.main()
    except Exception as exc:  # noqa: BLE001 — recording continues with seeded data
        print(f"summit prep skipped: {exc}", file=sys.stderr)


def neutralize_tokens(value: Any) -> Any:
    """Replace every recorded CSRF token; responses carry their own copies."""

    if isinstance(value, dict):
        return {
            key: "showcase-recorded-csrf-not-valid" if key == "csrf_token" else neutralize_tokens(v)
            for key, v in value.items()
        }
    if isinstance(value, list):
        return [neutralize_tokens(item) for item in value]
    return value


def main() -> int:
    forced = os.environ.get("ATLAS_SHOWCASE_RECORD_DATABASE", "")
    if forced and re.fullmatch(r"atlas_e2e_[0-9a-f]{32}", forced):
        db_name = forced
    else:
        db_name = f"atlas_e2e_{uuid.uuid4().hex}"

    _FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    _prepare_database(db_name)
    proc = _start_api(db_name)
    base = f"http://127.0.0.1:{_RECORD_PORT}"
    responses: dict[str, Any] = {}
    misses: list[str] = []
    traces: list[dict[str, Any]] = []
    session: dict[str, Any] = {}
    org_id = ""
    refs: dict[str, str] = {}
    stream_replays: dict[str, Any] = {}
    catalog: dict[str, Any] = {}
    scenario_evidence: dict[str, Any] = {}

    try:
        _wait_api(base, proc)
        email = os.environ.get("SEED_ADMIN_EMAIL", "admin@example.com")
        password = os.environ.get("SEED_ADMIN_PASSWORD", "change-me-admin")
        with httpx.Client(base_url=base, timeout=120.0, follow_redirects=True) as client:
            csrf, session = _login(client, email, password)
            headers = {"X-CSRF-Token": csrf}
            memberships = session.get("memberships") or []
            flagship = next(
                (m for m in memberships if m.get("organization_slug") == "atlas-demo"),
                memberships[0] if memberships else None,
            )
            if not flagship:
                raise RuntimeError("No organization membership after seed")
            org_id = flagship["organization_id"]
            _run_summit_prep(base, csrf, org_id)
            try:
                scenario_evidence = run_showcase_scenarios(client, org_id, headers)
                stream_replays = dict(scenario_evidence.get("stream_replays") or {})
                catalog = dict(scenario_evidence.get("catalog") or {})
                traces.append(
                    {
                        "scenario": "interactive",
                        "evidence": {
                            key: scenario_evidence.get(key)
                            for key in (
                                "studio_success",
                                "studio_approval_rejection",
                                "agent_checkpoint",
                                "agent_completed",
                                "assistant_seed",
                            )
                        },
                    }
                )
            except Exception as exc:  # noqa: BLE001
                print(f"showcase scenarios partial: {exc}", file=sys.stderr)
                traces.append({"scenario": "interactive", "error": str(exc)[:500]})

            for item in bootstrap_requests(org_id):
                _record_get(client, headers, item.path_template, responses, misses)
            refs = _discover_refs(org_id, responses)
            studio_bundle = scenario_evidence.get("studio_approval_rejection") or {}
            studio_success = scenario_evidence.get("studio_success") or {}
            studio_success_wid = studio_success.get("workflow_id")
            if isinstance(studio_success_wid, str):
                refs["studio_success_workflow_id"] = studio_success_wid
                success_run_id = studio_success.get("run_id")
                if isinstance(success_run_id, str):
                    refs["studio_success_run_id"] = success_run_id
                    refs["studio_run_id"] = success_run_id
            studio_bundle_wid = studio_bundle.get("workflow_id")
            if isinstance(studio_bundle_wid, str):
                refs["workflow_id"] = studio_bundle_wid
                failure_run_id = studio_bundle.get("failure_run_id")
                if isinstance(failure_run_id, str):
                    refs["studio_failure_run_id"] = failure_run_id
            if refs.get("workflow_id"):
                runs_path = (
                    f"/api/v1/organizations/{org_id}/automation-studio/workflows/"
                    f"{refs['workflow_id']}/runs"
                )
                _record_get(client, headers, runs_path, responses, misses)
                runs_body = responses.get(_request_key("GET", runs_path), {}).get("body", {})
                run_items = runs_body.get("items") if isinstance(runs_body, dict) else None
                if run_items and not refs.get("studio_failure_run_id"):
                    refs["studio_failure_run_id"] = run_items[0]["id"]
            agent_checkpoint = scenario_evidence.get("agent_checkpoint") or {}
            agent_completed = scenario_evidence.get("agent_completed") or {}
            agent_run_id = agent_checkpoint.get("run_id") or agent_completed.get("run_id")
            if isinstance(agent_run_id, str):
                refs["agent_run_id"] = agent_run_id
            primary_conversation_id = scenario_evidence.get("primary_conversation_id")
            assistant_conversation_id = (
                primary_conversation_id
                if isinstance(primary_conversation_id, str)
                else refs.get("conversation_id")
            )
            if isinstance(assistant_conversation_id, str):
                refs["assistant_conversation_id"] = assistant_conversation_id
            conv_rows = _conversation_list_body(responses, org_id) or []
            refs["conversation_ids"] = [
                row["id"] for row in conv_rows if isinstance(row, dict) and row.get("id")
            ]
            campaigns_key = _request_key("GET", f"/api/v1/organizations/{org_id}/campaigns")
            campaigns_body = responses.get(campaigns_key, {}).get("body")
            campaign_rows = campaigns_body if isinstance(campaigns_body, list) else None
            for item in scenario_detail_requests(org_id, refs):
                _record_get(client, headers, item.path_template, responses, misses)
            if campaign_rows:
                for row in campaign_rows:
                    cid = row.get("id") if isinstance(row, dict) else None
                    if not isinstance(cid, str):
                        continue
                    _record_get(
                        client,
                        headers,
                        f"/api/v1/organizations/{org_id}/campaigns/{cid}/deliveries?offset=0",
                        responses,
                        misses,
                    )
            success_wid = refs.get("studio_success_workflow_id")
            success_rid = refs.get("studio_success_run_id")
            if success_wid:
                _record_get(
                    client,
                    headers,
                    f"/api/v1/organizations/{org_id}/automation-studio/workflows/{success_wid}/runs",
                    responses,
                    misses,
                )
                runs_key = _request_key(
                    "GET",
                    f"/api/v1/organizations/{org_id}/automation-studio/workflows/{success_wid}/runs",
                )
                listed = responses.get(runs_key, {}).get("body", {})
                items = listed.get("items") if isinstance(listed, dict) else None
                resolved_rid = success_rid
                if items:
                    resolved_rid = items[0].get("id") or success_rid
                if resolved_rid:
                    _record_get(
                        client,
                        headers,
                        f"/api/v1/organizations/{org_id}/automation-studio/workflows/{success_wid}/runs/{resolved_rid}",
                        responses,
                        misses,
                    )

            traces.append(
                {
                    "scenario": "bootstrap",
                    "organization_id": org_id,
                    "organization_slug": flagship.get("organization_slug"),
                    "organization_name": flagship.get("organization_name"),
                    "recorded_keys": len(responses),
                    "misses": len(misses),
                }
            )

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()

    if isinstance(catalog, dict) and refs.get("assistant_conversation_id"):
        catalog = {
            **catalog,
            "primary_conversation_id": refs["assistant_conversation_id"],
        }
    snapshot = {
        "version": 1,
        "session": session,
        "organization_id": org_id,
        "responses": responses,
        "scenarios": {
            "assistant_conversation_id": refs.get("assistant_conversation_id")
            or refs.get("conversation_id"),
            "agent_run_id": refs.get("agent_run_id"),
            "studio_workflow_id": refs.get("workflow_id"),
            "studio_run_id": refs.get("studio_run_id"),
            "studio_failure_run_id": refs.get("studio_failure_run_id"),
            "studio_success_workflow_id": refs.get("studio_success_workflow_id"),
            "studio_success_run_id": refs.get("studio_success_run_id"),
            "insight_id": refs.get("insight_id"),
            "inbox_id": refs.get("inbox_id"),
            "document_id": refs.get("document_id"),
            "catalog": catalog,
        },
        "stream_replays": stream_replays,
    }
    snapshot_path = _FIXTURE_DIR / "snapshot.json"
    snapshot_path.write_text(
        json.dumps(neutralize_tokens(snapshot), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    inventory = {
        "requests": [item.__dict__ for item in bootstrap_requests("{org_id}")],
        "detail_requests": [item.__dict__ for item in scenario_detail_requests("{org_id}", {})],
        "misses": misses,
    }
    inventory_path = _FIXTURE_DIR / "api-inventory.json"
    inventory_path.write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")

    captured_at = datetime.now(UTC).isoformat()
    manifest = {
        "captured_at": captured_at,
        "source_commit": _git_head(),
        "dataset": "summit-lane-atlas-demo",
        "providers": {
            "llm": "double",
            "embedding": "double",
            "billing": "sandbox",
            "email": "sandbox",
        },
        "organization_slug": "atlas-demo",
        "organization_name": "Summit Lane Group",
        "fixture_sha256": {
            "snapshot.json": _sha256_file(snapshot_path),
            "api-inventory.json": _sha256_file(inventory_path),
        },
        "recording_database": db_name,
        "scenario_traces": traces,
        "miss_count": len(misses),
    }
    manifest_path = _FIXTURE_DIR / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    if misses:
        print("Showcase record completed with misses:", file=sys.stderr)
        for line in misses[:40]:
            print(f"  {line}", file=sys.stderr)
    print(f"Wrote {_FIXTURE_DIR} ({len(responses)} responses, {len(misses)} misses)")
    return 0 if len(misses) < 10 else 1


if __name__ == "__main__":
    raise SystemExit(main())
