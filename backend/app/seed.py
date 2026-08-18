from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Organization, Project

# Auth is out of scope, so the "session" is a constant. Every read/write is
# still scoped by this org id, which is what a real auth layer would supply.
DEMO_ORG_ID = "11111111-1111-4111-8111-111111111111"


@dataclass(frozen=True)
class CurrentUser:
    id: str
    name: str
    email: str
    org_id: str


DEMO_USER = CurrentUser(
    id="22222222-2222-4222-8222-222222222222",
    name="Ada Lovelace",
    email="ada@example.com",
    org_id=DEMO_ORG_ID,
)

_PROJECTS = [
    (
        "33333333-3333-4333-8333-333333333333",
        "Autumn Campaign",
        "Launch assets for the autumn drop.",
    ),
    (
        "44444444-4444-4444-8444-444444444444",
        "Product Catalogue",
        "Evergreen imagery and copy per SKU.",
    ),
]


async def seed_if_empty(session: AsyncSession) -> None:
    """Idempotent: fixed ids mean restarting never duplicates the demo data."""
    existing = await session.scalar(select(Organization).where(Organization.id == DEMO_ORG_ID))
    if existing is not None:
        return

    session.add(Organization(id=DEMO_ORG_ID, name="Milo Studio"))
    for project_id, name, description in _PROJECTS:
        session.add(
            Project(id=project_id, org_id=DEMO_ORG_ID, name=name, description=description)
        )
    await session.commit()
