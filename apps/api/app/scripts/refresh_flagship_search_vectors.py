"""Refresh full-text indexes for flagship knowledge (title + body)."""

from __future__ import annotations

from sqlalchemy import select, text

from app.core.database import SessionLocal
from app.domains.identity.models import Organization


def main() -> int:
    db = SessionLocal()
    try:
        organization = db.scalar(select(Organization).where(Organization.slug == "atlas-demo"))
        if organization is None:
            raise RuntimeError("flagship organization is missing")
        db.execute(
            text(
                """
                UPDATE chunks AS c
                SET search_vector = to_tsvector('english', d.title || E'\\n' || c.content)
                FROM documents AS d
                WHERE d.id = c.document_id
                  AND c.organization_id = :organization_id
                """
            ),
            {"organization_id": organization.id},
        )
        db.commit()
        print({"organization": organization.name, "search_vectors": "refreshed"})
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
