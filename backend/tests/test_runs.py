import asyncio

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.main import create_app
from app.models import Run, RunAttempt, RunStatus
from app.runner.worker import INTERRUPTED_ERROR, recover_interrupted_runs

IMAGE_INPUTS = {"product": "Ceramic pour-over kettle", "style": "neon", "aspect_ratio": "4:5"}


async def test_failed_run_records_the_error_and_produces_no_version(
    client, settings, project_id, trigger
):
    settings.image_workflow_failure_rate = 1.0

    run = await trigger("product_image", project_id, IMAGE_INPUTS)

    assert run["status"] == "failed"
    assert run["attempt_count"] == 1
    assert "503" in run["attempts"][0]["error"]
    assert run["produced_version_id"] is None

    asset = (await client.get(f"/api/assets/{run['asset_id']}")).json()
    assert asset["version_count"] == 0, "a failed run must not leave half-written content"
    assert asset["latest_run_status"] == "failed"


async def test_retry_reuses_stored_inputs_and_appends_an_attempt(
    client, settings, project_id, trigger
):
    settings.image_workflow_failure_rate = 1.0
    failed = await trigger("product_image", project_id, IMAGE_INPUTS)
    assert failed["status"] == "failed"

    settings.image_workflow_failure_rate = 0.0
    # Note the empty body: the client never re-sends inputs, so it cannot lose them.
    response = await client.post(f"/api/runs/{failed['id']}/retry")
    assert response.status_code == 202

    run = (await client.get(f"/api/runs/{failed['id']}")).json()
    assert run["status"] == "succeeded"
    assert run["attempt_count"] == 2
    assert run["inputs"] == failed["inputs"] == {**IMAGE_INPUTS, "notes": None}
    assert [attempt["status"] for attempt in run["attempts"]] == ["failed", "succeeded"]

    asset = (await client.get(f"/api/assets/{run['asset_id']}")).json()
    assert asset["version_count"] == 1
    assert asset["versions"][0]["version_number"] == 1, "the retry fills version 1, not 2"
    assert asset["versions"][0]["inputs"] == IMAGE_INPUTS | {"notes": None}


async def test_retrying_a_successful_run_is_a_conflict(client, project_id, trigger):
    run = await trigger("product_image", project_id, IMAGE_INPUTS)
    assert run["status"] == "succeeded"

    response = await client.post(f"/api/runs/{run['id']}/retry")
    assert response.status_code == 409
    assert "succeeded" in response.json()["message"]


async def test_cost_and_latency_are_recorded_per_attempt_and_aggregated(
    client, settings, project_id, trigger
):
    settings.image_workflow_failure_rate = 1.0
    failed = await trigger("product_image", project_id, IMAGE_INPUTS)
    settings.image_workflow_failure_rate = 0.0
    await client.post(f"/api/runs/{failed['id']}/retry")

    run = (await client.get(f"/api/runs/{failed['id']}")).json()
    first, second = run["attempts"]

    # The doomed attempt still cost money upstream, so the run's total is the
    # sum across attempts rather than "whatever the last one cost".
    assert first["cost_micro_usd"] == 500
    assert second["cost_micro_usd"] > 0
    assert run["total_cost_micro_usd"] == first["cost_micro_usd"] + second["cost_micro_usd"]
    assert run["total_cost_usd"] == round(run["total_cost_micro_usd"] / 1_000_000, 6)

    assert all(attempt["latency_ms"] is not None for attempt in run["attempts"])
    assert run["total_latency_ms"] == first["latency_ms"] + second["latency_ms"]
    assert all(attempt["started_at"] and attempt["finished_at"] for attempt in run["attempts"])


async def test_duplicate_delivery_does_not_execute_a_run_twice(
    client, executor, project_id, trigger
):
    """At-least-once queues re-deliver; a second delivery must be a no-op."""
    run = await trigger("marketing_copy", project_id, {"topic": "Winter coats"})

    await executor.execute(run["id"])

    after = (await client.get(f"/api/runs/{run['id']}")).json()
    assert after["attempt_count"] == 1
    assert after["total_cost_micro_usd"] == run["total_cost_micro_usd"]
    asset = (await client.get(f"/api/assets/{run['asset_id']}")).json()
    assert asset["version_count"] == 1


async def test_runs_stranded_by_a_restart_are_failed_and_retryable(
    client, db, project_id, trigger
):
    run = await trigger("marketing_copy", project_id, {"topic": "Winter coats"})

    # Simulate the process dying mid-flight: the row says running, the in-memory
    # queue that knew about it is gone.
    async with db.session() as session:
        stranded = await session.get(Run, run["id"])
        stranded.status = RunStatus.RUNNING
        attempt = await session.scalar(
            select(RunAttempt).where(RunAttempt.run_id == run["id"])
        )
        attempt.status = RunStatus.RUNNING
        await session.commit()

    assert await recover_interrupted_runs(db) == 1

    recovered = (await client.get(f"/api/runs/{run['id']}")).json()
    assert recovered["status"] == "failed"
    assert recovered["attempts"][0]["error"] == INTERRUPTED_ERROR

    retried = await client.post(f"/api/runs/{run['id']}/retry")
    assert retried.status_code == 202
    assert (await client.get(f"/api/runs/{run['id']}")).json()["status"] == "succeeded"


async def test_the_real_worker_pool_executes_a_run_off_the_request_path(settings):
    """The rest of the suite swaps in the inline queue, so cover what actually ships.

    Builds the app with no queue override, which wires up `InMemoryJobQueue` plus
    the `WorkerPool` started in the lifespan handler.
    """
    # Enough simulated latency that the trigger provably returns before the
    # workflow has finished, without making the test slow.
    settings.workflow_speed_factor = 0.05
    app = create_app(settings=settings)

    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            project_id = (await client.get("/api/projects")).json()[0]["id"]
            response = await client.post(
                "/api/runs",
                json={
                    "workflow_slug": "marketing_copy",
                    "project_id": project_id,
                    "inputs": {"topic": "Winter coats"},
                },
            )
            assert response.status_code == 202
            triggered = response.json()
            assert triggered["status"] in ("queued", "running"), "no work on the request path"

            # What a poll loop waits for, minus the sleeping.
            await asyncio.wait_for(app.state.queue.drain(), timeout=10)

            run = (await client.get(f"/api/runs/{triggered['id']}")).json()
            assert run["status"] == "succeeded"
            assert run["attempts"][0]["latency_ms"] is not None
            assert run["total_cost_micro_usd"] > 0

            asset = (await client.get(f"/api/assets/{run['asset_id']}")).json()
            assert asset["version_count"] == 1
