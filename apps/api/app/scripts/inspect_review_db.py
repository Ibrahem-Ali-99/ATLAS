"""Print atlas_review table counts (local diagnostic only)."""

from sqlalchemy import create_engine, text

from app.core.config import get_settings


def main() -> int:
    engine = create_engine(get_settings().database_url)
    queries = [
        "select slug, name from organizations order by name",
        "select count(*) from inbox_conversations",
        "select count(*) from inquiries",
        "select count(*) from companies",
        "select count(*) from intelligence_insights",
        (
            "select o.slug, count(c.id) from inbox_conversations c "
            "join organizations o on o.id = c.organization_id group by o.slug order by count desc"
        ),
    ]
    with engine.connect() as conn:
        for query in queries:
            try:
                rows = conn.execute(text(query)).fetchall()
                print(query)
                for row in rows:
                    print(" ", row)
            except Exception as exc:
                print(query, "ERR", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
