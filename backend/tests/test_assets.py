COPY_INPUTS = {"topic": "Autumn sneaker drop", "tone": "playful", "length": "short"}


async def test_successful_run_creates_an_asset_with_version_one(client, project_id, trigger):
    run = await trigger("marketing_copy", project_id, COPY_INPUTS)
    assert run["status"] == "succeeded"

    asset = (await client.get(f"/api/assets/{run['asset_id']}")).json()
    assert asset["name"] == "Copy: Autumn sneaker drop"
    assert asset["kind"] == "text"
    assert asset["version_count"] == 1

    version = asset["versions"][0]
    assert version["version_number"] == 1
    assert version["run_id"] == run["id"]
    assert version["content"]["headline"] == "Autumn sneaker drop, but make it fun"
    # Inputs are read back through the run rather than copied onto the version.
    assert version["inputs"] == COPY_INPUTS


async def test_rerunning_with_tweaked_inputs_versions_the_same_asset(
    client, project_id, trigger
):
    first = await trigger("marketing_copy", project_id, COPY_INPUTS)
    asset_id = first["asset_id"]

    second = await trigger(
        "marketing_copy",
        project_id,
        {**COPY_INPUTS, "tone": "urgent", "length": "long"},
        asset_id=asset_id,
    )

    assert second["asset_id"] == asset_id, "a re-run must not fork a new asset"
    assert second["id"] != first["id"], "tweaked inputs are a new run, not a retry"

    asset = (await client.get(f"/api/assets/{asset_id}")).json()
    assert asset["version_count"] == 2
    assert [version["version_number"] for version in asset["versions"]] == [2, 1]

    latest, original = asset["versions"]
    assert latest["inputs"]["tone"] == "urgent"
    assert original["inputs"]["tone"] == "playful", "old versions keep their own inputs"
    assert latest["content"]["call_to_action"] == "Claim your spot today"

    # Only one asset exists in the project, and its runs are both listed.
    assets = (await client.get(f"/api/projects/{project_id}/assets")).json()
    assert [a["id"] for a in assets] == [asset_id]
    runs = (await client.get(f"/api/assets/{asset_id}/runs")).json()
    assert {run["id"] for run in runs} == {first["id"], second["id"]}


async def test_versions_of_a_different_workflow_are_rejected(client, project_id, trigger):
    run = await trigger("marketing_copy", project_id, COPY_INPUTS)

    response = await client.post(
        "/api/runs",
        json={
            "workflow_slug": "product_image",
            "project_id": project_id,
            "asset_id": run["asset_id"],
            "inputs": {"product": "Suede runners"},
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "conflict"


async def test_assets_are_scoped_to_their_project(client, trigger):
    projects = (await client.get("/api/projects")).json()
    first, second = projects[0]["id"], projects[1]["id"]

    run = await trigger("marketing_copy", first, COPY_INPUTS)

    assert [a["id"] for a in (await client.get(f"/api/projects/{first}/assets")).json()] == [
        run["asset_id"]
    ]
    assert (await client.get(f"/api/projects/{second}/assets")).json() == []

    # Triggering into a project that is not ours is indistinguishable from a
    # project that does not exist.
    response = await client.post(
        "/api/runs",
        json={
            "workflow_slug": "marketing_copy",
            "project_id": "00000000-0000-4000-8000-000000000000",
            "inputs": COPY_INPUTS,
        },
    )
    assert response.status_code == 404


async def test_image_workflow_produces_a_renderable_version(client, project_id, trigger):
    run = await trigger(
        "product_image", project_id, {"product": "Pour-over kettle", "aspect_ratio": "16:9"}
    )
    asset = (await client.get(f"/api/assets/{run['asset_id']}")).json()

    content = asset["versions"][0]["content"]
    assert asset["kind"] == "image"
    assert content["mime_type"] == "image/svg+xml"
    assert content["data_uri"].startswith("data:image/svg+xml;base64,")
    assert (content["width"], content["height"]) == (960, 540)
