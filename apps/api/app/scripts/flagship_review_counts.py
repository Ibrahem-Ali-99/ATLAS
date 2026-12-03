"""Report flagship workspace record counts for review acceptance."""

from __future__ import annotations

import json

from sqlalchemy import func, select, text

from app.core.database import SessionLocal
from app.domains.identity.models import Organization
from app.domains.knowledge.models import Chunk, Document, DocumentStatus


def main() -> int:
    db = SessionLocal()
    try:
        organization = db.scalar(select(Organization).where(Organization.slug == "atlas-demo"))
        if organization is None:
            raise RuntimeError("flagship organization is missing")
        org_id = organization.id
        counts: dict[str, int] = {}
        tables = (
            "companies",
            "contacts",
            "leads",
            "opportunities",
            "inquiries",
            "interactions",
            "inbox_conversations",
            "inbox_messages",
            "workflow_tasks",
            "approvals",
            "agent_runs",
            "intelligence_insights",
            "automation_studio_runs",
        )
        for table in tables:
            row = db.execute(
                text(f"select count(*) from {table} where organization_id = :org"),
                {"org": org_id},
            ).scalar_one()
            counts[table] = int(row)
        docs = db.scalar(
            select(func.count())
            .select_from(Document)
            .where(
                Document.organization_id == org_id,
                Document.status == DocumentStatus.ready,
                Document.archived_at.is_(None),
            )
        )
        chunks = db.scalar(
            select(func.count()).select_from(Chunk).where(Chunk.organization_id == org_id)
        )
        emb = db.execute(
            text(
                "select count(*) from chunks "
                "where organization_id = :org and embedding_768 is not null "
                "and embedding_model is not null"
            ),
            {"org": org_id},
        ).scalar_one()
        counts["documents_ready"] = int(docs or 0)
        counts["chunks"] = int(chunks or 0)
        counts["chunks_with_768_embeddings"] = int(emb)
        payload = {"organization": organization.name, "slug": organization.slug, "counts": counts}
        print(json.dumps(payload, indent=2))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
