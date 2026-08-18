import asyncio
import logging

from sqlalchemy import select

from ..db import Database
from ..models import Run, RunAttempt, RunStatus, utcnow
from .queue import InMemoryJobQueue, RunHandler

logger = logging.getLogger("app.runner")

INTERRUPTED_ERROR = "Interrupted by a server restart. Retry to pick up where this left off."


class WorkerPool:
    """A fixed number of tasks draining the in-process queue.

    Fixed rather than unbounded so a burst of triggers cannot open more upstream
    connections than we intend to pay for.
    """

    def __init__(self, queue: InMemoryJobQueue, handler: RunHandler, size: int = 2) -> None:
        self._queue = queue
        self._handler = handler
        self._size = size
        self._tasks: list[asyncio.Task[None]] = []

    async def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._loop(i), name=f"run-worker-{i}") for i in range(self._size)
        ]
        logger.info("workers.started", extra={"count": self._size})

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _loop(self, index: int) -> None:
        while True:
            run_id = await self._queue.dequeue()
            try:
                await self._handler(run_id)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - one bad run must not kill the worker
                logger.exception("worker.handler_failed", extra={"run_id": run_id})
            finally:
                self._queue.task_done()


async def recover_interrupted_runs(db: Database) -> int:
    """Fail runs that were mid-flight when the process died.

    Honest but crude: because the queue lives in memory, a restart loses the
    backlog, so anything non-terminal is marked failed with a retryable message
    rather than silently hanging in `running` forever. A durable queue would
    instead re-deliver on lease expiry.
    """
    async with db.session() as session:
        stranded = (
            await session.scalars(
                select(Run).where(Run.status.in_([RunStatus.QUEUED, RunStatus.RUNNING]))
            )
        ).all()
        if not stranded:
            return 0

        run_ids = [run.id for run in stranded]
        attempts = (
            await session.scalars(
                select(RunAttempt).where(
                    RunAttempt.run_id.in_(run_ids),
                    RunAttempt.status.in_([RunStatus.QUEUED, RunStatus.RUNNING]),
                )
            )
        ).all()

        now = utcnow()
        for attempt in attempts:
            attempt.status = RunStatus.FAILED
            attempt.error = INTERRUPTED_ERROR
            attempt.finished_at = now
        for run in stranded:
            run.status = RunStatus.FAILED
            run.updated_at = now

        await session.commit()
        logger.warning("runs.recovered_as_failed", extra={"count": len(run_ids)})
        return len(run_ids)
