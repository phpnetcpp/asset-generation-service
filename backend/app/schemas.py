from datetime import datetime, timezone
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, computed_field

from .models import AssetKind, RunStatus


def _ensure_utc(value: datetime) -> datetime:
    # SQLite hands back naive datetimes; everything we store is UTC, so stamp it
    # rather than letting the UI guess a timezone.
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


UtcDatetime = Annotated[datetime, AfterValidator(_ensure_utc)]

MICRO_USD_PER_USD = 1_000_000


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserOut(ApiModel):
    id: str
    name: str
    email: str
    org_id: str


class ProjectOut(ApiModel):
    id: str
    name: str
    description: str | None
    created_at: UtcDatetime
    asset_count: int = 0


class WorkflowOut(BaseModel):
    slug: str
    name: str
    description: str
    kind: AssetKind
    timeout_seconds: float
    # JSON Schema of the workflow's pydantic input model. The UI renders its form
    # straight from this, so a new workflow needs no frontend change.
    input_schema: dict[str, Any]


class AssetVersionOut(ApiModel):
    id: str
    version_number: int
    run_id: str
    content: dict[str, Any]
    created_at: UtcDatetime
    # Resolved through the run - versions never store their own copy of inputs.
    inputs: dict[str, Any] = Field(default_factory=dict)


class AssetOut(ApiModel):
    id: str
    project_id: str
    name: str
    kind: AssetKind
    workflow_slug: str
    created_at: UtcDatetime
    updated_at: UtcDatetime
    version_count: int = 0
    latest_version_number: int | None = None
    latest_run_status: RunStatus | None = None


class AssetDetailOut(AssetOut):
    versions: list[AssetVersionOut] = Field(default_factory=list)


class RunAttemptOut(ApiModel):
    attempt_number: int
    status: RunStatus
    started_at: UtcDatetime | None
    finished_at: UtcDatetime | None
    latency_ms: int | None
    cost_micro_usd: int | None
    error: str | None

    @computed_field
    @property
    def cost_usd(self) -> float:
        return round((self.cost_micro_usd or 0) / MICRO_USD_PER_USD, 6)


class RunOut(ApiModel):
    id: str
    workflow_slug: str
    project_id: str
    asset_id: str
    inputs: dict[str, Any]
    status: RunStatus
    attempt_count: int
    total_cost_micro_usd: int
    total_latency_ms: int
    produced_version_id: str | None
    created_at: UtcDatetime
    updated_at: UtcDatetime
    attempts: list[RunAttemptOut] = Field(default_factory=list)

    @computed_field
    @property
    def total_cost_usd(self) -> float:
        return round(self.total_cost_micro_usd / MICRO_USD_PER_USD, 6)


class TriggerRunRequest(BaseModel):
    workflow_slug: str
    project_id: str
    # Omit to create a new asset; supply it to add a version to an existing one.
    asset_id: str | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)


class ErrorOut(BaseModel):
    code: str
    message: str
    details: list[dict[str, Any]] | None = None
