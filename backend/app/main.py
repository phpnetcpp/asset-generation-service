import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api.routes import router
from .config import Settings, get_settings
from .db import Database
from .errors import AppError
from .runner.executor import RunExecutor
from .runner.queue import InMemoryJobQueue, JobQueue
from .runner.worker import WorkerPool, recover_interrupted_runs
from .schemas import ErrorOut
from .seed import seed_if_empty
from .workflows.registry import load_workflows

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


QueueFactory = Callable[[RunExecutor], JobQueue]


def create_app(
    settings: Settings | None = None, queue_factory: QueueFactory | None = None
) -> FastAPI:
    """Build the app.

    `settings` and `queue_factory` are injectable so tests can run against a
    throwaway database with an inline queue - the only difference between test
    and production wiring is which `JobQueue` gets bound here. The factory takes
    the executor because a queue needs something to hand runs to.
    """
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = Database(settings.database_url)
        await db.create_all()
        async with db.session() as session:
            await seed_if_empty(session)

        registry = load_workflows()
        executor = RunExecutor(db=db, settings=settings, registry=registry)

        pool: WorkerPool | None = None
        if queue_factory is None:
            in_memory = InMemoryJobQueue()
            pool = WorkerPool(in_memory, executor.execute, size=settings.worker_count)
            app.state.queue = in_memory
        else:
            app.state.queue = queue_factory(executor)

        app.state.db = db
        app.state.settings = settings
        app.state.registry = registry
        app.state.executor = executor

        # The in-memory queue does not survive a restart, so anything left
        # mid-flight is failed with a retryable message instead of hanging.
        await recover_interrupted_runs(db)
        if pool is not None:
            await pool.start()

        try:
            yield
        finally:
            if pool is not None:
                await pool.stop()
            await db.dispose()

    app = FastAPI(title="Asset Generation API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        body = ErrorOut(
            code=exc.code, message=exc.message, details=getattr(exc, "details", None)
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
