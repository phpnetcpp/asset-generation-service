import importlib
import pkgutil
from typing import TypeVar

from ..errors import NotFound
from .base import WorkflowDefinition

_MODULES_TO_SKIP = {"base", "registry"}

T = TypeVar("T", bound=type[WorkflowDefinition])


class WorkflowRegistry:
    """Slug -> workflow lookup.

    In production these definitions would be thin adapters over a separate
    workflow service; the registry is the boundary where that indirection would
    live, so callers only ever deal with `WorkflowDefinition`.
    """

    def __init__(self) -> None:
        self._workflows: dict[str, WorkflowDefinition] = {}

    def register(self, cls: T) -> T:
        instance = cls()
        if instance.slug in self._workflows:
            raise ValueError(f"Workflow slug '{instance.slug}' is already registered.")
        self._workflows[instance.slug] = instance
        return cls

    def get(self, slug: str) -> WorkflowDefinition:
        try:
            return self._workflows[slug]
        except KeyError:
            raise NotFound(f"Unknown workflow type '{slug}'.") from None

    def all(self) -> list[WorkflowDefinition]:
        return sorted(self._workflows.values(), key=lambda w: w.name)

    def __contains__(self, slug: object) -> bool:
        return slug in self._workflows


registry = WorkflowRegistry()


def load_workflows() -> WorkflowRegistry:
    """Import every workflow module in this package so decorators run.

    Called once at startup (and in tests). Importing by discovery rather than an
    explicit list means a new workflow file is picked up with no edits here.
    """
    package = importlib.import_module(__package__)
    for module in pkgutil.iter_modules(package.__path__):
        if module.name in _MODULES_TO_SKIP or module.name.startswith("_"):
            continue
        importlib.import_module(f"{__package__}.{module.name}")
    return registry
