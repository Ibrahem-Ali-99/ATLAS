"""Phase 2.3: server-side CRM list views (filters, sort, pagination, tenancy)."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.factories import PASSWORD
from tests.helpers import login
from tests.test_crm_integrity_and_metrics import _company, _contact, _Ctx, _setup


def _get(ctx: _Ctx, path: str, **params: object) -> dict[str, object]:
    response = ctx.client.get(f"{ctx.root}/crm{path}", params=params)  # type: ignore[arg-type]
    assert response.status_code == 200, response.text
    return response.json()


def _seed_leads(ctx: _Ctx) -> dict[str, str]:
    company = _company(ctx, "Harbor Works")
    contact = _contact(ctx, "Mira Cole", company)
    ids = {}
    for title, status, owner in (
        ("Alpha lead", "new", True),
        ("Bravo lead", "qualified", False),
        ("Charlie lead", "won", False),
        ("Delta lead", "lost", True),
        ("Echo lead", "contacted", False),
    ):
        body: dict[str, object] = {"title": title, "status": status, "company_id": company}
        if title == "Alpha lead":
            body["contact_id"] = contact
        if not owner:
            body["owner_user_id"] = None
        ids[title] = str(ctx.post("/leads", body)["id"])
    return ids


def test_leads_filter_over_complete_dataset_and_paginate(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "views-leads")
    _seed_leads(ctx)
    everything = _get(ctx, "/leads", page_size=2, sort="title", direction="asc")
    assert everything["total"] == 5
    assert [row["title"] for row in everything["items"]] == ["Alpha lead", "Bravo lead"]  # type: ignore[union-attr]
    second = _get(ctx, "/leads", page=2, page_size=2, sort="title", direction="asc")
    assert [row["title"] for row in second["items"]] == ["Charlie lead", "Delta lead"]  # type: ignore[union-attr]

    active = _get(ctx, "/leads", active="true", page_size=100)
    assert {row["status"] for row in active["items"]} == {"new", "contacted", "qualified"}  # type: ignore[union-attr]
    assert active["total"] == 3

    unowned = _get(ctx, "/leads", active="true", unassigned="true")
    assert {row["title"] for row in unowned["items"]} == {"Bravo lead", "Echo lead"}  # type: ignore[union-attr]
    assert all(row["owner_name"] is None for row in unowned["items"])  # type: ignore[union-attr]

    multi = ctx.client.get(f"{ctx.root}/crm/leads", params=[("status", "won"), ("status", "lost")])
    assert multi.json()["total"] == 2
    searched = _get(ctx, "/leads", q="mira")
    assert [row["title"] for row in searched["items"]] == ["Alpha lead"]  # type: ignore[union-attr]
    assert searched["items"][0]["company_name"] == "Harbor Works"  # type: ignore[index]


def test_invalid_query_values_are_rejected(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "views-validation")
    for path, params in (
        ("/leads", {"status": "bogus"}),
        ("/leads", {"sort": "password"}),
        ("/leads", {"page_size": 1000}),
        ("/leads", {"owner_user_id": "not-a-uuid"}),
        ("/tasks", {"priority": "whenever"}),
        ("/opportunities", {"currency": "dollars"}),
        ("/companies", {"archived": "maybe"}),
    ):
        response = ctx.client.get(f"{ctx.root}/crm{path}", params=params)
        assert response.status_code == 422, (path, params, response.text)


def test_views_never_return_another_organizations_records(client: TestClient, db: Session) -> None:
    first = _setup(client, db, "views-tenant-a")
    _seed_leads(first)
    second = _setup(client, db, "views-tenant-b")
    assert _get(second, "/leads")["total"] == 0
    assert _get(second, "/companies")["total"] == 0
    # The first user (signed in again; the test client holds one session) cannot read the second
    # organization's view.
    login(client, first.user.email, PASSWORD)
    response = client.get(f"{second.root}/crm/leads")
    assert response.status_code in {401, 403, 404}


def test_opportunity_filters_totals_and_currency_separation(
    client: TestClient, db: Session
) -> None:
    ctx = _setup(client, db, "views-opps")
    company = _company(ctx, "Pier Co")
    future = (datetime.now(UTC) + timedelta(days=20)).isoformat()
    past = (datetime.now(UTC) - timedelta(days=5)).isoformat()
    for title, stage, value, currency, close in (
        ("Deal A", "new", 100, "USD", future),
        ("Deal B", "new", 50, "EUR", past),
        ("Deal C", "qualified", 200, "USD", future),
    ):
        ctx.post(
            "/opportunities",
            {
                "title": title,
                "stage": stage,
                "value": value,
                "currency": currency,
                "expected_close_date": close,
                "company_id": company,
            },
        )
    page = _get(ctx, "/opportunities", open="true", page_size=2, sort="value", direction="desc")
    assert page["total"] == 3
    assert len(page["items"]) == 2  # type: ignore[arg-type]
    assert page["items"][0]["title"] == "Deal C"  # type: ignore[index]
    by_stage = page["summary"]["by_stage"]  # type: ignore[index]
    totals = {(row["stage"], row["currency"]): row["value"] for row in by_stage}
    assert totals == {("new", "USD"): 100.0, ("new", "EUR"): 50.0, ("qualified", "USD"): 200.0}
    assert _get(ctx, "/opportunities", stage="new")["total"] == 2
    assert _get(ctx, "/opportunities", currency="eur")["total"] == 1
    assert _get(ctx, "/opportunities", past_expected_close="true")["total"] == 1
    assert _get(ctx, "/opportunities", open="false")["total"] == 0
    assert _get(ctx, "/opportunities", q="pier")["total"] == 3


def test_task_filters_use_the_overdue_definition(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "views-tasks")
    now = datetime.now(UTC)
    overdue = ctx.post(
        "/workflow-tasks",
        {"title": "Late", "due_at": (now - timedelta(days=2)).isoformat(), "priority": "high"},
    )
    ctx.post("/workflow-tasks", {"title": "Later", "due_at": (now + timedelta(days=2)).isoformat()})
    done = ctx.post(
        "/workflow-tasks",
        {"title": "Finished", "due_at": (now - timedelta(days=9)).isoformat(), "priority": "low"},
    )
    ctx.client.patch(
        f"{ctx.root}/workflow-tasks/{done['id']}", json={"status": "completed"}, headers=ctx.headers
    )
    late = _get(ctx, "/tasks", overdue="true")
    assert [row["title"] for row in late["items"]] == ["Late"]  # type: ignore[union-attr]
    assert late["items"][0]["overdue"] is True  # type: ignore[index]
    assert overdue["priority"] == "high"
    assert _get(ctx, "/tasks", incomplete="true")["total"] == 2
    assert _get(ctx, "/tasks", incomplete="false")["total"] == 1
    assert _get(ctx, "/tasks", priority="high")["total"] == 1
    by_due = _get(ctx, "/tasks", sort="due", direction="asc")
    assert [row["title"] for row in by_due["items"]][0] == "Finished"  # type: ignore[union-attr]
    assert by_due["summary"] == {"overdue": 1}  # type: ignore[comparison-overlap]
    mine = _get(ctx, "/tasks", assignee_user_id=str(ctx.user.id))
    assert mine["total"] == 3


def test_archived_modes_and_company_counts(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "views-archive")
    company = _company(ctx, "Orbit Ltd")
    _contact(ctx, "Sam Reed", company)
    ctx.post("/leads", {"title": "Orbit lead", "status": "new", "company_id": company})
    row = _get(ctx, "/companies")["items"][0]  # type: ignore[index]
    assert (row["contact_count"], row["active_lead_count"], row["open_opportunity_count"]) == (
        1,
        1,
        0,
    )
    contact_id = _get(ctx, "/contacts")["items"][0]["id"]  # type: ignore[index]
    ctx.client.delete(f"{ctx.root}/contacts/{contact_id}", headers=ctx.headers)
    assert _get(ctx, "/contacts")["total"] == 0
    assert _get(ctx, "/contacts", archived="only")["total"] == 1
    assert _get(ctx, "/contacts", archived="include")["total"] == 1
    assert _get(ctx, "/companies")["items"][0]["contact_count"] == 0  # type: ignore[index]


def test_interactions_inquiries_and_contacts_views(client: TestClient, db: Session) -> None:
    ctx = _setup(client, db, "views-misc")
    company = _company(ctx, "Quill Inc")
    lead = ctx.post("/leads", {"title": "Quill lead", "status": "new", "company_id": company})
    ctx.post(f"/leads/{lead['id']}/interactions", {"kind": "call", "body": "Discussed pricing"})
    ctx.post(f"/leads/{lead['id']}/interactions", {"kind": "note", "body": "Sent deck"})
    ctx.post("/inquiries", {"subject": "Pricing?", "body": "Need a quote", "company_id": company})
    interactions = _get(ctx, "/interactions", kind="call")
    assert interactions["total"] == 1
    assert interactions["items"][0]["lead_title"] == "Quill lead"  # type: ignore[index]
    assert _get(ctx, "/interactions", company_id=company)["total"] == 2
    assert _get(ctx, "/interactions", q="deck")["total"] == 1
    inquiries = _get(ctx, "/inquiries", q="quote")
    assert inquiries["items"][0]["company_name"] == "Quill Inc"  # type: ignore[index]
    assert _get(ctx, "/inquiries", linked="true")["total"] == 0
    assert _get(ctx, "/leads", active="true")["items"][0]["interaction_count"] == 2  # type: ignore[index]


def test_id_filter_resolves_one_record_for_related_navigation(
    client: TestClient, db: Session
) -> None:
    ctx = _setup(client, db, "views-id")
    company = _company(ctx, "Lookup Co")
    _company(ctx, "Other Co")
    found = _get(ctx, "/companies", id=company)
    assert [row["name"] for row in found["items"]] == ["Lookup Co"]  # type: ignore[union-attr]
