import pytest

from app.errors import NotFound
from app.workflows.base import WorkflowInputError
from app.workflows.registry import load_workflows


def test_registry_discovers_workflows_without_an_explicit_list():
    registry = load_workflows()
    slugs = {workflow.slug for workflow in registry.all()}
    assert {"marketing_copy", "product_image"} <= slugs


def test_registry_rejects_unknown_slug():
    with pytest.raises(NotFound):
        load_workflows().get("generate_interpretive_dance")


def test_inputs_are_validated_against_the_workflow_schema():
    workflow = load_workflows().get("marketing_copy")

    parsed = workflow.parse_inputs({"topic": "Autumn sneakers", "tone": "playful"})
    assert parsed.length == "medium", "defaults should be materialised at parse time"

    with pytest.raises(WorkflowInputError) as excinfo:
        workflow.parse_inputs({"topic": "no", "tone": "sarcastic"})
    fields = {detail["field"] for detail in excinfo.value.details}
    assert fields == {"topic", "tone"}


async def test_catalogue_exposes_json_schema_for_the_ui(client):
    response = await client.get("/api/workflows")
    assert response.status_code == 200

    by_slug = {workflow["slug"]: workflow for workflow in response.json()}
    copy_schema = by_slug["marketing_copy"]["input_schema"]

    # The UI builds its form from exactly this, so the contract is worth asserting.
    assert set(copy_schema["properties"]) == {"topic", "tone", "length"}
    assert copy_schema["properties"]["tone"]["enum"] == [
        "friendly",
        "professional",
        "playful",
        "urgent",
    ]
    assert copy_schema["required"] == ["topic"]
    assert by_slug["product_image"]["kind"] == "image"


async def test_trigger_rejects_bad_inputs_with_field_details(client, project_id):
    response = await client.post(
        "/api/runs",
        json={
            "workflow_slug": "marketing_copy",
            "project_id": project_id,
            "inputs": {"topic": "x", "length": "epic"},
        },
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "invalid_input"
    assert {detail["field"] for detail in body["details"]} == {"topic", "length"}


async def test_trigger_with_unknown_workflow_is_404(client, project_id):
    response = await client.post(
        "/api/runs",
        json={
            "workflow_slug": "nope",
            "project_id": project_id,
            "inputs": {},
        },
    )
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
