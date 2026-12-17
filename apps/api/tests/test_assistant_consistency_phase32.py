"""Phase 3.2: currency-safe prioritization and one stalled definition."""

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.assistant.calculations import prioritize_opportunities
from app.domains.identity.models import Organization
from app.domains.intelligence.models import InsightDetectorConfig
from app.domains.intelligence.service import stalled_threshold_days
from app.integrations.language import get_chat_client
from tests.assistant_reasoning import SpyChat, seed_world


def _row(title: str, value: float, currency: str, **extra: Any) -> dict[str, Any]:
    return {"id": title, "title": title, "value": value, "currency": currency, **extra}


def test_value_signal_is_relative_within_a_currency() -> None:
    ranked = prioritize_opportunities(
        [
            _row("Big yen deal", 5_000_000, "JPY"),
            _row("Small yen deal", 900_000, "JPY"),
            _row("Large dollar deal", 120_000, "USD"),
            _row("Lone euro deal", 300_000, "EUR"),
        ],
        [],
    )
    scores = {row["title"]: row["score"] for row in ranked["opportunities"]}
    # The same nominal size earns the same points only against peers in its own currency.
    assert scores["Big yen deal"] == 40
    assert scores["Small yen deal"] == 0  # 0.18 of its own peak: below the mid band
    assert scores["Lone euro deal"] == 0
    assert scores["Large dollar deal"] == 0
    assert ranked["currencies"] == ["EUR", "JPY", "USD"]
    assert "never converted" in ranked["value_basis"]


def test_a_nominal_amount_no_longer_outranks_another_currency() -> None:
    rows = [
        _row("USD fifty", 50_000, "USD"),
        _row("USD hundred", 100_000, "USD"),
        _row("JPY mid", 7_000_000, "JPY"),
        _row("JPY top", 9_000_000, "JPY"),
    ]
    scores = {r["title"]: r["score"] for r in prioritize_opportunities(rows, [])["opportunities"]}
    assert scores["USD hundred"] == scores["JPY top"] == 40
    assert scores["USD fifty"] == 20 and scores["JPY mid"] == 40  # 7/9 = 0.78 of its own peak


def test_the_assistant_uses_the_intelligence_center_stalled_threshold(
    client: TestClient, db: Session
) -> None:
    client.app.dependency_overrides[get_chat_client] = lambda: SpyChat()
    world = seed_world(client, db)
    lab = db.query(Organization).filter(Organization.slug == "eval-lab").one()
    assert stalled_threshold_days(db, lab.id) == 14
    db.add(
        InsightDetectorConfig(
            organization_id=lab.id,
            detector_id="stalled_opportunity",
            enabled=True,
            settings={"stalled_opportunity_days": 70},
        )
    )
    db.commit()
    assert stalled_threshold_days(db, lab.id) == 70
    created = client.post(
        f"/api/v1/organizations/{world.org}/conversations", json={}, headers=world.headers
    )
    reply = client.post(
        f"/api/v1/organizations/{world.org}/conversations/{created.json()['id']}/messages",
        json={"content": "Which opportunities are stalled?"},
        headers=world.headers,
    )
    text = reply.json()["message"]["content"]
    # Keystone cold chain was idle 75 days: it exceeds 70 but the 14-day default would add more.
    assert "70+ days" in text and "Keystone cold chain" in text
    assert "Southbank pallet program" not in text
    assert "last record update" in text
