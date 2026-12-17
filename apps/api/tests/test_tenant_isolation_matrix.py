"""Cross-organization access through the real API and database, with two fictional tenants."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.tenant_relationships import TENANT_RELATIONSHIPS, cross_tenant_violations
from app.domains.automation.models import WorkflowTask
from app.domains.crm.models import Company, Contact, Lead, Opportunity
from app.domains.identity.models import MembershipRole, Organization, User
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login


class Tenant:
    def __init__(self, db: Session, slug: str) -> None:
        self.organization: Organization = make_organization(db, slug.title(), slug)
        self.admin: User = make_user(db, f"{slug}@example.com")
        make_membership(db, self.admin, self.organization, MembershipRole.admin)
        self.root = f"/api/v1/organizations/{self.organization.id}"


def _sign_in(client: TestClient, tenant: Tenant) -> dict[str, str]:
    payload = login(client, tenant.admin.email, PASSWORD)
    return {"X-CSRF-Token": str(payload["csrf_token"])}


def _create(client: TestClient, url: str, headers: dict[str, str], body: dict[str, Any]) -> str:
    response = client.post(url, json=body, headers=headers)
    assert response.status_code in {200, 201}, f"{url}: {response.text}"
    return str(response.json()["id"])


def _records(client: TestClient, tenant: Tenant) -> dict[str, str]:
    headers = _sign_in(client, tenant)
    company = _create(client, f"{tenant.root}/companies", headers, {"name": "Acme Fictional"})
    contact = _create(
        client,
        f"{tenant.root}/contacts",
        headers,
        {"full_name": "Pat Example", "email": "pat@example.com", "company_id": company},
    )
    lead = _create(
        client,
        f"{tenant.root}/leads",
        headers,
        {"title": "Private lead", "company_id": company, "contact_id": contact},
    )
    opportunity = _create(
        client, f"{tenant.root}/opportunities", headers, {"title": "Private deal"}
    )
    inquiry = _create(
        client, f"{tenant.root}/inquiries", headers, {"subject": "Private", "body": "Private"}
    )
    task = _create(client, f"{tenant.root}/workflow-tasks", headers, {"title": "Private task"})
    return {
        "companies": company,
        "contacts": contact,
        "leads": lead,
        "opportunities": opportunity,
        "inquiries": inquiry,
        "workflow-tasks": task,
    }


@pytest.fixture
def tenants(client: TestClient, db: Session) -> tuple[Tenant, Tenant, dict[str, str]]:
    first, second = Tenant(db, "first"), Tenant(db, "second")
    foreign = _records(client, second)
    return first, second, foreign


def test_known_identifiers_from_another_tenant_are_not_readable_or_writable(
    client: TestClient, db: Session, tenants: tuple[Tenant, Tenant, dict[str, str]]
) -> None:
    first, second, foreign = tenants
    headers = _sign_in(client, first)
    allowed_refusals = {403, 404, 405}
    for resource, identifier in foreign.items():
        for root in (first.root, second.root):
            url = f"{root}/{resource}/{identifier}"
            for response in (
                client.get(url),
                client.patch(
                    url,
                    json={"title": "Taken", "name": "Taken"}
                    | ({"status": "completed"} if resource == "workflow-tasks" else {}),
                    headers=headers,
                ),
                client.delete(url, headers=headers),
            ):
                assert response.status_code in allowed_refusals, f"{url}: {response.text}"
    db.expire_all()
    assert db.get_one(Company, uuid.UUID(foreign["companies"])).name == "Acme Fictional"
    assert db.get_one(Contact, uuid.UUID(foreign["contacts"])).archived_at is None
    assert db.get_one(Lead, uuid.UUID(foreign["leads"])).title == "Private lead"
    assert db.get_one(Opportunity, uuid.UUID(foreign["opportunities"])).title == "Private deal"


@pytest.mark.parametrize(
    ("resource", "body"),
    [
        ("contacts", {"full_name": "X", "company_id": "companies"}),
        ("leads", {"title": "X", "company_id": "companies"}),
        ("leads", {"title": "X", "contact_id": "contacts"}),
        ("opportunities", {"title": "X", "company_id": "companies"}),
        ("opportunities", {"title": "X", "contact_id": "contacts"}),
        ("opportunities", {"title": "X", "lead_id": "leads"}),
        ("inquiries", {"subject": "X", "body": "X", "lead_id": "leads"}),
        ("inquiries", {"subject": "X", "body": "X", "company_id": "companies"}),
        ("workflow-tasks", {"title": "X", "lead_id": "leads"}),
        ("workflow-tasks", {"title": "X", "contact_id": "contacts"}),
        ("workflow-tasks", {"title": "X", "opportunity_id": "opportunities"}),
    ],
)
def test_relationships_cannot_point_at_another_tenant(
    client: TestClient,
    db: Session,
    tenants: tuple[Tenant, Tenant, dict[str, str]],
    resource: str,
    body: dict[str, str],
) -> None:
    first, _second, foreign = tenants
    headers = _sign_in(client, first)
    payload = {key: foreign.get(value, value) for key, value in body.items()}
    models = (Contact, Lead, Opportunity, WorkflowTask)

    def owned() -> int:
        return sum(
            db.scalar(
                select(func.count())
                .select_from(model)
                .where(model.organization_id == first.organization.id)
            )
            or 0
            for model in models
        )

    before = owned()
    response = client.post(f"{first.root}/{resource}", json=payload, headers=headers)

    assert response.status_code in {404, 409, 422}, response.text
    db.expire_all()
    assert owned() == before


@pytest.mark.parametrize(
    ("table", "column", "parent"),
    [
        ("contacts", "company_id", "companies"),
        ("leads", "company_id", "companies"),
        ("leads", "contact_id", "contacts"),
        ("opportunities", "lead_id", "leads"),
        ("inquiries", "lead_id", "leads"),
        ("workflow_tasks", "opportunity_id", "opportunities"),
    ],
)
def test_database_refuses_a_cross_tenant_reference(
    client: TestClient,
    db: Session,
    tenants: tuple[Tenant, Tenant, dict[str, str]],
    table: str,
    column: str,
    parent: str,
) -> None:
    first, _second, foreign = tenants
    mine = _records(client, first)
    key = "workflow-tasks" if table == "workflow_tasks" else table

    with pytest.raises(IntegrityError):
        db.execute(
            text(f"UPDATE {table} SET {column} = :foreign WHERE id = :mine"),
            {"foreign": foreign[parent], "mine": mine[key]},
        )
    db.rollback()


def test_deleting_a_parent_still_clears_optional_links(
    client: TestClient, db: Session, tenants: tuple[Tenant, Tenant, dict[str, str]]
) -> None:
    _first, second, foreign = tenants

    db.execute(text("DELETE FROM leads WHERE id = :id"), {"id": foreign["leads"]})
    db.execute(text("DELETE FROM contacts WHERE id = :id"), {"id": foreign["contacts"]})
    db.commit()
    db.execute(text("DELETE FROM organizations WHERE id = :id"), {"id": second.organization.id})
    db.commit()


@pytest.mark.parametrize("amount", ["Infinity", "NaN"])
def test_opportunity_value_must_be_a_finite_number(
    client: TestClient, db: Session, amount: str
) -> None:
    tenant = Tenant(db, "finite")
    headers = {**_sign_in(client, tenant), "Content-Type": "application/json"}

    response = client.post(
        f"{tenant.root}/opportunities",
        content=f'{{"title": "X", "value": {amount}}}',
        headers=headers,
    )

    assert response.status_code == 422, response.text
    assert db.scalar(select(func.count()).select_from(Opportunity)) == 0


def test_every_tenant_reference_has_an_organization_scoped_key(db: Session) -> None:
    single = db.execute(
        text(
            """
            WITH org AS (
                SELECT format('%I', table_name)::regclass AS oid
                FROM information_schema.columns
                WHERE table_schema = 'public' AND column_name = 'organization_id'
            )
            SELECT c.conrelid::regclass::text, a.attname, c.confrelid::regclass::text
            FROM pg_constraint c
            JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
            WHERE c.contype = 'f' AND cardinality(c.conkey) = 1
              AND a.attname <> 'organization_id'
              AND c.conrelid IN (SELECT oid FROM org)
              AND c.confrelid IN (SELECT oid FROM org)
            """
        )
    ).all()

    assert {tuple(row) for row in single} == set(TENANT_RELATIONSHIPS)


def test_preflight_reports_no_violation_for_consistent_records(
    db: Session, tenants: tuple[Tenant, Tenant, dict[str, str]]
) -> None:
    assert cross_tenant_violations(db.connection()) == {}
