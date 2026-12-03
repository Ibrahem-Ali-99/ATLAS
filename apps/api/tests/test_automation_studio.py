import pytest

from app.domains.automation.runtime import compile_graph, validate_executable_graph
from app.domains.automation.studio import (
    GraphDefinition,
    GraphEdge,
    GraphNode,
    instantiate_template,
    registry_payload,
    validate_graph,
)
from app.domains.identity.models import MembershipRole
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf


def graph(*nodes: GraphNode, edges: list[GraphEdge] | None = None) -> GraphDefinition:
    return GraphDefinition(nodes=list(nodes), edges=edges or [])


def test_registry_contains_requested_categories_and_templates() -> None:
    payload = registry_payload()
    categories = {item["category"] for item in payload["node_types"]}
    assert {
        "trigger",
        "logic",
        "crm",
        "intelligence",
        "approval",
        "communication",
        "integration",
        "control",
    } <= categories
    assert {item["id"] for item in payload["templates"]} == {
        "inquiry-review",
        "lead-approval",
        "overdue-opportunity-follow-up",
        "workflow-failure-investigation",
        "approval-escalation",
        "scheduled-pipeline-review",
        "qualified-lead-follow-up",
        "client-onboarding-checklist",
        "viewing-coordination-task",
    }
    assert all(item["runtime_compatibility"] == "supported" for item in payload["templates"])
    assert all(item["required_permissions"] for item in payload["templates"])


def test_template_instantiation_is_deep_copied_and_allowlisted() -> None:
    first = instantiate_template(
        "scheduled-pipeline-review",
        {"interval_seconds": 3600, "task_title": "Review enterprise pipeline", "priority": "high"},
    )
    second = instantiate_template("scheduled-pipeline-review")
    first.nodes[0].config["interval_seconds"] = 120
    assert second.nodes[0].config["interval_seconds"] == 86400
    assert first.nodes[1].config["title"] == "Review enterprise pipeline"

    with pytest.raises(ValueError, match="unsupported field"):
        instantiate_template(
            "scheduled-pipeline-review", {"webhook_url": "https://example.invalid"}
        )
    with pytest.raises(ValueError, match="Credentials"):
        instantiate_template("scheduled-pipeline-review", {"task_title": "x", "api_token": "never"})


def test_valid_review_graph_is_executable() -> None:
    issues = validate_graph(
        graph(
            GraphNode(id="trigger", type="new_inquiry"),
            GraphNode(id="task", type="create_task", config={"title": "Review inquiry"}),
            GraphNode(id="end", type="end"),
            edges=[
                GraphEdge(id="a", source="trigger", target="task"),
                GraphEdge(id="b", source="task", target="end"),
            ],
        )
    )
    assert not [issue for issue in issues if issue.severity == "error"]
    assert not issues
    assert not validate_executable_graph(
        graph(
            GraphNode(id="trigger", type="new_inquiry"),
            GraphNode(id="task", type="create_task", config={"title": "Review inquiry"}),
            GraphNode(id="end", type="end"),
            edges=[
                GraphEdge(id="a", source="trigger", target="task"),
                GraphEdge(id="b", source="task", target="end"),
            ],
        )
    )
    assert (
        compile_graph(
            graph(
                GraphNode(id="trigger", type="new_inquiry"),
                GraphNode(id="task", type="create_task", config={"title": "Review inquiry"}),
                GraphNode(id="end", type="end"),
                edges=[
                    GraphEdge(id="a", source="trigger", target="task"),
                    GraphEdge(id="b", source="task", target="end"),
                ],
            )
        ).entry_node_id
        == "trigger"
    )


def test_validator_rejects_cycles_unknown_edges_and_exposed_credentials() -> None:
    issues = validate_graph(
        graph(
            GraphNode(id="trigger", type="manual_trigger", config={"api_token": "never"}),
            GraphNode(id="end", type="end"),
            edges=[
                GraphEdge(id="a", source="trigger", target="end"),
                GraphEdge(id="b", source="end", target="trigger"),
                GraphEdge(id="c", source="missing", target="end"),
            ],
        )
    )
    codes = {issue.code for issue in issues}
    assert {"credential_exposure", "cycle", "edge_reference"} <= codes


def test_validator_requires_approval_before_consequential_steps() -> None:
    issues = validate_graph(
        graph(
            GraphNode(id="trigger", type="manual_trigger"),
            GraphNode(
                id="update", type="update_lead", config={"field": "status", "value": "qualified"}
            ),
            GraphNode(id="end", type="end"),
            edges=[
                GraphEdge(id="a", source="trigger", target="update"),
                GraphEdge(id="b", source="update", target="end"),
            ],
        )
    )
    assert any(issue.code == "approval_required" and issue.node_id == "update" for issue in issues)


def test_studio_is_tenant_scoped_versioned_and_optimistic(client, db) -> None:
    org = make_organization(db, "Studio Workspace", "studio-workspace")
    other = make_organization(db, "Other Studio Workspace", "other-studio-workspace")
    admin = make_user(db, "studio-admin@example.com")
    make_membership(db, admin, org, MembershipRole.admin)
    make_membership(db, admin, other, MembershipRole.admin)
    headers = _csrf(login(client, admin.email, PASSWORD))
    path = f"/api/v1/organizations/{org.id}/automation-studio"
    payload = {
        "name": "Review inquiries",
        "slug": "review-inquiries",
        "description": "A persisted graph design",
        "graph": {
            "schema_version": 1,
            "nodes": [
                {
                    "id": "trigger",
                    "type": "manual_trigger",
                    "config": {},
                    "ui": {"x": 80, "y": 100},
                },
                {"id": "end", "type": "end", "config": {}, "ui": {"x": 360, "y": 100}},
            ],
            "edges": [{"id": "edge-1", "source": "trigger", "target": "end"}],
        },
    }
    created = client.post(f"{path}/workflows", json=payload, headers=headers)
    assert created.status_code == 201, created.text
    workflow_id = created.json()["id"]
    assert created.json()["draft_version"] == 1
    instantiated = client.post(
        f"{path}/templates/scheduled-pipeline-review/instantiate",
        json={
            "name": "Hourly pipeline review",
            "slug": "hourly-pipeline-review",
            "configuration": {"interval_seconds": 3600, "task_title": "Review pipeline"},
        },
        headers=headers,
    )
    assert instantiated.status_code == 201, instantiated.text
    assert instantiated.json()["draft"]["graph"]["nodes"][0]["config"]["interval_seconds"] == 3600
    assert client.get(f"{path}/workflows/{workflow_id}").status_code == 200
    changed = {**payload["graph"], "nodes": [*payload["graph"]["nodes"]]}
    changed["nodes"][1]["label"] = "Stop here"
    saved = client.patch(
        f"{path}/workflows/{workflow_id}/draft",
        json={"graph": changed, "expected_version": 1},
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["draft_version"] == 2
    stale = client.patch(
        f"{path}/workflows/{workflow_id}/draft",
        json={"graph": changed, "expected_version": 1},
        headers=headers,
    )
    assert stale.status_code == 409
    published = client.post(f"{path}/workflows/{workflow_id}/publish", json={}, headers=headers)
    assert published.status_code == 200, published.text
    assert published.json()["execution_mode"] == "design_only"
    versions = client.get(f"{path}/workflows/{workflow_id}/versions")
    assert versions.status_code == 200
    assert [item["version"] for item in versions.json()] == [2, 1]
    duplicate = client.post(
        f"{path}/workflows/{workflow_id}/duplicate",
        json={"name": "Review inquiries copy", "slug": "review-inquiries-copy"},
        headers=headers,
    )
    assert duplicate.status_code == 201, duplicate.text
    assert (
        client.get(
            f"/api/v1/organizations/{other.id}/automation-studio/workflows/{workflow_id}"
        ).status_code
        == 404
    )
