from fastapi import APIRouter, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..errors import Conflict, NotFound
from ..models import Asset, Project, Run, RunAttempt, RunStatus, utcnow
from ..schemas import (
    AssetDetailOut,
    AssetOut,
    AssetVersionOut,
    ProjectOut,
    RunOut,
    TriggerRunRequest,
    UserOut,
    WorkflowOut,
)
from ..seed import CurrentUser
from .deps import QueueDep, RegistryDep, SessionDep, UserDep

router = APIRouter(prefix="/api")


@router.get("/me", response_model=UserOut)
async def get_me(user: UserDep) -> UserOut:
    return UserOut.model_validate(user)


@router.get("/workflows", response_model=list[WorkflowOut])
async def list_workflows(registry: RegistryDep) -> list[WorkflowOut]:
    return [
        WorkflowOut(
            slug=workflow.slug,
            name=workflow.name,
            description=workflow.description,
            kind=workflow.kind,
            timeout_seconds=workflow.timeout_seconds,
            input_schema=workflow.input_schema(),
        )
        for workflow in registry.all()
    ]


@router.get("/projects", response_model=list[ProjectOut])
async def list_projects(session: SessionDep, user: UserDep) -> list[ProjectOut]:
    counts = dict(
        (
            await session.execute(
                select(Asset.project_id, func.count(Asset.id))
                .where(Asset.org_id == user.org_id)
                .group_by(Asset.project_id)
            )
        ).all()
    )
    projects = (
        await session.scalars(
            select(Project).where(Project.org_id == user.org_id).order_by(Project.name)
        )
    ).all()
    return [
        ProjectOut(
            id=project.id,
            name=project.name,
            description=project.description,
            created_at=project.created_at,
            asset_count=counts.get(project.id, 0),
        )
        for project in projects
    ]


@router.get("/projects/{project_id}/assets", response_model=list[AssetOut])
async def list_project_assets(
    project_id: str, session: SessionDep, user: UserDep
) -> list[AssetOut]:
    await _load_project(session, user, project_id)
    assets = (
        await session.scalars(
            select(Asset)
            .where(Asset.org_id == user.org_id, Asset.project_id == project_id)
            .options(selectinload(Asset.versions), selectinload(Asset.runs))
            .order_by(Asset.updated_at.desc())
        )
    ).all()
    return [_asset_out(asset) for asset in assets]


@router.get("/assets/{asset_id}", response_model=AssetDetailOut)
async def get_asset(asset_id: str, session: SessionDep, user: UserDep) -> AssetDetailOut:
    asset = await _load_asset(session, user, asset_id)
    runs_by_id = {run.id: run for run in asset.runs}
    detail = AssetDetailOut.model_validate(_asset_out(asset), from_attributes=True)
    detail.versions = [
        AssetVersionOut(
            id=version.id,
            version_number=version.version_number,
            run_id=version.run_id,
            content=version.content,
            created_at=version.created_at,
            # The inputs behind a version are read through its run: one source
            # of truth, no duplicated copy to drift.
            inputs=dict(runs_by_id[version.run_id].inputs)
            if version.run_id in runs_by_id
            else {},
        )
        for version in sorted(asset.versions, key=lambda v: v.version_number, reverse=True)
    ]
    return detail


@router.get("/assets/{asset_id}/runs", response_model=list[RunOut])
async def list_asset_runs(asset_id: str, session: SessionDep, user: UserDep) -> list[RunOut]:
    await _load_asset(session, user, asset_id)
    runs = (
        await session.scalars(
            select(Run)
            .where(Run.asset_id == asset_id, Run.org_id == user.org_id)
            .options(selectinload(Run.attempts))
            .order_by(Run.created_at.desc())
        )
    ).all()
    return [RunOut.model_validate(run) for run in runs]


@router.post("/runs", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def trigger_run(
    payload: TriggerRunRequest,
    session: SessionDep,
    user: UserDep,
    registry: RegistryDep,
    queue: QueueDep,
) -> RunOut:
    """Create a run and hand it to the queue.

    Returns 202 with the run in `queued`: the client polls
    `GET /api/runs/{id}` from here. Nothing is executed on the request path.
    """
    workflow = registry.get(payload.workflow_slug)
    inputs = workflow.parse_inputs(payload.inputs)
    project = await _load_project(session, user, payload.project_id)

    if payload.asset_id is None:
        asset = Asset(
            org_id=user.org_id,
            project_id=project.id,
            workflow_slug=workflow.slug,
            kind=workflow.kind,
            name=workflow.asset_name(inputs),
        )
        session.add(asset)
        await session.flush()
    else:
        asset = await _load_asset(session, user, payload.asset_id)
        if asset.project_id != project.id:
            raise Conflict("Asset belongs to a different project.")
        if asset.workflow_slug != workflow.slug:
            raise Conflict(
                f"Asset '{asset.id}' was created by workflow '{asset.workflow_slug}'; "
                "a version must come from the same workflow."
            )

    run = Run(
        org_id=user.org_id,
        project_id=project.id,
        asset_id=asset.id,
        workflow_slug=workflow.slug,
        # Store the *validated* inputs, so defaults are materialised and a retry
        # replays exactly what ran rather than whatever the client happened to send.
        inputs=inputs.model_dump(mode="json"),
        status=RunStatus.QUEUED,
        attempt_count=1,
    )
    session.add(run)
    await session.flush()
    session.add(RunAttempt(run_id=run.id, attempt_number=1, status=RunStatus.QUEUED))
    await session.commit()

    # Enqueue only after the commit: a worker must never look for a row that is
    # still inside an open transaction.
    await queue.enqueue(run.id)
    return await _run_out(session, run.id)


@router.post("/runs/{run_id}/retry", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def retry_run(run_id: str, session: SessionDep, user: UserDep, queue: QueueDep) -> RunOut:
    """Re-execute a failed run.

    The client sends no inputs. They already live on the run, so a retry cannot
    lose or alter them - it only appends an attempt. Changing the inputs is a
    different operation: POST /api/runs with the same `asset_id`.
    """
    run = await _load_run(session, user, run_id)
    if run.status is not RunStatus.FAILED:
        raise Conflict(f"Only failed runs can be retried; this one is '{run.status.value}'.")

    run.attempt_count += 1
    run.status = RunStatus.QUEUED
    run.updated_at = utcnow()
    session.add(
        RunAttempt(run_id=run.id, attempt_number=run.attempt_count, status=RunStatus.QUEUED)
    )
    await session.commit()

    await queue.enqueue(run.id)
    return await _run_out(session, run.id)


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: str, session: SessionDep, user: UserDep) -> RunOut:
    await _load_run(session, user, run_id)
    return await _run_out(session, run_id)


def _asset_out(asset: Asset) -> AssetOut:
    versions = sorted(asset.versions, key=lambda v: v.version_number)
    latest_run = max(asset.runs, key=lambda r: r.created_at, default=None)
    return AssetOut(
        id=asset.id,
        project_id=asset.project_id,
        name=asset.name,
        kind=asset.kind,
        workflow_slug=asset.workflow_slug,
        created_at=asset.created_at,
        updated_at=asset.updated_at,
        version_count=len(versions),
        latest_version_number=versions[-1].version_number if versions else None,
        latest_run_status=latest_run.status if latest_run else None,
    )


async def _run_out(session: AsyncSession, run_id: str) -> RunOut:
    # populate_existing because the executor writes through its own session: with
    # the inline queue the run is already finished by the time we serialise it,
    # and this request's identity map still holds the pre-enqueue snapshot.
    run = await session.scalar(
        select(Run)
        .where(Run.id == run_id)
        .options(selectinload(Run.attempts))
        .execution_options(populate_existing=True)
    )
    if run is None:  # pragma: no cover - only reachable if deleted mid-request
        raise NotFound(f"Run '{run_id}' not found.")
    return RunOut.model_validate(run)


async def _load_project(session: AsyncSession, user: CurrentUser, project_id: str) -> Project:
    project = await session.scalar(
        select(Project).where(Project.id == project_id, Project.org_id == user.org_id)
    )
    if project is None:
        # 404 rather than 403: a cross-tenant id should not confirm existence.
        raise NotFound(f"Project '{project_id}' not found.")
    return project


async def _load_asset(session: AsyncSession, user: CurrentUser, asset_id: str) -> Asset:
    asset = await session.scalar(
        select(Asset)
        .where(Asset.id == asset_id, Asset.org_id == user.org_id)
        .options(selectinload(Asset.versions), selectinload(Asset.runs))
    )
    if asset is None:
        raise NotFound(f"Asset '{asset_id}' not found.")
    return asset


async def _load_run(session: AsyncSession, user: CurrentUser, run_id: str) -> Run:
    run = await session.scalar(
        select(Run).where(Run.id == run_id, Run.org_id == user.org_id)
    )
    if run is None:
        raise NotFound(f"Run '{run_id}' not found.")
    return run
