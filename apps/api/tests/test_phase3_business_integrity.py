from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.identity.models import MembershipRole
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login


def _org(payload: dict[str, object]) -> str:
    memberships = payload["memberships"]
    assert isinstance(memberships, list)
    return str(memberships[0]["organization_id"])


def _csrf(payload: dict[str, object]) -> dict[str, str]:
    return {"X-CSRF-Token": str(payload["csrf_token"])}


def test_pipeline_and_opportunity_creation_enforce_workspace_contract(
    client: TestClient, db: Session
) -> None:
    admin = make_user(db, "phase3-admin@example.com")
    staff = make_user(db, "phase3-staff@example.com")
    outsider = make_user(db, "phase3-outsider@example.com")
    organization = make_organization(db, "Phase 3 Workspace", "phase3-workspace")
    other = make_organization(db, "Other Workspace", "phase3-other")
    make_membership(db, admin, organization, MembershipRole.admin)
    make_membership(db, staff, organization, MembershipRole.staff)
    make_membership(db, outsider, other, MembershipRole.admin)

    admin_session = login(client, admin.email, PASSWORD)
    root = f"/api/v1/organizations/{_org(admin_session)}"
    headers = _csrf(admin_session)

    stage = client.post(
        f"{root}/pipeline/stages",
        json={"label": "Proposal Review", "position": 0, "probability": 0.4},
        headers=headers,
    )
    assert stage.status_code == 201, stage.text
    assert stage.json()["key"] == "proposal-review"

    duplicate = client.post(
        f"{root}/pipeline/stages",
        json={"label": "Proposal Review", "position": 1},
        headers=headers,
    )
    assert duplicate.status_code == 409, duplicate.text

    client.cookies.clear()
    staff_session = login(client, staff.email, PASSWORD)
    staff_stage = client.post(
        f"{root}/pipeline/stages",
        json={"label": "Staff Stage", "position": 1},
        headers=_csrf(staff_session),
    )
    assert staff_stage.status_code == 403, staff_stage.text

    client.cookies.clear()
    admin_session = login(client, admin.email, PASSWORD)
    invalid_owner = client.post(
        f"{root}/opportunities",
        json={
            "title": "Foreign owner must fail",
            "stage": "proposal-review",
            "owner_user_id": str(outsider.id),
        },
        headers=_csrf(admin_session),
    )
    assert invalid_owner.status_code == 404
    assert invalid_owner.json()["error"]["code"] == "owner_not_found"

    invalid_stage = client.post(
        f"{root}/opportunities",
        json={"title": "Unknown stage must fail", "stage": "does-not-exist"},
        headers=_csrf(admin_session),
    )
    assert invalid_stage.status_code == 422
    assert invalid_stage.json()["error"]["code"] == "invalid_pipeline_stage"

    created = client.post(
        f"{root}/opportunities",
        json={
            "title": "Qualified proposal",
            "stage": "proposal-review",
            "owner_user_id": str(admin.id),
            "expected_close_date": "2027-03-15T10:30:00Z",
        },
        headers=_csrf(admin_session),
    )
    assert created.status_code == 201, created.text
    opportunity_id = created.json()["id"]
    listed = client.get(f"{root}/opportunities")
    stored = next(row for row in listed.json() if row["id"] == opportunity_id)
    assert stored["stage"] == "proposal-review"
    assert stored["owner_user_id"] == str(admin.id)
    assert stored["expected_close_date"].startswith("2027-03-15T10:30:00")


def test_task_updates_persist_due_date_and_reject_foreign_assignees(
    client: TestClient, db: Session
) -> None:
    admin = make_user(db, "phase3-task-admin@example.com")
    outsider = make_user(db, "phase3-task-outsider@example.com")
    organization = make_organization(db, "Task Workspace", "phase3-task-workspace")
    other = make_organization(db, "Other Task Workspace", "phase3-task-other")
    make_membership(db, admin, organization, MembershipRole.admin)
    make_membership(db, outsider, other, MembershipRole.admin)

    session = login(client, admin.email, PASSWORD)
    root = f"/api/v1/organizations/{_org(session)}"
    headers = _csrf(session)
    created = client.post(
        f"{root}/workflow-tasks",
        json={
            "title": "Review proposal",
            "due_at": "2027-02-01T09:00:00Z",
            "assignee_user_id": str(admin.id),
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]

    foreign = client.patch(
        f"{root}/workflow-tasks/{task_id}",
        json={"status": "in_progress", "assignee_user_id": str(outsider.id)},
        headers=headers,
    )
    assert foreign.status_code == 404, foreign.text
    assert foreign.json()["error"]["code"] == "assignee_not_found"

    updated = client.patch(
        f"{root}/workflow-tasks/{task_id}",
        json={
            "status": "completed",
            "assignee_user_id": None,
            "due_at": "2027-02-02T09:30:00Z",
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["status"] == "completed"
    assert updated.json()["assignee_user_id"] is None
    assert updated.json()["due_at"].startswith("2027-02-02T09:30:00")

    stored = client.get(f"{root}/workflow-tasks").json()[0]
    assert stored["due_at"].startswith("2027-02-02T09:30:00")
    assert stored["assignee_user_id"] is None
