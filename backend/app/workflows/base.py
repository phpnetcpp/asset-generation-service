from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel, Field, ValidationError

from ..config import Settings
from ..errors import InvalidInput
from ..models import AssetKind

InputT = TypeVar("InputT", bound=BaseModel)


class WorkflowInputError(InvalidInput):
    """Inputs failed the workflow's own schema."""

    def __init__(self, message: str, details: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.details = details


@dataclass(frozen=True)
class RunContext:
    """Everything a workflow is allowed to know about its execution.

    Intentionally narrow: no database session, no request. A workflow that
    cannot reach the database cannot corrupt it, and can later be moved into a
    separate worker process or service without changing its signature.
    """

    run_id: str
    attempt_number: int
    org_id: str
    project_id: str
    asset_id: str
    settings: Settings


class WorkflowResult(BaseModel):
    """What a workflow hands back.

    `content` is stored verbatim as the new asset version's payload. Cost is
    self-reported because only the workflow knows what it called upstream;
    latency is measured by the runner because a workflow should not be trusted
    to time itself.
    """

    content: dict[str, Any]
    cost_micro_usd: int = Field(ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkflowDefinition(ABC, Generic[InputT]):
    """The contract for every workflow type.

    To add one: subclass this, set the class attributes, declare a pydantic
    input model, implement `asset_name` and `execute`, and decorate with
    `@registry.register`. Nothing else in the system needs to change - the API
    exposes the input model as JSON Schema and the UI renders the form from it.
    """

    slug: ClassVar[str]
    name: ClassVar[str]
    description: ClassVar[str]
    kind: ClassVar[AssetKind]
    input_model: ClassVar[type[BaseModel]]

    # Runs are killed past this; the attempt is recorded as a failure and is
    # retryable like any other.
    timeout_seconds: ClassVar[float] = 30.0

    def parse_inputs(self, raw: Mapping[str, Any]) -> InputT:
        try:
            return self.input_model.model_validate(dict(raw))  # type: ignore[return-value]
        except ValidationError as exc:
            raise WorkflowInputError(
                f"Invalid inputs for workflow '{self.slug}'.",
                details=[
                    {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]}
                    for err in exc.errors()
                ],
            ) from exc

    def input_schema(self) -> dict[str, Any]:
        return self.input_model.model_json_schema()

    @abstractmethod
    def asset_name(self, inputs: InputT) -> str:
        """Human-readable name for the asset this workflow creates."""

    @abstractmethod
    async def execute(self, inputs: InputT, ctx: RunContext) -> WorkflowResult:
        """Do the work. Raise `WorkflowFailure` for expected, retryable failures."""
