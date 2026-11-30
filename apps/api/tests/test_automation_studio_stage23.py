import pytest

from app.domains.automation.runtime import validate_executable_graph
from app.domains.automation.studio import (
    instantiate_template,
    starter_templates,
    validate_graph,
)

TEMPLATE_IDS = [item.id for item in starter_templates()]


def test_template_catalog_has_complete_acceptance_metadata() -> None:
    templates = starter_templates()
    assert len(templates) == 6
    for template in templates:
        assert template.business_category
        assert template.intended_outcome
        assert template.supported_trigger
        assert template.required_node_types
        assert template.required_permissions
        assert template.approval_requirements
        assert template.limitations


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
def test_template_graph_is_structurally_valid(template_id: str) -> None:
    template = next(item for item in starter_templates() if item.id == template_id)
    assert validate_graph(template.graph) == []


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
def test_template_graph_is_executable_by_the_bounded_runtime(template_id: str) -> None:
    template = next(item for item in starter_templates() if item.id == template_id)
    assert validate_executable_graph(template.graph) == []


@pytest.mark.parametrize("template_id", TEMPLATE_IDS)
def test_template_instantiation_does_not_share_graph_state(template_id: str) -> None:
    first = instantiate_template(template_id)
    second = instantiate_template(template_id)
    first.nodes[0].config["stage23_probe"] = "one"
    assert "stage23_probe" not in second.nodes[0].config


def test_template_configuration_rejects_unregistered_fields() -> None:
    with pytest.raises(ValueError, match="unsupported field"):
        instantiate_template(
            "scheduled-pipeline-review", {"webhook_url": "https://example.invalid"}
        )


def test_template_configuration_rejects_credentials_before_allowlist_lookup() -> None:
    with pytest.raises(ValueError, match="Credentials"):
        instantiate_template("scheduled-pipeline-review", {"api_token": "never"})
