"""Refresh intelligence findings on the isolated CRM/Inbox review database.

Runs one detection pass (deterministic rules over stored records) and reports
finding counts. Does not modify the persistent database.
"""

# ruff: noqa: E501

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.domains.identity.models import Organization
from app.domains.intelligence.models import Insight, InsightState
from app.domains.intelligence.service import run_detection
from app.scripts.review_client import _REPO_ROOT, load_review_env

_DEFAULT_ENV = _REPO_ROOT / "var" / "experience-recovery" / "review.env"
_EVIDENCE = _REPO_ROOT / "var" / "experience-recovery" / "intelligence-refine-evidence.json"


def _report(db: Session, organization_id: uuid.UUID) -> dict[str, object]:
    rows = list(db.scalars(select(Insight).where(Insight.organization_id == organization_id)))
    by_state = Counter(row.lifecycle_state.value for row in rows)
    by_detector = Counter(row.detector_id for row in rows)
    by_title = Counter(row.title for row in rows)
    title_dupes = sum(1 for count in by_title.values() if count > 1)
    return {
        "total": len(rows),
        "by_state": dict(by_state),
        "by_detector": dict(by_detector),
        "duplicate_titles": title_dupes,
        "top_title_dupes": [
            {"title": title, "count": count}
            for title, count in by_title.most_common(8)
            if count > 1
        ],
    }


def main() -> int:
    env_path = Path(os.environ.get("ATLAS_REVIEW_ENV_FILE", _DEFAULT_ENV))
    load_review_env(env_path)
    get_settings.cache_clear()
    db = SessionLocal()
    evidence: dict[str, object] = {}
    try:
        org = db.scalar(select(Organization).where(Organization.slug == "atlas-demo"))
        if org is None:
            raise RuntimeError("atlas-demo organization not found")
        evidence["before"] = _report(db, org.id)
        detection = run_detection(db, org.id, trigger="maintenance")
        db.commit()
        evidence["detection"] = {
            "created": detection.created_insights,
            "updated": detection.updated_insights,
            "resolved": detection.resolved_insights,
        }
        evidence["after"] = _report(db, org.id)
        active = db.scalar(
            select(func.count())
            .select_from(Insight)
            .where(
                Insight.organization_id == org.id,
                Insight.lifecycle_state == InsightState.active,
            )
        )
        evidence["active"] = active
    finally:
        db.close()
    _EVIDENCE.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(json.dumps(evidence, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
