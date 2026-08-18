from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.db import Database
from app.main import create_app
from app.runner.executor import RunExecutor
from app.runner.queue import InlineJobQueue
from app.seed import DEMO_ORG_ID


@pytest.fixture
def settings(tmp_path) -> Settings:
    """A throwaway database, no artificial latency, no random failures.

    Tests that care about failure flip `image_workflow_failure_rate` themselves,
    so nothing in the suite depends on chance.
    """
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        image_workflow_failure_rate=0.0,
        workflow_speed_factor=0.0,
        worker_count=1,
    )


@pytest_asyncio.fixture
async def app(settings: Settings) -> AsyncIterator:
    """The real app, wired with the inline queue instead of the worker pool.

    Swapping only the `JobQueue` means every request goes through the same
    routes, executor and models as production, but a trigger returns with the
    run already in a terminal state - no polling, no sleeps, no flakes.
    """
    application = create_app(
        settings=settings, queue_factory=lambda executor: InlineJobQueue(executor.execute)
    )
    async with application.router.lifespan_context(application):
        yield application


@pytest_asyncio.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client


@pytest.fixture
def db(app) -> Database:
    return app.state.db


@pytest.fixture
def executor(app) -> RunExecutor:
    return app.state.executor


@pytest_asyncio.fixture
async def project_id(client: AsyncClient) -> str:
    response = await client.get("/api/projects")
    assert response.status_code == 200, response.text
    return response.json()[0]["id"]


@pytest.fixture
def org_id() -> str:
    return DEMO_ORG_ID


@pytest.fixture
def trigger(client: AsyncClient):
    """Trigger a run and return it. With the inline queue it is already finished."""

    async def _trigger(
        workflow_slug: str,
        project_id: str,
        inputs: dict,
        asset_id: str | None = None,
    ) -> dict:
        response = await client.post(
            "/api/runs",
            json={
                "workflow_slug": workflow_slug,
                "project_id": project_id,
                "asset_id": asset_id,
                "inputs": inputs,
            },
        )
        assert response.status_code == 202, response.text
        return response.json()

    return _trigger
