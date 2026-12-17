"""Negative tests for security and data-integrity controls."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.domains.automation import hooks
from app.domains.campaigns.models import Campaign, CampaignDelivery
from app.domains.identity.models import MembershipRole, Organization
from app.domains.inbox.models import InboxConversation, InboxMessage, WidgetConfig
from app.domains.knowledge.extract import extract_blocks
from tests.factories import make_membership, make_organization, make_user
from tests.helpers import login


def _suspend(db: Session, organization: Organization) -> None:
    organization.lifecycle_status = "suspended"
    organization.suspended_at = datetime.now(UTC)
    db.commit()


def _widget(db: Session, organization: Organization) -> WidgetConfig:
    widget = WidgetConfig(
        organization_id=organization.id,
        public_id=f"w-{uuid.uuid4().hex}",
        enabled=True,
        allowed_domains=[],
        welcome_message="Hello",
    )
    db.add(widget)
    db.commit()
    return widget


def test_suspended_workspace_refuses_public_widget_traffic(client: TestClient, db: Session) -> None:
    organization = make_organization(db, "Suspended", "suspended-widget")
    widget = _widget(db, organization)
    started = client.post(f"/api/v1/widget/{widget.public_id}/sessions")
    assert started.status_code == 200, started.text
    token = started.json()["session_token"]
    _suspend(db, organization)

    again = client.post(f"/api/v1/widget/{widget.public_id}/sessions")
    sent = client.post(
        f"/api/v1/widget/{widget.public_id}/sessions/{token}/messages",
        json={"message": "Please do work"},
    )

    assert again.status_code == 404, again.text
    assert sent.status_code == 404, sent.text
    assert db.scalar(select(func.count()).select_from(InboxConversation)) == 1
    assert db.scalar(select(func.count()).select_from(InboxMessage)) == 0


def test_suspended_workspace_refuses_signed_automation_hooks(db: Session) -> None:
    organization = make_organization(db, "Suspended", "suspended-hook")
    key, secret = hooks.create_webhook_key(db, organization.id)
    _suspend(db, organization)
    body = b"{}"
    timestamp = str(int(time.time()))
    headers = {
        "x-atlas-key-id": str(key.id),
        "x-atlas-timestamp": timestamp,
        "x-atlas-idempotency-key": "suspended-1",
        "x-atlas-signature": hooks.sign_webhook(secret, timestamp, "suspended-1", body),
    }

    with pytest.raises(AppError) as refused:
        hooks.accept_follow_ups(db, headers, body)

    assert refused.value.code == "workspace_suspended"


@pytest.mark.parametrize("secret", ["replace-with-inbox-webhook-secret-value", "too-short"])
def test_production_rejects_weak_webhook_secrets(secret: str) -> None:
    for name in (
        "inbox_webhook_secret",
        "whatsapp_webhook_app_secret",
        "campaign_link_secret",
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **_production(), **{name: secret})


def test_production_accepts_unset_and_strong_webhook_secrets() -> None:
    Settings(_env_file=None, **_production())
    Settings(_env_file=None, **_production(), inbox_webhook_secret="Zk3" * 16)


def _production() -> dict[str, object]:
    return {
        "environment": "production",
        "secret_key": "Qv7" * 16,
        "credential_encryption_keys": "primary=" + "Lm4" * 16,
        "cookie_secure": True,
        "llm_provider": "openai",
        "embedding_provider": "openai",
        "database_url": "postgresql+psycopg://u@127.0.0.1:1/x",
    }


def test_pdf_extraction_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.domains.knowledge import extract

    class Page:
        def extract_text(self) -> str:
            return "x" * 1_000_000

    class Reader:
        def __init__(self, _stream: BytesIO) -> None:
            self.pages = [Page() for _ in range(6)]

    monkeypatch.setattr(extract, "PdfReader", Reader)

    with pytest.raises(AppError) as refused:
        extract_blocks("large.pdf", b"%PDF-1.7")

    assert refused.value.code == "invalid_document"


def test_unreadable_pdf_page_is_a_client_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.domains.knowledge import extract

    class Page:
        def extract_text(self) -> str:
            raise KeyError("/Root")

    class Reader:
        def __init__(self, _stream: BytesIO) -> None:
            self.pages = [Page()]

    monkeypatch.setattr(extract, "PdfReader", Reader)

    with pytest.raises(AppError) as refused:
        extract_blocks("broken.pdf", b"%PDF-1.7")

    assert refused.value.status_code == 422


def test_uploaded_filename_cannot_choose_the_storage_path(client: TestClient, db: Session) -> None:
    organization = make_organization(db, "Files", "files")
    user = make_user(db, "files@example.com")
    make_membership(db, user, organization, MembershipRole.admin)
    csrf = str(login(client, user.email, "correct-horse-1")["csrf_token"])

    response = client.post(
        f"/api/v1/organizations/{organization.id}/documents",
        headers={"X-CSRF-Token": csrf},
        files={"file": ("../../../escape.txt", b"Fictional policy text.", "text/plain")},
    )

    assert response.status_code == 201, response.text
    assert response.json()["filename"] == "escape.txt"
    from app.domains.knowledge.models import Document

    stored = db.get(Document, uuid.UUID(response.json()["id"]))
    assert stored is not None
    root = get_settings().upload_storage_dir.resolve()
    assert stored.storage_path.startswith(str(root / str(organization.id)))
    assert stored.storage_path.endswith(str(stored.id))


def test_suspended_workspace_sends_no_scheduled_campaign(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.domains.campaigns import dispatch
    from app.domains.crm.service import create_contact, create_lead

    organization = make_organization(db, "Campaigns", "suspended-campaign")
    admin = make_user(db, "campaign-admin@example.com")
    make_membership(db, admin, organization, MembershipRole.admin)
    contact = create_contact(
        db, organization.id, {"full_name": "Recipient", "email": "recipient@example.com"}
    )
    create_lead(
        db,
        organization.id,
        admin.id,
        {"title": "Lead", "status": "qualified", "contact_id": contact.id},
    )
    headers = {"X-CSRF-Token": str(login(client, admin.email, "correct-horse-1")["csrf_token"])}
    root = f"/api/v1/organizations/{organization.id}"
    consent = client.post(
        f"{root}/contacts/{contact.id}/marketing-consent",
        params={"source": "acceptance"},
        headers=headers,
    )
    assert consent.status_code == 201, consent.text
    segment = client.post(
        f"{root}/segments",
        json={
            "name": "Eligible",
            "conditions": [{"field": "lead_status", "operator": "eq", "value": "qualified"}],
        },
        headers=headers,
    ).json()
    campaign = client.post(
        f"{root}/campaigns",
        json={"name": "N", "segment_id": segment["id"], "subject": "S", "body": "B"},
        headers=headers,
    ).json()
    scheduled = client.post(f"{root}/campaigns/{campaign['id']}/schedule", headers=headers, json={})
    assert scheduled.status_code == 200, scheduled.text
    attempts: list[object] = []
    monkeypatch.setattr(dispatch, "send_email", lambda message, **_: attempts.append(message))
    _suspend(db, organization)

    assert dispatch.dispatch_due(db) == 0

    assert attempts == []
    delivery = db.scalar(
        select(CampaignDelivery).join(Campaign, Campaign.id == CampaignDelivery.campaign_id)
    )
    assert delivery is not None and delivery.status == "queued"


def test_local_stack_publishes_ports_on_loopback_only() -> None:
    from pathlib import Path

    compose = Path(__file__).resolve().parents[3] / "infrastructure" / "compose.yaml"
    published = [
        line.strip()
        for line in compose.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith('- "') and "_PORT:-" in line
    ]

    assert published
    assert [line for line in published if not line.startswith('- "127.0.0.1:')] == []


def test_public_demo_rejects_a_placeholder_session_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="development",
            public_demo=True,
            secret_key="replace-with-at-least-32-random-characters",
            database_url="postgresql+psycopg://u@127.0.0.1:1/x",
            llm_api_key="",
            embedding_api_key="",
        )


def test_showcase_recorder_neutralizes_every_recorded_token() -> None:
    from app.scripts.record_showcase_fixture import neutralize_tokens

    recorded = {"session": {"csrf_token": "a"}, "responses": [{"auth": {"csrf_token": "b"}}]}

    cleaned = neutralize_tokens(recorded)

    placeholder = "showcase-recorded-csrf-not-valid"
    assert cleaned == {
        "session": {"csrf_token": placeholder},
        "responses": [{"auth": {"csrf_token": placeholder}}],
    }
