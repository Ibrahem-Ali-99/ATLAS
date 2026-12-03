"""Rebuild embeddings for every organization in the review database."""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.domains.identity.models import Membership, MembershipRole, Organization, User
from app.domains.integrations.models import IntegrationConfig, IntegrationType
from app.domains.knowledge.models import Chunk
from app.domains.knowledge.reindex import ReindexRequest, progress, run_batch, start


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
    raise SystemExit(main())
