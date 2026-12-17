"""Report the target database's schema revision, and migrate it only when asked.

    python -m app.scripts.schema status
    python -m app.scripts.schema ensure [--migrate]

``ensure`` initialises an empty database, accepts a current one and refuses an older one
unless ``--migrate`` or ``ATLAS_AUTO_MIGRATE=true`` is given. It prints the target host,
port and database name, never the user or password.
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from alembic import command

OK, UNREACHABLE, BEHIND, UNKNOWN, INITIALISED = 0, 1, 3, 4, 10

_API_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class SchemaState:
    current: str | None
    has_tables: bool


def _config() -> Config:
    config = Config(str(_API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(_API_ROOT / "alembic"))
    return config


def head_revision() -> str:
    head = ScriptDirectory.from_config(_config()).get_current_head()
    assert head is not None
    return head


def database_url() -> str:
    """The same choice ``alembic/env.py`` makes, so the report matches the migration."""

    override = os.getenv("ALEMBIC_DATABASE_URL")
    if override:
        return override
    from app.core.config import get_settings

    return get_settings().database_url


def describe(url: str) -> str:
    parsed = make_url(url)
    return f"{parsed.host}:{parsed.port or 5432}/{parsed.database}"


def inspect_database(url: str) -> SchemaState:
    engine = create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 10})
    try:
        with engine.connect() as connection:
            current = MigrationContext.configure(connection).get_current_revision()
            tables = set(inspect(connection).get_table_names()) - {"alembic_version"}
    finally:
        engine.dispose()
    return SchemaState(current, bool(tables))


def _known(revision: str) -> bool:
    script = ScriptDirectory.from_config(_config())
    return revision in {item.revision for item in script.walk_revisions()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "ensure"))
    parser.add_argument("--migrate", action="store_true", help="Allow upgrading existing data")
    args = parser.parse_args(argv)

    url = database_url()
    target, head = describe(url), head_revision()
    try:
        state = inspect_database(url)
    except OperationalError:
        print(f"Database {target} is not reachable.")
        return UNREACHABLE
    print(f"Database {target}: revision {state.current or 'none'}, code expects {head}.")

    empty = state.current is None and not state.has_tables
    if state.current == head:
        return OK
    if (state.current is None and not empty) or (state.current and not _known(state.current)):
        print("This is not a database this code can migrate. Nothing was changed.")
        return UNKNOWN
    if args.action == "status":
        return BEHIND
    allowed = args.migrate or os.getenv("ATLAS_AUTO_MIGRATE", "").strip().lower() == "true"
    if not empty and not allowed:
        print(
            "The database holds data and needs a migration. Back it up, then rerun with "
            "--migrate (or ATLAS_AUTO_MIGRATE=true). Nothing was changed."
        )
        return BEHIND
    command.upgrade(_config(), "head")
    print(f"Database {target} is now at {head}.")
    return INITIALISED if empty else OK


if __name__ == "__main__":
    raise SystemExit(main())
