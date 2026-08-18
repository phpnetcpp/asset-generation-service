import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

RunHandler = Callable[[str], Awaitable[None]]


class JobQueue(Protocol):
    """The seam between "a run exists" and "a run gets executed".

    Deliberately one method wide. Swapping the in-process implementation for
    Celery, SQS or Temporal means writing one more class, not touching the API.
    """

    async def enqueue(self, run_id: str) -> None: ...


class InMemoryJobQueue:
    """Default implementation: an asyncio queue drained by in-process workers.

    Bounded on purpose - if generation demand outruns the workers, `enqueue`
    applies backpressure to the request handler instead of letting an unbounded
    backlog eat memory.
    """

    def __init__(self, maxsize: int = 1000) -> None:
        self._queue: asyncio.Queue[str] = asyncio.Queue(maxsize=maxsize)

    async def enqueue(self, run_id: str) -> None:
        await self._queue.put(run_id)

    async def dequeue(self) -> str:
        return await self._queue.get()

    def task_done(self) -> None:
        self._queue.task_done()

    async def drain(self) -> None:
        await self._queue.join()


class InlineJobQueue:
    """Executes the run during `enqueue`.

    Used by the tests: no polling, no sleeping, no flakiness - the API call
    returns once the run has reached a terminal state.
    """

    def __init__(self, handler: RunHandler) -> None:
        self._handler = handler

    async def enqueue(self, run_id: str) -> None:
        await self._handler(run_id)
