import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class AssetKind(str, enum.Enum):
    TEXT = "text"
    IMAGE = "image"


class RunStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"

    @property
    def is_terminal(self) -> bool:
        return self in (RunStatus.SUCCEEDED, RunStatus.FAILED)


def _status_column(default: RunStatus) -> Mapped[RunStatus]:
    # native_enum=False keeps this a VARCHAR + CHECK constraint, which SQLite
    # understands and which is trivial to widen later without a type migration.
    return mapped_column(
        Enum(RunStatus, native_enum=False, values_callable=lambda e: [m.value for m in e]),
        default=default,
        nullable=False,
        index=True,
    )


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    projects: Mapped[list["Project"]] = relationship(back_populates="organization")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    organization: Mapped[Organization] = relationship(back_populates="projects")
    assets: Mapped[list["Asset"]] = relationship(back_populates="project")


class Asset(Base):
    """Stable identity for a generated artefact. Holds no content of its own.

    Content lives in `asset_versions`; re-running a workflow appends a version
    rather than mutating the asset or creating a sibling.
    """

    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workflow_slug: Mapped[str] = mapped_column(String(100), nullable=False)
    kind: Mapped[AssetKind] = mapped_column(
        Enum(AssetKind, native_enum=False, values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    project: Mapped[Project] = relationship(back_populates="assets")
    versions: Mapped[list["AssetVersion"]] = relationship(
        back_populates="asset",
        order_by="AssetVersion.version_number",
        cascade="all, delete-orphan",
    )
    runs: Mapped[list["Run"]] = relationship(
        back_populates="asset", order_by="Run.created_at", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_assets_project_created", "project_id", "created_at"),)


class AssetVersion(Base):
    """Append-only content snapshot. Never updated after insert."""

    __tablename__ = "asset_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    asset_id: Mapped[str] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # The run that produced this version. Workflow inputs are *not* copied here:
    # they live on the run, so `version -> run -> inputs` is a single join and
    # there is exactly one source of truth.
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="RESTRICT"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    asset: Mapped[Asset] = relationship(back_populates="versions")

    __table_args__ = (
        UniqueConstraint("asset_id", "version_number", name="uq_asset_version_number"),
        CheckConstraint("version_number >= 1", name="ck_version_number_positive"),
    )


class Run(Base):
    """One user intent: "produce a version of this asset from these inputs".

    Survives failure. Each physical execution is a `RunAttempt`, so retrying is
    additive and the user's inputs are never re-supplied by the client.
    """

    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    org_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    asset_id: Mapped[str] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    workflow_slug: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    inputs: Mapped[dict] = mapped_column(JSON, nullable=False)

    # Denormalised from the latest attempt so listing runs never needs a join.
    status: Mapped[RunStatus] = _status_column(RunStatus.QUEUED)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Aggregates across every attempt: a run that failed twice before
    # succeeding really did cost three calls' worth of money and wall clock.
    total_cost_micro_usd: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    produced_version_id: Mapped[str | None] = mapped_column(String(36))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    asset: Mapped[Asset] = relationship(back_populates="runs")
    attempts: Mapped[list["RunAttempt"]] = relationship(
        back_populates="run",
        order_by="RunAttempt.attempt_number",
        cascade="all, delete-orphan",
    )


class RunAttempt(Base):
    """A single execution of a run. Where cost and latency are actually measured."""

    __tablename__ = "run_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[RunStatus] = _status_column(RunStatus.QUEUED)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    cost_micro_usd: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[Run] = relationship(back_populates="attempts")

    __table_args__ = (
        UniqueConstraint("run_id", "attempt_number", name="uq_run_attempt_number"),
    )
