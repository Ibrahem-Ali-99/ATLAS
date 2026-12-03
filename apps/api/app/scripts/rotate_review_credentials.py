"""Rotate review owner/staff passwords in the local DB and review.env (local only)."""

from __future__ import annotations

import re
import secrets
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
REVIEW_DIR = _REPO_ROOT / "var" / "review"
ENV_FILE = REVIEW_DIR / "review.env"
CREDENTIALS_MD = REVIEW_DIR / "credentials.local.md"


def _prime_review_env() -> None:
    if not ENV_FILE.is_file():
        raise RuntimeError("var/review/review.env is required for credential rotation")
    import os

    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key == "ATLAS_SECRET_KEY" and "review-env-use-generated" in value.lower():
            continue
        os.environ[key] = value


def _token() -> str:
    return f"Rv-{secrets.token_urlsafe(24)}"


def _replace_env_value(text: str, key: str, value: str) -> str:
    pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
    if pattern.search(text):
        return pattern.sub(f"{key}={value}", text, count=1)
    return text.rstrip() + f"\n{key}={value}\n"


def main() -> int:
    import os

    _prime_review_env()
    from app.core.database import SessionLocal
    from app.domains.identity.service import upsert_user

    owner_email = os.environ["SEED_ADMIN_EMAIL"]
    staff_email = os.environ.get("SEED_STAFF_EMAIL", "staff.review@atlas-review.example")

    owner_password = _token()
    staff_password = _token()

    db = SessionLocal()
    try:
        upsert_user(
            db,
            email=owner_email,
            full_name=os.environ.get("SEED_ADMIN_NAME", "Jordan Blake"),
            password=owner_password,
        )
        upsert_user(
            db,
            email=staff_email,
            full_name=os.environ.get("SEED_STAFF_NAME", "Riley Chen"),
            password=staff_password,
        )
        db.commit()
    finally:
        db.close()

    env_text = ENV_FILE.read_text(encoding="utf-8")
    env_text = _replace_env_value(env_text, "SEED_ADMIN_PASSWORD", owner_password)
    env_text = _replace_env_value(env_text, "SEED_STAFF_PASSWORD", staff_password)
    ENV_FILE.write_text(env_text, encoding="utf-8")

    if CREDENTIALS_MD.is_file():
        md = CREDENTIALS_MD.read_text(encoding="utf-8")
        md = re.sub(
            r"(?s)(## Primary review account.*?\n\n- Email: `[^`]+`\n)- Password: `[^`]+`",
            rf"\1- Password: `{owner_password}`",
            md,
            count=1,
        )
        md = re.sub(
            r"(?s)(## Staff account.*?\n\n- Email: `[^`]+`\n)- Password: `[^`]+`",
            rf"\1- Password: `{staff_password}`",
            md,
            count=1,
        )
        CREDENTIALS_MD.write_text(md, encoding="utf-8")

    print("review_credentials_rotated=1")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
