import os
import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import engine_from_config, pool

from alembic import context

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.db.base import Base
from app.domains.agents import models as agent_models  # noqa: F401
from app.domains.audit import models as audit_models  # noqa: F401
from app.domains.automation import models as automation_models  # noqa: F401
from app.domains.approvals import models as approval_models  # noqa: F401
from app.domains.assistant import models as assistant_models  # noqa: F401
from app.domains.crm import models as crm_models  # noqa: F401
from app.domains.identity import models  # noqa: F401
from app.domains.identity import invitation_models  # noqa: F401
from app.domains.integrations import calendar_models  # noqa: F401
from app.domains.integrations import models as integration_models  # noqa: F401
from app.domains.knowledge import models as knowledge_models  # noqa: F401
from app.domains.knowledge import reindex_models  # noqa: F401
from app.domains.ml import models as ml_models  # noqa: F401
from app.domains.observability import models as observability_models  # noqa: F401
from app.domains.platform import models as platform_models  # noqa: F401
from app.domains.industry import models as industry_models  # noqa: F401
from app.domains.onboarding import models as onboarding_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_url() -> str:
    return os.getenv("ALEMBIC_DATABASE_URL") or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = get_url()
    connectable = engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
