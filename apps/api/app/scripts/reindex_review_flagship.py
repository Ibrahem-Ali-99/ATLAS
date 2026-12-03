"""Rebuild flagship knowledge embeddings with the configured Ollama model."""

from __future__ import annotations

from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.domains.identity.models import Membership, MembershipRole, Organization, User
from app.domains.knowledge.reindex import ReindexRequest, run_batch, start


def main() -> int:
    settings = get_settings()
    db = SessionLocal()
    try:
        organization = db.scalar(select(Organization).where(Organization.slug == "atlas-demo"))
        if organization is None:
            raise RuntimeError("flagship organization is missing")
        owner = db.scalar(
            select(User)
            .join(Membership, Membership.user_id == User.id)
            .where(
                Membership.organization_id == organization.id,
                Membership.role == MembershipRole.admin,
            )
        )
        if owner is None:
            raise RuntimeError("flagship owner is missing")
        start(
            db,
            organization.id,
            owner.id,
            ReindexRequest(
                provider="ollama",
                base_url=settings.embedding_base_url,
                model=settings.embedding_model,
                dimensions=settings.embedding_dimensions,  # type: ignore[arg-type]
            ),
        )
        while run_batch(db):
            pass
        print(
            {
                "organization": organization.name,
                "embedding_model": settings.embedding_model,
                "dimensions": settings.embedding_dimensions,
            }
        )
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
