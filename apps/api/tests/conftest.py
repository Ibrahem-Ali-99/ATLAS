from __future__ import annotations

import json
import os

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from alembic import command
from tests.bootstrap import API_ROOT, TEST_DATABASE_NAME, TEST_DATABASE_URL, ensure_database

os.environ["ALEMBIC_DATABASE_URL"] = TEST_DATABASE_URL


def _alembic_config(url: str) -> Config:
    os.environ["ALEMBIC_DATABASE_URL"] = url
    return Config(str(API_ROOT / "alembic.ini"))


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    ensure_database(TEST_DATABASE_NAME)
    if TEST_DATABASE_NAME == "atlas_test":
        ensure_database("atlas_migration_test")
    command.upgrade(_alembic_config(TEST_DATABASE_URL), "head")


@pytest.fixture(autouse=True)
def clean_tables() -> None:
    from app.core.config import get_settings
    from app.core.database import engine

    url = get_settings().database_url
    name = url.rsplit("/", 1)[-1]
    if name != TEST_DATABASE_NAME:
        raise RuntimeError(f"Refusing to truncate unexpected database: {url}")
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE TABLE assistant_proposals, message_sources, messages, conversations, "
                "automation_studio_steps, automation_studio_runs, "
                "automation_studio_versions, automation_studio_workflows, "
                "intelligence_insight_events, intelligence_insights, "
                "intelligence_detector_configs, "
                "intelligence_detection_runs, "
                "chunks, documents, worker_heartbeats, public_inference_spend, "
                "public_inference_control, "
                "ingestion_jobs, "
                "lead_predictions, evaluation_runs, operation_traces, model_versions, "
                "email_messages, calendar_bookings, execution_attempts, execution_intents, "
                "workflow_runs, webhook_events, webhook_keys, integration_configs, "
                "billing_usage_ledger, "
                "agent_events, approvals, agent_runs, audit_events, "
                "interactions, inquiries, leads, contacts, companies, "
                "organization_invitations, email_verification_tokens, "
                "organization_provisioning_requests, platform_admin_events, platform_operators, "
                "crm_field_values, crm_field_definitions, industry_application_events, "
                "organization_industry_state, "
                "sessions, memberships, users, organizations, "
                "login_rate_limits RESTART IDENTITY CASCADE"
            )
        )
        from app.domains.billing.service import PLAN_DEFINITIONS

        for code, definition in PLAN_DEFINITIONS.items():
            connection.execute(
                text(
                    "UPDATE subscription_plans SET entitlements = CAST(:entitlements AS jsonb) "
                    "WHERE code = :code"
                ),
                {"entitlements": json.dumps(definition), "code": code},
            )


@pytest.fixture
def db() -> Session:
    from app.core.database import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client() -> TestClient:
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client
