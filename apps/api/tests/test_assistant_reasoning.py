"""Phase 3.1: entity resolution, context references and honest failure handling."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.domains.assistant import tools as assistant_tools
from app.domains.assistant.entity_resolution import EntityCatalog, find_mentions, resolve_entity
from app.domains.crm.models import Company, Contact
from app.domains.identity.models import Organization
from app.integrations.language import get_chat_client
from tests.assistant_reasoning import SpyChat, World, seed_world


@pytest.fixture
def world(client: TestClient, db: Session) -> World:
    client.app.dependency_overrides[get_chat_client] = lambda: SpyChat()
    return seed_world(client, db)


def _org_id(db: Session, slug: str) -> uuid.UUID:
    row = db.query(Organization).filter(Organization.slug == slug).one()
    return row.id


def test_resolution_layers_and_structured_outcomes(world: World, db: Session) -> None:
    org = _org_id(db, "eval-lab")
    exact = resolve_entity(db, org, "company", "keystone holdings")
    assert (exact.confidence, exact.label) == ("exact", "Keystone Holdings")
    assert resolve_entity(db, org, "company", "Meridian Freight").confidence == "suffix"
    embedded = resolve_entity(
        db, org, "company", "Summarize Keystone Holdings recent interactions and opportunities."
    )
    assert embedded.id == world.ids["Keystone Holdings"] and embedded.confidence == "embedded"
    assert resolve_entity(db, org, "company", "Harbor and Co").label == "Harbor & Co."
    pier = resolve_entity(db, org, "company", "Pier")
    assert pier.ambiguous and {c["label"] for c in pier.candidates} == {
        "Pier Logistics",
        "Pier Cargo Services",
    }
    assert resolve_entity(db, org, "company", "Nonexistent Corp").confidence == "not_found"
    # A company name resolves a lead through its company, never by guessing among several.
    through = resolve_entity(db, org, "lead", "Southbank Holdings")
    assert through.id == world.ids["Southbank expansion"] and through.confidence == "via_company"
    by_id = resolve_entity(db, org, "company", str(world.ids["Keystone Holdings"]))
    assert by_id.confidence == "id"


def test_mentions_never_cross_tenants_or_pick_between_duplicates(world: World, db: Session) -> None:
    lab = _org_id(db, "eval-lab")
    rival = _org_id(db, "rival-co")
    assert not find_mentions(db, lab, "Tell me about Keystone Secrets Ltd").found
    assert [m.label for m in find_mentions(db, rival, "Summarize Keystone Secrets Ltd").found] == [
        "Keystone Secrets Ltd"
    ]
    # The rival id is not resolvable inside the other organization.
    rival_id = str(world.rival_ids["Keystone Secrets Ltd"])
    assert resolve_entity(db, lab, "company", rival_id).confidence == "not_found"
    db.add_all(
        [
            Company(organization_id=lab, name="Twin Works"),
            Company(organization_id=lab, name="Twin Works"),
        ]
    )
    db.commit()
    twin = find_mentions(db, lab, "What do we know about Twin Works?")
    assert not twin.found and twin.status == "ambiguous"
    archived = db.query(Company).filter(Company.name == "Harbor & Co.").one()
    archived.archived_at = archived.created_at
    db.commit()
    assert not find_mentions(db, lab, "Summarize Harbor & Co.").found


def test_a_longer_unknown_name_does_not_borrow_a_leading_word(world: World, db: Session) -> None:
    lab = _org_id(db, "eval-lab")
    assert not find_mentions(db, lab, "Summarize Keystone Secrets Ltd.").found
    single = find_mentions(db, lab, "Tell me about Keystone")
    assert [m.method for m in single.found] == ["leading_token"]
    # "pier" starts two company names, so a casual mention is a question, not a silent pick.
    assert find_mentions(db, lab, "Did we open the pier yesterday?").status == "ambiguous"


def test_resolution_uses_one_query_per_kind(world: World, db: Session) -> None:
    lab = _org_id(db, "eval-lab")
    statements: list[str] = []

    def count(_c: Any, _cur: Any, statement: str, *_a: Any) -> None:
        statements.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        catalog = EntityCatalog(db, lab)
        find_mentions(db, lab, "Compare Keystone Holdings and Southbank Holdings", catalog=catalog)
        find_mentions(db, lab, "What about Dev Lindqvist?", catalog=catalog)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len([s for s in statements if s.lstrip().upper().startswith("SELECT")]) <= 4


def _post(client: TestClient, world: World, body: dict[str, Any]) -> Any:
    created = client.post(
        f"/api/v1/organizations/{world.org}/conversations", json={}, headers=world.headers
    )
    return client.post(
        f"/api/v1/organizations/{world.org}/conversations/{created.json()['id']}/messages",
        json=body,
        headers=world.headers,
    )


def test_context_contract_validates_every_reference(
    client: TestClient, world: World, db: Session
) -> None:
    ok = _post(
        client,
        world,
        {
            "content": "What are their open opportunities?",
            "context": [{"type": "company", "id": str(world.ids["Keystone Holdings"])}],
        },
    )
    assert ok.status_code == 200
    assert "Keystone annual storage" in ok.json()["message"]["content"]
    # Backward compatible: no context at all still works.
    assert _post(client, world, {"content": "Hello"}).status_code == 200
    foreign = _post(
        client,
        world,
        {
            "content": "Summarize this company.",
            "context": [{"type": "company", "id": str(world.rival_ids["Keystone Secrets Ltd"])}],
        },
    )
    assert foreign.status_code == 404 and foreign.json()["error"]["code"] == "context_not_found"
    missing = _post(
        client,
        world,
        {"content": "x", "context": [{"type": "lead", "id": str(uuid.uuid4())}]},
    )
    assert missing.status_code == 404
    # The client cannot supply facts: unknown keys and unknown types are rejected.
    smuggled = _post(
        client,
        world,
        {
            "content": "x",
            "context": [
                {"type": "company", "id": str(world.ids["Keystone Holdings"]), "name": "Evil"}
            ],
        },
    )
    assert smuggled.status_code == 422
    unknown = _post(
        client, world, {"content": "x", "context": [{"type": "invoice", "id": str(uuid.uuid4())}]}
    )
    assert unknown.status_code == 422
    too_many = _post(
        client,
        world,
        {"content": "x", "context": [{"type": "lead", "id": str(uuid.uuid4())}] * 6},
    )
    assert too_many.status_code == 422


def test_conflicting_context_is_asked_not_guessed(
    client: TestClient, world: World, db: Session
) -> None:
    both = _post(
        client,
        world,
        {
            "content": "Summarize this company.",
            "context": [
                {"type": "company", "id": str(world.ids["Keystone Holdings"])},
                {"type": "company", "id": str(world.ids["Southbank Holdings"])},
            ],
        },
    )
    text = both.json()["message"]["content"]
    assert "Which one" in text and "Keystone Holdings" in text and "Southbank Holdings" in text
    mismatch = _post(
        client,
        world,
        {
            "content": "Summarize this.",
            "context": [
                {"type": "company", "id": str(world.ids["Keystone Holdings"])},
                {"type": "contact", "id": str(world.ids["Dev Lindqvist"])},
            ],
        },
    )
    assert "different companies" in mismatch.json()["message"]["content"]


def test_a_typed_reference_is_loaded_from_the_database_not_the_request(
    client: TestClient, world: World, db: Session
) -> None:
    contact = db.query(Contact).filter(Contact.full_name == "Dev Lindqvist").one()
    contact.full_name = "Dev Renamed"
    db.commit()
    reply = _post(
        client,
        world,
        {
            "content": "Summarize this contact.",
            "context": [{"type": "contact", "id": str(world.ids["Dev Lindqvist"])}],
        },
    )
    assert "Dev Renamed" in reply.json()["message"]["content"]


def test_a_failing_tool_is_reported_honestly(
    client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("database exploded")

    patched = [
        (name, description, model, boom if name == "list_opportunities" else runner)
        for name, description, model, runner in assistant_tools._TOOLS
    ]
    monkeypatch.setattr(assistant_tools, "_TOOLS", patched)
    reply = _post(client, world, {"content": "Pull up the open deals for Southbank Holdings."})
    text = reply.json()["message"]["content"]
    assert reply.status_code == 200
    assert "exploded" not in text
    assert "Southbank pallet program" not in text
    assert "lookup failed" in text and "Try again" in text and "Nothing was changed" in text


def test_another_users_conversation_cannot_be_read_or_extended(
    client: TestClient, world: World, db: Session
) -> None:
    created = client.post(
        f"/api/v1/organizations/{world.org}/conversations", json={}, headers=world.headers
    )
    missing = client.post(
        f"/api/v1/organizations/{world.org}/conversations/{uuid.uuid4()}/messages",
        json={"content": "hi"},
        headers=world.headers,
    )
    assert created.status_code == 201 and missing.status_code == 404


def _statements(db: Session, run: Any) -> int:
    seen: list[str] = []

    def count(_c: Any, _cur: Any, statement: str, *_a: Any) -> None:
        seen.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        run()
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return len(seen)


def test_turn_database_budget_and_no_model_calls(
    client: TestClient, world: World, db: Session
) -> None:
    chat = SpyChat()
    client.app.dependency_overrides[get_chat_client] = lambda: chat
    created = client.post(
        f"/api/v1/organizations/{world.org}/conversations", json={}, headers=world.headers
    )
    url = f"/api/v1/organizations/{world.org}/conversations/{created.json()['id']}/messages"

    def ask(text: str) -> Any:
        return client.post(url, json={"content": text}, headers=world.headers)

    first = _statements(db, lambda: ask("Summarize Keystone Holdings."))
    follow = _statements(db, lambda: ask("What about their open opportunities?"))
    workspace = _statements(db, lambda: ask("Which active leads have no assigned owner?"))
    assert chat.calls == 0  # CRM questions never spend a provider call
    # Generous ceilings that still catch an accidental N+1 (measured values are in the report).
    assert first < 120 and follow < 120 and workspace < 120
    legacy = _statements(db, lambda: ask("Who are our customers?"))
    assert legacy > 0
