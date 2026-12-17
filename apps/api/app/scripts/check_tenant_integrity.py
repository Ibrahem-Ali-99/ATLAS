"""Read-only preflight: report references that cross organizations.

Run before validating the tenant foreign keys. Exit code 1 means rows need review.
Prints relationship names and counts only.
"""

from __future__ import annotations

import sys

from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.db.tenant_relationships import TENANT_RELATIONSHIPS, cross_tenant_violations


def main() -> int:
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        found = cross_tenant_violations(connection)
        connection.rollback()
    engine.dispose()
    print(f"checked {len(TENANT_RELATIONSHIPS)} relationships")
    for name, count in found.items():
        print(f"cross-tenant rows: {name} = {count}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
