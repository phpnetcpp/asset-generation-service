from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..runner.queue import JobQueue
from ..seed import DEMO_USER, CurrentUser
from ..workflows.registry import WorkflowRegistry


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.db.session() as session:
        yield session


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_queue(request: Request) -> JobQueue:
    return request.app.state.queue


def get_registry(request: Request) -> WorkflowRegistry:
    return request.app.state.registry


def get_current_user() -> CurrentUser:
    """Stand-in for auth.

    Every handler takes the caller from here and scopes its queries by
    `user.org_id`, so introducing real auth means changing this function only.
    """
    return DEMO_USER


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
QueueDep = Annotated[JobQueue, Depends(get_queue)]
RegistryDep = Annotated[WorkflowRegistry, Depends(get_registry)]
UserDep = Annotated[CurrentUser, Depends(get_current_user)]
