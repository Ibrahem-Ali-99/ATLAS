"""Rehearse the upgrade from 20261126_0055 to the current Alembic head.

The database name must start with ``atlas_stage6_migration_``. This command
creates that database, inserts fictional rows, upgrades, and drops it. It does
not read or write the operational, Harbor, or staging databases.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sys
import uuid
from pathlib import Path

from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection, make_url

PRESERVED_TABLES = (
    "users",
    "organizations",
    "memberships",
    "companies",
    "leads",
    "inquiries",
    "interactions",
    "documents",
    "workflow_definitions",
    "workflow_runs",
    "organization_subscriptions",
    "audit_events",
)
LATER_TABLES = (
    "intelligence_insights",
    "automation_studio_workflows",
    "automation_studio_versions",
    "automation_studio_runs",
    "billing_usage_ledger",
    "platform_admin_events",
    "organization_industry_state",
)
SOURCE_REVISION = "20261126_0055"
ROOT = Path(__file__).resolve().parents[4]


def _admin_url() -> str:
    configured = os.environ.get("ATLAS_STAGE6_POSTGRES_URL", "").strip()
    if configured:
        url = make_url(configured)
    else:
        url = make_url(
            "postgresql+psycopg://{user}:{password}@{host}:{port}/postgres".format(
                user=os.environ.get("POSTGRES_USER", "atlas"),
                password=os.environ.get("POSTGRES_PASSWORD", "atlas"),
                host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
                port=os.environ.get("POSTGRES_PORT", "5434"),
            )
        )
    if url.database in {None, "", "atlas", "atlas_harbor", "atlas_staging"}:
        raise RuntimeError("Refusing to use an operational database as the maintenance connection.")
    return url.set(database="postgres").render_as_string(hide_password=False)


def _guard(database: str) -> None:
    if not database.startswith("atlas_stage6_migration_"):
        raise RuntimeError("Refusing a database outside the Stage 6 rehearsal prefix.")
    if database in {"atlas", "atlas_harbor", "atlas_staging", "atlas_test"}:
        raise RuntimeError("Refusing an operational or shared test database.")


def _columns(connection: Connection, table: str) -> set[str]:
    rows = connection.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = :table
            """
        ),
        {"table": table},
    )
    return {row[0] for row in rows}


def _insert(connection: Connection, table: str, values: dict[str, object]) -> None:
    present = _columns(connection, table)
    chosen = {key: value for key, value in values.items() if key in present}
    if "id" in present and "id" not in chosen and table != "organization_industry_state":
        raise RuntimeError(f"{table} is missing its id value")
    columns = list(chosen)
    binds = [
        bindparam(name, type_=JSONB) if isinstance(chosen[name], dict) else bindparam(name)
        for name in columns
    ]
    statement = text(
        f"INSERT INTO {table} ({', '.join(columns)}) "
        f"VALUES ({', '.join(':' + name for name in columns)})"
    ).bindparams(*binds)
    connection.execute(statement, chosen)


def _count(connection: Connection, table: str) -> int | None:
    exists = connection.execute(
        text("SELECT to_regclass(:name)"),
        {"name": f"public.{table}"},
    ).scalar()
    if exists is None:
        return None
    return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


def _revision(connection: Connection) -> str:
    return str(connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one())


def _seed(connection: Connection) -> None:
    user_id = uuid.uuid4()
    organization_id = uuid.uuid4()
    company_id = uuid.uuid4()
    lead_id = uuid.uuid4()
    _insert(
        connection,
        "users",
        {
            "id": user_id,
            "email": "stage6.rehearsal@example.com",
            "full_name": "Stage 6 Rehearsal",
            "password_hash": "stage6-rehearsal-hash",
            "is_active": True,
        },
    )
    _insert(
        connection,
        "organizations",
        {
            "id": organization_id,
            "name": "Stage 6 Fictional Co",
            "slug": "stage6-fictional",
        },
    )
    _insert(
        connection,
        "memberships",
        {
            "id": uuid.uuid4(),
            "user_id": user_id,
            "organization_id": organization_id,
            "role": "admin",
        },
    )
    _insert(
        connection,
        "companies",
        {
            "id": company_id,
            "organization_id": organization_id,
            "name": "North Pier Fiction",
            "origin": "demo",
        },
    )
    _insert(
        connection,
        "leads",
        {
            "id": lead_id,
            "organization_id": organization_id,
            "company_id": company_id,
            "owner_user_id": user_id,
            "title": "Fictional warehouse inquiry",
            "status": "new",
            "origin": "demo",
        },
    )
    _insert(
        connection,
        "inquiries",
        {
            "id": uuid.uuid4(),
            "organization_id": organization_id,
            "company_id": company_id,
            "lead_id": lead_id,
            "subject": "Fictional capacity question",
            "body": "This rehearsal record asks about fictional warehouse capacity.",
            "origin": "demo",
        },
    )
    _insert(
        connection,
        "interactions",
        {
            "id": uuid.uuid4(),
            "organization_id": organization_id,
            "lead_id": lead_id,
            "author_user_id": user_id,
            "kind": "note",
            "body": "Fictional follow-up recorded before the upgrade.",
            "origin": "demo",
        },
    )
    _insert(
        connection,
        "documents",
        {
            "id": uuid.uuid4(),
            "organization_id": organization_id,
            "uploaded_by": user_id,
            "title": "Fictional service note",
            "filename": "fictional-note.txt",
            "media_type": "text/plain",
            "byte_size": 32,
            "storage_path": "stage6/fictional-note.txt",
            "status": "pending",
            "origin": "demo",
        },
    )
    _insert(
        connection,
        "workflow_definitions",
        {
            "id": uuid.uuid4(),
            "organization_id": organization_id,
            "slug": "stage6-follow-up",
            "name": "Stage 6 follow-up",
            "version": 1,
            "active": False,
            "definition": {"nodes": []},
            "created_by": user_id,
        },
    )
    _insert(
        connection,
        "workflow_runs",
        {
            "id": uuid.uuid4(),
            "organization_id": organization_id,
            "kind": "follow_up",
            "status": "pending",
            "idempotency_key": "a" * 64,
            "lead_id": lead_id,
            "payload": {"source": "stage6-rehearsal"},
            "origin": "demo",
            "attempt_count": 0,
        },
    )
    plan_code = "free"
    if "subscription_plans" in _tables(connection):
        found = connection.execute(
            text("SELECT code FROM subscription_plans ORDER BY code LIMIT 1")
        ).scalar()
        if found:
            plan_code = str(found)
    _insert(
        connection,
        "organization_subscriptions",
        {
            "id": uuid.uuid4(),
            "organization_id": organization_id,
            "plan_code": plan_code,
            "billing_interval": "monthly",
            "status": "active",
            "provider": "sandbox",
        },
    )
    _insert(
        connection,
        "audit_events",
        {
            "id": uuid.uuid4(),
            "organization_id": organization_id,
            "actor_id": user_id,
            "action": "stage6.rehearsal",
            "details": {"fictional": True},
        },
    )


def _tables(connection: Connection) -> set[str]:
    rows = connection.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))
    return {row[0] for row in rows}


def _upgrade(url: str, revision: str) -> None:
    os.environ["ALEMBIC_DATABASE_URL"] = url
    os.environ["ATLAS_DATABASE_URL"] = url
    from alembic.config import Config

    from alembic import command

    config = Config(str(ROOT / "apps" / "api" / "alembic.ini"))
    command.upgrade(config, revision)


def _create_database(admin_url: str, database: str) -> None:
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{database}"'))
    engine.dispose()


def _drop_database(admin_url: str, database: str) -> None:
    _guard(database)
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(
            text(
                """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = :database AND pid <> pg_backend_pid()
                """
            ),
            {"database": database},
        )
        connection.execute(text(f'DROP DATABASE IF EXISTS "{database}"'))
    engine.dispose()


def main() -> int:
    database = f"atlas_stage6_migration_{secrets.token_hex(8)}"
    _guard(database)
    admin_url = _admin_url()
    url = make_url(admin_url).set(database=database).render_as_string(hide_password=False)
    report: dict[str, object] = {
        "database_prefix": "atlas_stage6_migration_",
        "source_revision": SOURCE_REVISION,
        "operational_database_touched": False,
    }
    try:
        _create_database(admin_url, database)
        _upgrade(url, SOURCE_REVISION)
        engine = create_engine(url)
        with engine.begin() as connection:
            report["revision_before_seed"] = _revision(connection)
            _seed(connection)
        with engine.connect() as connection:
            before = {table: _count(connection, table) for table in PRESERVED_TABLES}
            report["counts_before"] = before
            report["revision_before_upgrade"] = _revision(connection)
        engine.dispose()
        _upgrade(url, "head")
        engine = create_engine(url)
        with engine.connect() as connection:
            after = {table: _count(connection, table) for table in PRESERVED_TABLES}
            later = {table: _count(connection, table) for table in LATER_TABLES}
            report["counts_after"] = after
            report["later_tables"] = later
            report["revision_after"] = _revision(connection)
            report["preserved"] = before == after
        engine.dispose()
        report["ok"] = bool(report["preserved"]) and str(report["revision_after"]).startswith(
            "20261203_0066"
        )
    except Exception as exc:
        report["ok"] = False
        report["error_type"] = type(exc).__name__
        report["error"] = re.sub(
            r"postgresql\+\w+://\S+",
            "postgresql://[redacted]",
            str(exc).splitlines()[0],
        )[:300]
    finally:
        try:
            _drop_database(admin_url, database)
            report["dropped"] = True
        except Exception as exc:
            report["dropped"] = False
            report["drop_error"] = type(exc).__name__
    destination = ROOT / "var" / "stage6-migration" / "result.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        "stage6_migration "
        f"ok={str(report.get('ok')).lower()} "
        f"before={report.get('revision_before_upgrade')} "
        f"after={report.get('revision_after')} "
        f"preserved={str(report.get('preserved')).lower()} "
        f"dropped={str(report.get('dropped')).lower()}"
    )
    if report.get("error"):
        print(f"stage6_migration_error {report['error']}")
    return 0 if report.get("ok") and report.get("dropped") else 1


if __name__ == "__main__":
    sys.exit(main())
