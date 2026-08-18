import asyncio
import logging
from dataclasses import dataclass
from time import perf_counter

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from ..config import Settings
from ..db import Database
from ..errors import WorkflowFailure
from ..models import Asset, AssetVersion, Run, RunAttempt, RunStatus, utcnow
from ..workflows.base import RunContext, WorkflowResult
from ..workflows.registry import WorkflowRegistry

logger = logging.getLogger("app.runner")


@dataclass
class _Outcome:
    result: WorkflowResult | None
    error: str | None
    cost_micro_usd: int
    latency_ms: int


class RunExecutor:
    """Executes one attempt of a run and records what it cost.

    The database is touched twice - once to claim the attempt, once to record the
    outcome - and never held open across the workflow call. That keeps a slow
    workflow from pinning a connection (which on SQLite would block every writer).
    """

    def __init__(self, db: Database, settings: Settings, registry: WorkflowRegistry) -> None:
        self._db = db
        self._settings = settings
        self._registry = registry

    async def execute(self, run_id: str) -> None:
        claimed = await self._claim(run_id)
        if claimed is None:
            return
        run_snapshot, attempt_number = claimed

        outcome = await self._invoke_workflow(run_snapshot, attempt_number)
        await self._record(run_id, attempt_number, outcome)

    async def _claim(self, run_id: str) -> tuple["_RunSnapshot", int] | None:
        """Move the pending attempt into `running`, or bail out.

        Bailing out is the important half: queues deliver at least once, so a
        duplicate delivery must not run the workflow (and bill us) twice.
        """
        async with self._db.session() as session:
            run = await session.scalar(
                select(Run).where(Run.id == run_id).options(selectinload(Run.attempts))
            )
            if run is None:
                logger.warning("run.missing", extra={"run_id": run_id})
                return None

            attempt = max(run.attempts, key=lambda a: a.attempt_number, default=None)
            if attempt is None or attempt.status is not RunStatus.QUEUED:
                logger.info(
                    "run.skipped_not_queued",
                    extra={"run_id": run_id, "status": run.status.value},
                )
                return None

            attempt.status = RunStatus.RUNNING
            attempt.started_at = utcnow()
            run.status = RunStatus.RUNNING
            await session.commit()

            snapshot = _RunSnapshot(
                id=run.id,
                org_id=run.org_id,
                project_id=run.project_id,
                asset_id=run.asset_id,
                workflow_slug=run.workflow_slug,
                inputs=dict(run.inputs),
            )
            return snapshot, attempt.attempt_number

    async def _invoke_workflow(self, run: "_RunSnapshot", attempt_number: int) -> _Outcome:
        workflow = self._registry.get(run.workflow_slug)
        context = RunContext(
            run_id=run.id,
            attempt_number=attempt_number,
            org_id=run.org_id,
            project_id=run.project_id,
            asset_id=run.asset_id,
            settings=self._settings,
        )

        started = perf_counter()
        result: WorkflowResult | None = None
        error: str | None = None
        cost = 0

        try:
            inputs = workflow.parse_inputs(run.inputs)
            result = await asyncio.wait_for(
                workflow.execute(inputs, context), timeout=workflow.timeout_seconds
            )
            cost = result.cost_micro_usd
        except asyncio.TimeoutError:
            error = f"Workflow exceeded its {workflow.timeout_seconds:g}s timeout."
        except WorkflowFailure as exc:
            error = str(exc)
            cost = exc.cost_micro_usd
        except Exception as exc:  # noqa: BLE001 - a bug must fail the run, not the worker
            logger.exception("run.unexpected_error", extra={"run_id": run.id})
            error = f"Unexpected {type(exc).__name__}: {exc}"

        return _Outcome(
            result=result,
            error=error,
            cost_micro_usd=cost,
            latency_ms=round((perf_counter() - started) * 1000),
        )

    async def _record(self, run_id: str, attempt_number: int, outcome: _Outcome) -> None:
        async with self._db.session() as session:
            run = await session.get(Run, run_id)
            attempt = await session.scalar(
                select(RunAttempt).where(
                    RunAttempt.run_id == run_id,
                    RunAttempt.attempt_number == attempt_number,
                )
            )
            if run is None or attempt is None:  # pragma: no cover - deleted mid-flight
                return

            attempt.finished_at = utcnow()
            attempt.latency_ms = outcome.latency_ms
            attempt.cost_micro_usd = outcome.cost_micro_usd

            # Aggregate across attempts: three tries really did cost three calls.
            run.total_cost_micro_usd += outcome.cost_micro_usd
            run.total_latency_ms += outcome.latency_ms
            run.updated_at = utcnow()

            if outcome.result is None:
                attempt.status = RunStatus.FAILED
                attempt.error = outcome.error
                run.status = RunStatus.FAILED
                await session.commit()
                logger.info(
                    "run.failed",
                    extra={"run_id": run_id, "attempt": attempt_number, "error": outcome.error},
                )
                return

            version = await self._append_version(session, run, outcome.result)
            attempt.status = RunStatus.SUCCEEDED
            run.status = RunStatus.SUCCEEDED
            run.produced_version_id = version.id
            await session.commit()
            logger.info(
                "run.succeeded",
                extra={
                    "run_id": run_id,
                    "attempt": attempt_number,
                    "version": version.version_number,
                    "latency_ms": outcome.latency_ms,
                    "cost_micro_usd": outcome.cost_micro_usd,
                },
            )

    async def _append_version(self, session, run: Run, result: WorkflowResult) -> AssetVersion:
        """Append the next version of the asset.

        The version number is derived rather than stored on the asset; the
        unique constraint on (asset_id, version_number) is what actually
        guarantees correctness if two runs finish at the same instant.
        """
        current_max = await session.scalar(
            select(func.coalesce(func.max(AssetVersion.version_number), 0)).where(
                AssetVersion.asset_id == run.asset_id
            )
        )
        version = AssetVersion(
            asset_id=run.asset_id,
            run_id=run.id,
            version_number=int(current_max or 0) + 1,
            content=result.content,
        )
        session.add(version)

        asset = await session.get(Asset, run.asset_id)
        if asset is not None:
            asset.updated_at = utcnow()
        await session.flush()
        return version


@dataclass(frozen=True)
class _RunSnapshot:
    """Plain data handed to the workflow layer instead of an ORM instance."""

    id: str
    org_id: str
    project_id: str
    asset_id: str
    workflow_slug: str
    inputs: dict
