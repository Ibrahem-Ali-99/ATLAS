"""HTTP session helpers for the isolated owner review stack (no embedded secrets)."""

from __future__ import annotations

import os
from pathlib import Path

import httpx

_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_REVIEW_ENV = _REPO_ROOT / "var" / "review" / "review.env"


def load_review_env(env_path: Path | None = None) -> Path:
    path = env_path or Path(os.environ.get("ATLAS_REVIEW_ENV_FILE", _DEFAULT_REVIEW_ENV))
    if not path.is_file():
        raise RuntimeError(
            f"Review environment file not found at {path}. "
            "Start the review stack or set ATLAS_REVIEW_ENV_FILE."
        )
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key == "ATLAS_SECRET_KEY" and "review-env-use-generated" in value.lower():
            continue
        os.environ[key] = value
    return path


def review_api_base() -> str:
    """Return the host-local review API URL.

    ATLAS_PUBLIC_API_URL may be host.docker.internal for container callbacks; local
    host scripts must use loopback instead of that Docker-only hostname.
    """
    explicit = (os.environ.get("ATLAS_REVIEW_API_URL") or "").rstrip("/")
    if explicit:
        return explicit
    public = (os.environ.get("ATLAS_PUBLIC_API_URL") or "").rstrip("/")
    if public and "host.docker.internal" not in public.casefold():
        return public
    return "http://127.0.0.1:8020"


def review_owner_credentials() -> tuple[str, str]:
    email = os.environ.get("REVIEW_OWNER_EMAIL") or os.environ.get("SEED_ADMIN_EMAIL")
    password = os.environ.get("REVIEW_OWNER_PASSWORD") or os.environ.get("SEED_ADMIN_PASSWORD")
    if not email or not password:
        raise RuntimeError(
            "Review owner credentials are missing. Set SEED_ADMIN_EMAIL and SEED_ADMIN_PASSWORD "
            "in var/review/review.env (local only)."
        )
    return email, password


def review_staff_credentials() -> tuple[str, str]:
    email = os.environ.get("REVIEW_STAFF_EMAIL") or os.environ.get("SEED_STAFF_EMAIL")
    password = os.environ.get("REVIEW_STAFF_PASSWORD") or os.environ.get("SEED_STAFF_PASSWORD")
    if not email or not password:
        raise RuntimeError("Review staff credentials are missing in var/review/review.env.")
    return email, password


def open_review_session(
    org_slug: str = "atlas-demo",
    *,
    timeout: float = 120.0,
) -> tuple[httpx.Client, str, dict[str, str]]:
    load_review_env()
    email, password = review_owner_credentials()
    client = httpx.Client(base_url=review_api_base(), timeout=timeout, follow_redirects=True)
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    login.raise_for_status()
    csrf = login.json()["csrf_token"]
    me = client.get("/api/v1/auth/me", headers={"X-CSRF-Token": csrf})
    me.raise_for_status()
    memberships = me.json().get("memberships") or []
    organization_id = next(
        (row["organization_id"] for row in memberships if row.get("organization_slug") == org_slug),
        None,
    )
    if organization_id is None:
        raise RuntimeError(f"organization slug not found for review session: {org_slug}")
    headers = {"X-CSRF-Token": csrf, "X-Organization-Id": organization_id}
    return client, organization_id, headers
