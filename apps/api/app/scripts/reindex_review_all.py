"""Rebuild embeddings for every organization in the review database."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
_ENV_FILE = _REPO_ROOT / "var" / "review" / "review.env"


def _prime_review_env() -> None:
    if not _ENV_FILE.is_file():
        return
    for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key == "ATLAS_SECRET_KEY" and "review-env-use-generated" in value.lower():
            continue
        os.environ[key] = value


_prime_review_env()

from sqlalchemy import func, select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.domains.identity.models import Membership, MembershipRole, Organization, User  # noqa: E402
from app.domains.integrations.models import IntegrationConfig, IntegrationType  # noqa: E402
from app.domains.knowledge.models import Chunk  # noqa: E402
from app.domains.knowledge.reindex import ReindexRequest, progress, run_batch, start  # noqa: E402


def main() -> int:
    settings = get_settings()
    db = SessionLocal()
    results: list[dict[str, object]] = []
    try:
        organizations = db.scalars(select(Organization).order_by(Organization.slug)).all()
        for organization in organizations:
            chunk_count = db.scalar(
                select(func.count())
                .select_from(Chunk)
                .where(Chunk.organization_id == organization.id)
            )
            if not chunk_count:
                continue
            owner = db.scalar(
                select(User)
                .join(Membership, Membership.user_id == User.id)
                .where(
                    Membership.organization_id == organization.id,
                    Membership.role == MembershipRole.admin,
                )
            )
            if owner is None:
                continue
            active = db.scalar(
                select(IntegrationConfig).where(
                    IntegrationConfig.organization_id == organization.id,
                    IntegrationConfig.integration_type == IntegrationType.embedding,
                )
            )
            start(
                db,
                organization.id,
                owner.id,
                ReindexRequest(
                    provider="ollama",
                    base_url=settings.embedding_base_url,
                    model=settings.embedding_model,
                    dimensions=settings.embedding_dimensions,  # type: ignore[arg-type]
                    expected_version=active.credential_version if active else None,
                ),
            )
            while run_batch(db):
                pass
            report = progress(db, organization.id)
            results.append(
                {
                    "slug": organization.slug,
                    "name": organization.name,
                    "chunks": chunk_count,
                    "reindex": report,
                }
            )
    finally:
        db.close()
    print({"organizations": len(results), "results": results})
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
