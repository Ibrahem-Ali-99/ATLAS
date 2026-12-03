"""Seed the explicit Pixelwright Studio qualification workspace."""

from __future__ import annotations

import os
import sys

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.logging import configure_logging
from app.domains.demo.digital_agency_workspace import (
    OWNER_EMAIL,
    SLUG,
    seed_digital_agency_workspace,
)
from app.scripts.seed import assert_seed_allowed


def main() -> int:
    settings = get_settings()
    try:
        assert_seed_allowed()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    configure_logging(settings.log_level, settings.environment)
    password = os.environ.get("ATLAS_PIXELWRIGHT_PASSWORD", "Correct-Horse-Pixelwright")
    db = SessionLocal()
    try:
        seed_digital_agency_workspace(db, password=password)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    print(f"Digital agency fixture ready: {SLUG} ({OWNER_EMAIL}).")
    print("Password was not printed. This seed is not used by ordinary self-service onboarding.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
